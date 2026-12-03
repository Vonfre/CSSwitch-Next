//! Team archive bridge. Native installation also holds the shared runtime lock in lib.rs.
use serde_json::{json, Value};
use std::io::{BufRead, BufReader, Write};
use std::path::Path;
use std::process::Stdio;
use std::sync::{Mutex, OnceLock};
use std::time::{SystemTime, UNIX_EPOCH};
use tauri::Emitter;
use crate::platform::PrivateOpenOptions;

static TRANSFER: Mutex<()> = Mutex::new(());
static SESSION: OnceLock<String> = OnceLock::new();

fn append_log(path: &Path, operation: &str, message: &str) -> std::io::Result<String> {
    let parent = path.parent().unwrap();
    super::config::assert_not_symlink(parent)?;
    std::fs::create_dir_all(parent)?;
    crate::platform::permissions(parent, 0o700)?;
    super::config::assert_not_symlink(path)?;
    if std::fs::metadata(path).is_ok_and(|m| m.len() > 2 * 1024 * 1024) {
        let previous = path.with_extension("log.1");
        super::config::assert_not_symlink(&previous)?;
        if previous.exists() { std::fs::remove_file(&previous)?; }
        std::fs::rename(path, previous)?;
    }
    let stamp = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_millis();
    let text: String = message.chars().filter(|c| !c.is_control()).take(2500).collect();
    let line = format!("[{stamp}] [{operation}] {text}\n");
    let mut file = std::fs::OpenOptions::new().create(true).append(true).mode(0o600).nofollow().open(path)?;
    crate::platform::permissions(path, 0o600)?;
    file.write_all(line.as_bytes())?;
    Ok(line)
}

fn log(app: &tauri::AppHandle, operation: &str, message: &str) {
    match append_log(&super::log_path("team-sftp.log"), operation, message) {
        Ok(line) => { let _ = app.emit("team-log", json!({"line": line})); }
        Err(_) => { let _ = app.emit("team-log", json!({"line": "[日志写入失败] 请检查日志目录权限。\n"})); }
    }
}

pub fn manage(app: &tauri::AppHandle, root: &Path, operation: &str, params: Value) -> Result<Value, String> {
    let _guard = TRANSFER.try_lock().map_err(|_| "团队存储正在传输，请完成后再操作。")?;
    let quiet = operation == "connection_status";
    if !quiet { log(app, operation, "开始操作"); }
    let result = run(app, root, operation, params);
    if !quiet {
        match &result {
            Ok(value) => {
                for (field, label) in [("path", "本地文件"), ("git_bundle", "Git 版本记录"),
                    ("remote_path", "远端版本"), ("report", "校验报告"), ("backup", "恢复点")] {
                    if let Some(path) = value.get(field).and_then(Value::as_str) {
                        log(app, operation, &format!("{label}：{path}"));
                    }
                }
                log(app, operation, "操作完成");
            },
            Err(error) => log(app, operation, &format!("操作失败：{error}")),
        }
    }
    result
}

fn run(app: &tauri::AppHandle, root: &Path, operation: &str, params: Value) -> Result<Value, String> {
    let session = SESSION.get_or_init(|| format!("{}-{}", std::process::id(),
        SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_nanos()));
    let python = super::proc::find_exe("python3").ok_or("团队存储需要 Python 3。")?;
    let mut child = crate::platform::command(python)
        .arg("-I").arg(root.join("scripts/science_team_store.py"))
        .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null())
        .spawn().map_err(|_| "无法启动团队存储组件。")?;
    let bytes = serde_json::to_vec(&json!({"config": super::config::default_dir(),
        "session": session, "operation": operation, "params": params})).map_err(|_| "团队存储参数无效。")?;
    if child.stdin.take().unwrap().write_all(&bytes).is_err() {
        let _ = child.kill(); let _ = child.wait();
        return Err("无法发送团队存储请求。".into());
    }
    let mut result = None;
    let mut last_log = String::new();
    let mut last_log_at = std::time::Instant::now();
    for line in BufReader::new(child.stdout.take().unwrap()).lines() {
        let line = match line { Ok(v) => v, Err(_) => { let _ = child.kill(); break; } };
        if let Ok(value) = serde_json::from_str::<Value>(&line) {
            if let Some(progress) = value.get("progress") {
                let mut payload = if progress.is_object() { progress.clone() }
                                  else { json!({"message": progress.as_str().unwrap_or("")}) };
                payload["operation"] = json!(operation);
                let message = payload.get("message").and_then(Value::as_str).unwrap_or("");
                let line = if let Some(percent) = payload.get("percent").and_then(Value::as_f64) {
                    format!("{message} · {percent:.1}%")
                } else { message.to_string() };
                if line != last_log || last_log_at.elapsed().as_secs() >= 10 {
                    log(app, operation, &line); last_log = line; last_log_at = std::time::Instant::now();
                }
                if payload.get("log_only").and_then(Value::as_bool) != Some(true) {
                    let _ = app.emit("team-transfer", payload);
                }
            } else if value.get("ok").is_some() {
                result = Some(value);
            }
        }
    }
    let status = child.wait().map_err(|_| "团队存储进程未正常结束。")?;
    finish_result(operation, result, status.success())
}

fn finish_result(operation: &str, result: Option<Value>, exited_ok: bool) -> Result<Value, String> {
    let mut envelope = result.ok_or("团队存储未返回结果，请刷新后确认远端版本。")?;
    if envelope.get("ok").and_then(Value::as_bool) != Some(true) || !exited_ok {
        return Err(envelope.get("message").and_then(Value::as_str).unwrap_or("团队存储操作失败。").into());
    }
    let value = envelope.get_mut("value").ok_or("团队存储返回的结果不完整。")?.take();
    // A missing index is unknown, not a successful check with zero updates.
    if operation == "check" && !value.get("projects").is_some_and(Value::is_array) {
        return Err("团队版本检查未返回有效项目列表，请重新检查。".into());
    }
    if operation == "files" && !(value.get("files").and_then(Value::as_array).is_some_and(|v| v.len() <= 100)
        && value.get("total").and_then(Value::as_u64).is_some()
        && value.get("offset").and_then(Value::as_u64).is_some()) {
        return Err("团队版本检查未返回有效的文件清单分页。".into());
    }
    let nonempty = |key: &str| value.get(key).and_then(Value::as_str).is_some_and(|s| !s.is_empty());
    let result_complete = match operation {
        "project_trash" => nonempty("project") && nonempty("trash_id"),
        "project_restore" => nonempty("project"),
        "cache_prune" => value.get("removed").and_then(Value::as_u64).is_some()
            && value.get("bytes").and_then(Value::as_u64).is_some(),
        _ => true,
    };
    if !result_complete { return Err("团队维护操作未返回完整结果；请刷新核对。".into()); }
    Ok(value)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn team_maintenance_requires_confirmed_result() {
        for (operation, result) in [
            ("project_trash", json!({"project":"p-test","trash_id":"trash-id"})),
            ("project_restore", json!({"project":"p-test"})),
            ("cache_prune", json!({"removed":0,"bytes":0})),
        ] {
            assert!(finish_result(operation, Some(json!({"ok":true,"value":{}})), true).is_err());
            assert_eq!(finish_result(operation, Some(json!({"ok":true,"value":result})), true).unwrap(), result);
        }
    }

    #[test]
    fn check_rejects_missing_or_invalid_index_but_accepts_empty_projects() {
        for invalid in [json!({"ok":true}), json!({"ok":true,"value":{}}),
                        json!({"ok":true,"value":{"projects":null}})] {
            assert!(finish_result("check", Some(invalid), true).is_err());
        }
        let index = json!({"projects":[],"checked_at":42});
        assert_eq!(finish_result("check", Some(json!({"ok":true,"value":index})), true).unwrap(), index);
    }

    #[test]
    fn check_preserves_worker_errors_and_requires_successful_exit() {
        assert_eq!(finish_result("check", Some(json!({"ok":false,"message":"离线"})), false).unwrap_err(), "离线");
        assert!(finish_result("check", Some(json!({"ok":true,"value":{"projects":[]}})), false).is_err());
        assert!(finish_result("check", None, true).is_err());
    }

    #[test]
    fn files_accepts_paged_result_and_rejects_incomplete_payload() {
        let page = json!({"files":[],"total":0,"offset":0});
        assert_eq!(finish_result("files", Some(json!({"ok":true,"value":page})), true).unwrap(), page);
        assert!(finish_result("files", Some(json!({"ok":true,"value":{"files":[]}})), true).is_err());
    }

    #[test]
    fn transfer_logs_are_bounded_private_and_strip_control_characters() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("logs/team-sftp.log");
        append_log(&path, "download", "SFTP 下载\r\n文件\0").unwrap();
        let text = std::fs::read_to_string(&path).unwrap();
        assert!(text.contains("[download] SFTP 下载文件"));
        assert_eq!(text.lines().count(), 1);
        std::fs::write(&path, vec![b'x'; 2 * 1024 * 1024 + 1]).unwrap();
        append_log(&path, "download", "操作完成").unwrap();
        assert!(path.with_extension("log.1").exists());
        assert!(std::fs::metadata(&path).unwrap().len() < 3000);
        #[cfg(unix)] {
            use std::os::unix::fs::PermissionsExt;
            assert_eq!(std::fs::metadata(path).unwrap().permissions().mode() & 0o777, 0o600);
        }
    }
}
