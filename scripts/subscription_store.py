"""CSSwitch private, encrypted subscription state. No Science auth files are written."""
import base64
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from subscription_platform import WINDOWS, linked, protect, private_handle, dpapi, lock_file, open_read


INFERENCE_ROUTE = '/v1/messages'
QUOTA_MAX_AGE = 15 * 60
PROBE_BAD_REQUEST_BACKOFF = 60


class SubscriptionError(Exception):
    pass


def authorization_valid(account, now):
    return not account.get('lapsed') and bool(
        account.get('native_owned') or account.get('expires_at', 0) > now or account.get('refresh_token'))


def finite_number(value):
    return type(value) in (int, float) and -math.inf < value < math.inf


def model_family(model):
    if not isinstance(model, str) or not model.startswith('claude-'):
        return None
    families = re.findall(r'(?<=-)(sonnet|opus|haiku|fable)(?=-|$|\[)', model)
    return families[0] if len(families) == 1 else None


def quota_cache_recent(entry, now, *, after=0):
    fetched = entry.get('fetched_at') if isinstance(entry, dict) else None
    return (finite_number(fetched) and after < fetched <= now and now - fetched <= QUOTA_MAX_AGE
            and entry.get('status') == 'ok')


def quota_allows_model(entry, family, now, after):
    if not quota_cache_recent(entry, now, after=after) or not isinstance(entry.get('windows'), list):
        return False
    required = {'five_hour', 'seven_day'}
    applicable = required | {'seven_day_' + family}
    seen = set()
    for window in entry['windows']:
        if not isinstance(window, dict) or not isinstance(window.get('key'), str):
            return False
        key = window['key']
        if key not in applicable:
            continue
        remaining, reset = window.get('remaining_percent'), window.get('resets_at')
        if (key in seen or not finite_number(remaining) or not 0 < remaining <= 100
                or not finite_number(reset) or reset <= now):
            return False
        seen.add(key)
    return required <= seen


def legacy_limit(account):
    until = account.get('cooldown_until', 0)
    return (until > 0 and account.get('inference_limited_at') is None
            and (account.get('last_status') == 429 or account.get('unscoped_429_until') == until))


def defer_claim(claim, now, delay):
    claim.pop('token')
    claim.update(rejected_at=now, retry_at=now + delay)


def private_dir(path):
    path = Path(path)
    for parent in (path, *path.parents):
        if linked(parent):
            raise SubscriptionError('订阅存储路径不能包含符号链接。')
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    protect(path)
    return path


def private_read(path):
    path = Path(path)
    if any(linked(p) for p in (path, *path.parents)):
        raise SubscriptionError('拒绝链接凭据。')
    fd = open_read(path)
    with os.fdopen(fd, 'rb') as stream:
        meta = os.fstat(stream.fileno())
        safe = private_handle(fd) if WINDOWS else meta.st_uid == os.getuid() and not meta.st_mode & 0o077
        if not stat.S_ISREG(meta.st_mode) or getattr(meta, 'st_file_attributes', 0) & 0x400 or not safe:
            raise SubscriptionError('订阅配置权限不安全，请检查当前用户的私有存储权限。')
        return stream.read()


def private_write(path, data):
    path = Path(path)
    if any(linked(p) for p in (path, *path.parents)):
        raise SubscriptionError('拒绝符号链接配置。')
    fd, name = tempfile.mkstemp(prefix='.write-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            protect(name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


class Store:
    def __init__(self, root):
        self.root = private_dir(root)

    @contextmanager
    def locked(self):
        path = self.root / '.lock'
        if linked(path):
            raise SubscriptionError('拒绝链接锁文件。')
        fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        with os.fdopen(fd, 'r+b') as lock:
            protect(path)
            lock_file(lock.fileno())
            yield

    def key(self):
        path = self.root / 'vault.key'
        if not path.exists():
            # Only called inside the store lock.
            key = secrets.token_bytes(32)
            private_write(path, b'CSDP1:' + dpapi(key) if WINDOWS else key)
        key = private_read(path)
        if WINDOWS and key.startswith(b'CSDP1:'):
            key = dpapi(key[6:], decrypt=True)
        if len(key) != 32:
            raise SubscriptionError('订阅密钥文件损坏，未改写账号数据。')
        return key

    def read(self):
        path = self.root / 'accounts.enc'
        if not path.exists():
            return {'accounts': {}, 'mode': 'auto', 'selected': '', 'revision': 0}
        try:
            framed = private_read(path)
            if not framed.startswith(b'CSSUB1:'):
                raise ValueError()
            raw = base64.b64decode(framed[7:], validate=True)
            value = json.loads(AESGCM(self.key()).decrypt(raw[:12], raw[12:], b'csswitch-subscriptions-v1'))
            if not isinstance(value.get('accounts'), dict) or value.get('mode') not in ('auto', 'manual'):
                raise ValueError()
            return value
        except Exception:
            raise SubscriptionError('订阅存储无法解密；未覆盖现有账号。') from None

    def write(self, value):
        nonce = secrets.token_bytes(12)
        data = AESGCM(self.key()).encrypt(nonce, json.dumps(value).encode(), b'csswitch-subscriptions-v1')
        private_write(self.root / 'accounts.enc', b'CSSUB1:' + base64.b64encode(nonce + data))

    def snapshot(self):
        with self.locked():
            return self.read()

    def set_login_status(self, status, stage, message, kind=''):
        # Only application-created, sanitized diagnostics, never upstream text.
        value = {'status': status, 'stage': stage, 'message': message, 'kind': kind, 'at': time.time()}
        with self.locked():
            private_write(self.root / 'login-status.json', json.dumps(value).encode())

    def login_status(self):
        path = self.root / 'login-status.json'
        if not path.exists():
            return None
        value = json.loads(private_read(path))
        return {key: value[key] for key in ('status', 'stage', 'message', 'kind', 'at') if key in value}

    def gateway(self):
        with self.locked():
            path = self.root / 'gateway.json'
            if not path.exists():
                private_write(path, json.dumps({'port': 18993, 'secret': secrets.token_hex(32)}).encode())
            value = json.loads(private_read(path))
            if type(value.get('port')) is not int or not 1024 <= value['port'] <= 65535 or len(value.get('secret', '')) != 64:
                raise SubscriptionError('订阅网关配置无效。')
            return value

    def add(self, account):
        for field in ('account_uuid', 'email', 'access_token'):
            if not isinstance(account.get(field), str) or not account[field]:
                raise SubscriptionError('登录响应缺少账号身份或令牌。')
        if '\n' in account['access_token'] or '\r' in account['access_token']:
            raise SubscriptionError('登录令牌格式无效。')
        ident = hashlib.sha256(account['account_uuid'].encode()).hexdigest()[:24]
        with self.locked():
            state = self.read()
            previous = state['accounts'].get(ident, {})
            state['accounts'][ident] = {**account, 'enabled': previous.get('enabled', True), 'cooldown_until': 0, 'lapsed': False}
            state['selected'] = state['selected'] or ident
            state['revision'] += 1
            self.write(state)
        return ident

    def route(self, ident=None, prefer=False):
        with self.locked():
            state = self.read()
            now = time.time()
            usable = [k for k, a in state['accounts'].items() if authorization_valid(a, now)]
            if ident is not None and ident not in usable:
                raise SubscriptionError('该账号不存在或需要重新登录。')
            if ident is None and len(usable) < (1 if prefer else 2):
                raise SubscriptionError('请先添加至少两个有效订阅账号。')
            state['mode'] = 'manual' if ident and not prefer else 'auto'
            if prefer:
                state['preferred'] = ident
            elif ident is None and not state.get('preferred'):
                state['preferred'] = state['selected']
            if ident:
                state['selected'] = ident
            for key, account in state['accounts'].items():
                account['enabled'] = key in usable
            state['revision'] += 1
            self.write(state)

    def note(self, ident, revision, status, cooldown=0, access_token=None, *, route=INFERENCE_ROUTE, probe=None):
        credential_failure = route is None or status == 401
        if route != INFERENCE_ROUTE and not credential_failure and not cooldown:
            return
        with self.locked():
            state = self.read()
            if ident not in state['accounts']:
                return
            account = state['accounts'][ident]
            if access_token is not None and not account.get('native_owned') and account.get('access_token') != access_token:
                return  # A new login/refresh supersedes this old request's error.
            now = time.time()
            unscoped = legacy_limit(account)
            if probe is not None:
                claim = account.get('legacy_probe') or {}
                if (claim.get('token') != probe or claim.get('until') != account.get('cooldown_until')
                        or not unscoped):
                    return
                if route == INFERENCE_ROUTE and status in (400, 413, 422):
                    # A bad payload says nothing about this account. Accept a new
                    # request only after a pause and a newer official quota read.
                    defer_claim(claim, now, PROBE_BAD_REQUEST_BACKOFF)
                    self.write(state)
                    return
                if route == INFERENCE_ROUTE and status == 200:
                    account['cooldown_until'] = 0
                    account.pop('legacy_probe')
                    account.pop('unscoped_429_until', None)
                if credential_failure:
                    # No inference was accepted. The credential backoff will guard
                    # the next attempt, and a revoked authorization stays lapsed.
                    account.pop('legacy_probe')
            if unscoped and credential_failure:
                account['unscoped_429_until'] = account['cooldown_until']
            if route == INFERENCE_ROUTE or credential_failure:
                account['last_status'] = status
            if cooldown:
                deadline = now + cooldown
                if credential_failure:
                    account['credential_cooldown_until'] = max(account.get('credential_cooldown_until', 0), deadline)
                elif route == INFERENCE_ROUTE:
                    account['cooldown_until'] = deadline if unscoped else max(account.get('cooldown_until', 0), deadline)
                    account['inference_limited_at'] = now
                    account.pop('legacy_probe', None)
                    account.pop('unscoped_429_until', None)
                else:
                    endpoints = account.setdefault('endpoint_cooldowns', {})
                    endpoints[route] = max(endpoints.get(route, 0), deadline)
            if status == 401 and not account.get('native_owned'):
                account['lapsed'] = True
            # Metadata traffic and older requests cannot change the inference account.
            if route == INFERENCE_ROUTE and status == 200 and state['revision'] == revision and state['mode'] == 'auto':
                state['selected'] = ident
            self.write(state)

    @staticmethod
    def cooldown_until(account, *, route=INFERENCE_ROUTE):
        endpoint = (account.get('cooldown_until', 0) if route == INFERENCE_ROUTE else
                    account.get('endpoint_cooldowns', {}).get(route, 0))
        return max(account.get('credential_cooldown_until', 0), endpoint)

    @staticmethod
    def routing_order(state):
        if state.get('native_mode') and not state.get('hot_mode'):
            return []
        selected = state['selected']
        preferred = state.get('preferred') if state['mode'] == 'auto' else selected
        ids = list(dict.fromkeys([preferred, selected, *state['accounts']]))
        return [i for i in ids if i in state['accounts']
                and (state.get('hot_mode') or not state['accounts'][i].get('native_owned'))
                and state['accounts'][i].get('enabled', True)
                and not state['accounts'][i].get('lapsed')
                and (state['mode'] == 'auto' or selected == i)]

    @staticmethod
    def candidate_ids(state, now=None, *, route=INFERENCE_ROUTE):
        now = time.time() if now is None else now
        return [ident for ident in Store.routing_order(state)
                if Store.cooldown_until(state['accounts'][ident], route=route) <= now]

    @staticmethod
    def legacy_candidate_ids(state, *, exclude=(), now=None):
        now = time.time() if now is None else now
        available = []
        for ident in Store.routing_order(state):
            account = state['accounts'][ident]
            until = account.get('cooldown_until', 0)
            if (ident in exclude or until <= now or not legacy_limit(account)
                    or account.get('credential_cooldown_until', 0) > now or not authorization_valid(account, now)):
                continue
            claim = account.get('legacy_probe') or {}
            if claim.get('until') == until:
                if 'retry_at' not in claim or now < claim['retry_at']:
                    continue
            available.append(ident)
        return available

    def claim_legacy_candidate(self, model, revision, *, exclude=()):
        family = model_family(model)
        if family is None:
            return None
        with self.locked():
            state = self.read()
            if state['revision'] != revision:
                return None
            now = time.time()
            candidates = self.legacy_candidate_ids(state, exclude=exclude, now=now)
            if not candidates:
                return None
            try:
                cache = json.loads(private_read(self.root / 'usage.json'))
            except (OSError, ValueError, SubscriptionError):
                return None
            if not isinstance(cache, dict):
                return None
            for ident in candidates:
                account = state['accounts'][ident]
                previous = account.get('legacy_probe') or {}
                after = previous.get('rejected_at', 0) if previous.get('until') == account['cooldown_until'] else 0
                if quota_allows_model(cache.get(ident), family, now, after):
                    token = secrets.token_hex(16)
                    account['legacy_probe'] = {'until': account['cooldown_until'], 'token': token}
                    self.write(state)
                    return ident, token
        return None

    def defer_legacy_probe(self, ident, token, *, terminal=False):
        if not token:
            return
        with self.locked():
            state = self.read()
            account = state['accounts'].get(ident, {})
            claim = account.get('legacy_probe') or {}
            if claim.get('token') == token and claim.get('until') == account.get('cooldown_until'):
                if terminal:
                    # An explicit refusal stays settled for this original deadline.
                    claim.pop('token')
                else:
                    defer_claim(claim, time.time(), QUOTA_MAX_AGE)
                self.write(state)

    def defer_interrupted_probes(self):
        # Called only by the standalone gateway after it has acquired its port.
        with self.locked():
            state = self.read()
            now = time.time()
            changed = False
            for account in state['accounts'].values():
                claim = account.get('legacy_probe') or {}
                if claim.get('token') and claim.get('until') == account.get('cooldown_until'):
                    defer_claim(claim, now, QUOTA_MAX_AGE)
                    changed = True
            if changed:
                self.write(state)

    def public(self):
        state = self.snapshot()
        now = time.time()
        accounts = []
        for ident, account in state['accounts'].items():
            accounts.append({'id': ident, 'user': account['email'], 'plan': account.get('subscription_type') or '未知',
                             'lapsed': not authorization_valid(account, now),
                             'on': account.get('enabled', True) and (state['mode'] == 'auto' or state['selected'] == ident),
                             'current': state['selected'] == ident,
                             'preferred': state.get('preferred', state['selected']) == ident,
                             'cooldown_until': self.cooldown_until(account),
                             'last_status': account.get('last_status'), 'windows': []})
        candidates = self.candidate_ids(state)
        return {'preferred_id': state.get('preferred', state['selected']), 'next_account_id': next(iter(candidates), None),
                'has_legacy_candidates': not candidates and bool(self.legacy_candidate_ids(state, now=now)),
                'accounts': accounts, 'mode': state['mode'], 'revision': state['revision'], 'native_mode': bool(state.get('native_mode')), 'hot_mode': bool(state.get('hot_mode')),
                'ready_accounts': sum(not a['lapsed'] for a in accounts), 'login': self.login_status()}
