//! Operation-specific bridge to an owned Science session. Local cookies stay native.
use serde_json::{json, Value};
use std::io::Write;
use std::path::Path;
use std::process::{Command, Stdio};

pub fn ssh_approvals(root: &Path, change: Option<(Vec<String>, bool, String)>) -> Result<Value, String> {
    let cfg = super::config::load_from(&super::config::default_dir())
        .map_err(|_| "无法读取 CSSwitch 设置。")?;
    let bin = super::science_bin();
    let (status, url_command) = if cfg.mode == "official" {
        let (mut status_command, url_command) = native_commands(&bin)?;
        let output = status_command
            .output()
            .map_err(|_| "无法查询官方 Science 状态。")?;
        if !output.status.success() {
            return Err("无法查询官方 Science 状态。".into());
        }
        let status = serde_json::from_slice::<Value>(&output.stdout)
            .map_err(|_| "官方 Science 返回的状态无法解析。")?;
        (status, url_command)
    } else {
        let session = super::science_shared::load(&super::shared_root())?
            .ok_or("请先在提供商页面启动第三方 Science。")?;
        let status = super::science_shared::status(&bin, &session)?;
        if !super::science_shared::owns_status(&status, &session) {
            return Err("请先在提供商页面启动第三方 Science。".into());
        }
        (status, super::science_shared::command(&bin, &session, "url"))
    };
    if status["running"].as_bool() != Some(true) {
        return Err("请先打开官方 Science。".into());
    }
    let port = status["port"].as_u64().and_then(|port| u16::try_from(port).ok())
        .filter(|port| *port > 0).ok_or("Science 未报告有效的本机端口。")?;
    let pid = status["pid"].as_u64().filter(|pid| *pid > 0)
        .ok_or("Science 未报告有效的服务进程。")?;
    let instance = format!("{}:{port}:{pid}:{}", cfg.mode, status["started_at"]);
    let params = match change {
        Some((hosts, enabled, expected)) if expected == instance => json!({ "hosts": hosts, "enabled": enabled }),
        Some(_) => return Err("Science 服务已切换，请重新加载 SSH 主机列表。".into()),
        None => json!({}),
    };
    let mut result = bridge_request(root, url_command, port, json!({
        "operation": "ssh_approvals", "params": params
    }))?;
    result["instance"] = json!(instance);
    Ok(result)
}

pub(super) fn native_commands(bin: &Path) -> Result<(Command, Command), String> {
    let mut status = crate::platform::command(bin);
    let mut url = crate::platform::command(bin);
    status.arg("status");
    url.arg("url");
    #[cfg(windows)]
    {
        let (data, _, config) = super::science_shared::windows_layout_paths(&super::science_shared::home()?)?;
        for command in [&mut status, &mut url] {
            command.arg("--data-dir").arg(&data);
            if config.is_file() {
                command.arg("--config").arg(&config);
            }
        }
    }
    Ok((status, url))
}

pub fn manage(root: &Path, operation: &str, mut params: Value) -> Result<Value, String> {
    if ![
        "list",
        "add_local",
        "add_remote",
        "install",
        "export_science",
        "attach",
        "detach",
        "enabled",
        "remove",
        "tools",
        "grant",
        "authorize",
        "skills_list",
        "skills_content",
        "skills_enabled",
        "skills_import",
        "skills_update",
        "skills_remove",
    ]
    .contains(&operation)
    {
        return Err("不支持的 MCP 管理操作。".into());
    }
    if operation == "add_local" {
        if let Some(command) = params.get("command").and_then(Value::as_str) {
            if !Path::new(command).is_absolute() {
                let executable = super::proc::find_exe(command).ok_or("找不到 MCP 可执行文件，请安装或填写绝对路径。")?;
                params["command"] = json!(executable);
            }
        }
    }
    let session = super::science_shared::load(&super::shared_root())?
        .ok_or("请先在提供商页面启动第三方 Science。")?;
    let bin = super::science_bin();
    if !super::science_shared::owns_status(
        &super::science_shared::status(&bin, &session)?,
        &session,
    ) {
        return Err("请先在提供商页面启动 CSSwitch 所管理的第三方 Science。".into());
    }
    if operation == "install" || operation == "export_science" {
        let cfg = super::config::load_from(&super::config::default_dir())
            .map_err(|_| "无法读取网关端口。")?;
        let script = root.join("scripts/science-connector-run.py");
        if !script.is_file() { return Err("缺少本机连接器资源，请重新安装 CSSwitch。".into()); }
        params["home"] = json!(session.home);
        params["launcher"] = json!(script);
        params["proxy_port"] = json!(cfg.proxy_port);
        params["node"] = json!(super::proc::find_exe("node"));
    }
    let mut value = bridge_request(root, super::science_shared::command(&bin, &session, "url"), session.port, json!({
        "data_dir": session.data_dir, "auth_dir": session.config.parent().unwrap().join("auth"),
        "home": session.home, "operation": operation, "params": params
    }))?;
    if operation == "list" {
        let active = super::science_ui::running_policy(&session.config).unwrap_or(false);
        value["localMcpActive"] = json!(active);
        if active {
            if let Some(connectors) = value["connectors"].as_array_mut() {
                for c in connectors {
                    if c["source"] == "bundled" && ["pubmed", "biorxiv", "chembl", "clinical-trials"].iter().any(|name| c["name"] == *name) {
                        c["policyDisabled"] = json!(true);
                        c["enabled"] = json!(false);
                        c["connectionStatus"] = json!("disabled");
                    }
                }
            }
        }
    }
    if operation == "authorize" {
        if let Some(link) = value.get("authorizeUrl").and_then(Value::as_str) {
            let url = url::Url::parse(link).map_err(|_| "授权地址无效。")?;
            if url.scheme() != "https"
                || url.host_str().is_none()
                || !url.username().is_empty()
                || url.password().is_some()
            {
                return Err("授权地址不受支持。".into());
            }
            super::open_in_browser(link)?;
        }
        if let Some(object) = value.as_object_mut() {
            object.remove("authorizeUrl");
        }
    }
    Ok(value)
}

fn bridge_request(root: &Path, mut command: Command, port: u16, mut input: Value) -> Result<Value, String> {
    // The single-use nonce and cookies belong to the selected local service.
    let output = command
        .output()
        .map_err(|_| "无法获取 Science 本地会话。")?;
    if !output.status.success() {
        return Err("无法获取 Science 本地会话。".into());
    }
    let link = super::first_http_url(&String::from_utf8_lossy(&output.stdout))
        .ok_or("Science 未返回本地会话地址。")?;
    let url = url::Url::parse(&link).map_err(|_| "Science 本地地址无效。")?;
    if url.scheme() != "http"
        || !matches!(url.host_str(), Some("127.0.0.1" | "localhost"))
        || url.port() != Some(port)
        || !url.username().is_empty()
        || url.password().is_some()
    {
        return Err("Science 返回的地址不属于 CSSwitch 当前会话。".into());
    }
    let nonce = url
        .query_pairs()
        .find(|(k, _)| k == "nonce")
        .map(|(_, v)| v.into_owned())
        .ok_or("Science 地址缺少本地会话凭据。")?;
    let python = super::proc::find_exe("python3").ok_or("Science 管理需要 Python 3。")?;
    let mut child = crate::platform::command(python)
        .arg(root.join("scripts/science-mcp-manage.py"))
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|_| "无法启动 Science 管理组件。")?;
    input["base"] = json!(format!("http://127.0.0.1:{port}"));
    input["nonce"] = json!(nonce);
    let bytes = serde_json::to_vec(&input).map_err(|_| "Science 管理参数无效。")?;
    if child.stdin.take().unwrap().write_all(&bytes).is_err() {
        let _ = child.kill();
        let _ = child.wait();
        return Err("无法发送 Science 管理请求。".into());
    }
    let result = child
        .wait_with_output()
        .map_err(|_| "Science 管理组件未完成。")?;
    let data: Value = serde_json::from_slice(&result.stdout)
        .map_err(|_| "Science 管理请求超时或组件返回异常，请刷新重试。")?;
    if data.get("ok").and_then(Value::as_bool) != Some(true) {
        return Err(data
            .get("message")
            .and_then(Value::as_str)
            .unwrap_or("Science 管理失败。")
            .into());
    }
    Ok(data.get("value").cloned().unwrap_or(json!({})))
}
