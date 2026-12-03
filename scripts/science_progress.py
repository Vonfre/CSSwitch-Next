"""Bounded progress events and streamed OpenSSH SFTP output (no remote shell)."""
import errno
import hashlib
import os
from pathlib import Path
import re
import select
import signal
import subprocess
import tempfile
import time


class Progress:
    def __init__(self, callback, message, total, phase='verify', unit='bytes'):
        self.callback = callback or (lambda _: None)
        self.message, self.total, self.phase, self.unit = message, total, phase, unit
        self.last = -1.0
        self.update(0, force=True)

    def update(self, completed, force=False):
        now = time.monotonic()
        if not force and now - self.last < .25:
            return
        self.last = now
        self.callback({'message': self.message, 'phase': self.phase, 'completed': completed,
                       'total': self.total, 'unit': self.unit,
                       'percent': min(100, completed * 100 / self.total) if self.total else None})


def digest(path, callback=None, message='校验文件 SHA-256…'):
    h, done = hashlib.sha256(), 0
    meter = Progress(callback, message, Path(path).stat().st_size)
    with Path(path).open('rb') as src:
        for chunk in iter(lambda: src.read(4 * 1024**2), b''):
            h.update(chunk); done += len(chunk); meter.update(done)
    meter.update(done, force=True)
    return h.hexdigest()


def copy(source, destination, callback=None):
    done = 0
    meter = Progress(callback, '复制本机会话包…', Path(source).stat().st_size, 'copy')
    with Path(source).open('rb') as src, Path(destination).open('wb') as dst:
        for chunk in iter(lambda: src.read(4 * 1024**2), b''):
            dst.write(chunk); done += len(chunk); meter.update(done)
    meter.update(done, force=True)


def stream_sftp(args, commands, timeout, callback, transfer=None, use_terminal=None):
    """Use a terminal for OpenSSH's real meter; never estimate an upload from time.

    A pipe/file fallback supports platforms without PTYs. It reports download
    bytes from the destination and indeterminate upload progress until exit.
    """
    callback = callback or (lambda _: None)
    phase = transfer['phase'] if transfer else 'sftp'
    name = transfer['name'] if transfer else ''
    message = {'upload': 'SFTP 上传', 'download': 'SFTP 下载'}.get(phase, 'SFTP 执行中')
    message += ('：' + name) if name else '…'
    total = transfer['total'] if transfer else None
    base = {'message': message, 'phase': phase, 'total': total, 'unit': 'bytes', 'percent': None}
    callback(base.copy())
    start, last, last_percent = time.monotonic(), 0.0, None
    output, pending = '', b''

    def line(raw):
        nonlocal output, last_percent
        text = raw.decode('utf-8', errors='replace').strip()
        text = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', text)
        text = ''.join(c for c in text if ord(c) >= 32 and ord(c) != 127)
        if not text:
            return
        output = (output + text + '\n')[-4 * 1024**2:]
        callback({'message': text[:2000], 'log_only': True, 'phase': 'sftp'})
        match = re.search(r'\s(\d{1,3})%\s', text)
        if transfer and match and int(match[1]) <= 100:
            last_percent = int(match[1])
            callback({**base, 'percent': last_percent})

    def feed(chunk, final=False):
        nonlocal pending
        pending += chunk
        parts = re.split(rb'[\r\n]', pending)
        pending = parts.pop()
        for part in parts:
            line(part)
        if len(pending) > 8192 or final:
            line(pending[:8192]); pending = b''

    master = slave = None
    process = None
    terminal = os.name == 'posix' if use_terminal is None else use_terminal
    fallback_path = None
    try:
        with tempfile.TemporaryFile() as batch, tempfile.NamedTemporaryFile(delete=False) as fallback:
            fallback_path = fallback.name
            if terminal:
                import fcntl
                import pty
                import struct
                import termios
                master, slave = pty.openpty()
                fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 220, 0, 0))
                def own_terminal():
                    # This isolated Python worker is single-threaded. setsid is
                    # performed by Popen before this small POSIX-only hook.
                    fcntl.ioctl(1, termios.TIOCSCTTY, 0)
                options = {'stdout': slave, 'stderr': slave, 'start_new_session': True,
                           'preexec_fn': own_terminal}
            else:
                options = {'stdout': fallback, 'stderr': subprocess.STDOUT}
            # Batch mode suppresses progress by default; the command explicitly enables it.
            lines = (['progress'] if terminal and transfer else []) + commands
            batch.write(('\n'.join(lines) + '\n').encode()); batch.seek(0)
            process = subprocess.Popen(args, stdin=batch, **options)
            if slave is not None:
                os.close(slave); slave = None
            offset = 0
            while True:
                if time.monotonic() - start > timeout:
                    raise subprocess.TimeoutExpired(args, timeout)
                if terminal:
                    ready, _, _ = select.select([master], [], [], .2)
                    if ready:
                        try:
                            chunk = os.read(master, 65536)
                        except OSError as exc:
                            if exc.errno != errno.EIO:
                                raise
                            chunk = b''
                        if not chunk:
                            break
                        feed(chunk)
                else:
                    size = os.fstat(fallback.fileno()).st_size
                    if size > offset:
                        # A separate file description avoids moving the child's write offset.
                        with open(fallback.name, 'rb') as reader:
                            reader.seek(offset); chunk = reader.read(size - offset)
                        offset += len(chunk); feed(chunk)
                    if process.poll() is not None:
                        break
                    time.sleep(.2)
                now = time.monotonic()
                if now - last >= 1:
                    event = {**base, 'percent': last_percent}
                    if not terminal and transfer and phase == 'download':
                        target = Path(transfer['local'])
                        done = target.stat().st_size if target.exists() else 0
                        event.update(completed=done, percent=min(99, done * 100 / total) if total else None)
                    callback(event); last = now
            remaining = max(.1, timeout - (time.monotonic() - start))
            code = process.wait(timeout=remaining)
            if not terminal:
                with open(fallback.name, 'rb') as reader:
                    reader.seek(offset); feed(reader.read())
            feed(b'', final=True)
            if not code and transfer:
                callback({**base, 'percent': 100, 'completed': total})
            return subprocess.CompletedProcess(args, code, output, '')
    finally:
        if process is not None and process.poll() is None:
            if terminal:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                process.kill()
            process.wait()
        for fd in (master, slave):
            if fd is not None:
                os.close(fd)
        if fallback_path:
            Path(fallback_path).unlink(missing_ok=True)
