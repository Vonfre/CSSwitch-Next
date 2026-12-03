//! Local Science page entry points and the isolated official-account window.
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, Instant};
use tauri::Manager;
use url::Url;

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum PageMode { Official, ThirdParty }

pub(super) fn subscription_opened_window(operation: &str, result: &serde_json::Value) -> bool {
    match operation {
        "switch" | "sync_login" | "recover" => result["opened_science"].as_bool() == Some(true),
        "hot_enable" | "hot_disable" | "pause_switch" => result["same_process"].as_bool() == Some(false),
        _ => false,
    }
}

#[derive(Clone, Debug, PartialEq, Eq, serde::Deserialize)]
pub(super) struct OfficialInstance {
    port: u16,
    pid: u32,
    started_at: Option<String>,
    version: Option<String>,
}

pub(super) struct OfficialWindow {
    label: String,
    instance: OfficialInstance,
    proxy_pid: u32,
}

fn official_instance(status: &mut Command) -> Result<Option<OfficialInstance>, String> {
    let out = status.output().map_err(|_| "无法查询官方 Science 状态。")?;
    if !out.status.success() { return Err("无法查询官方 Science 状态。".into()); }
    let value: serde_json::Value = serde_json::from_slice(&out.stdout)
        .map_err(|_| "无法确认官方 Science 的运行状态。")?;
    match value["running"].as_bool() {
        Some(false) => Ok(None),
        Some(true) => serde_json::from_value::<OfficialInstance>(value).ok()
            .filter(|instance| instance.port != 0 && instance.pid != 0)
            .map(Some).ok_or_else(|| "Science 未报告有效的服务进程和端口。".into()),
        None => Err("无法确认官方 Science 的运行状态。".into()),
    }
}

pub(super) fn running_official_instance() -> Result<Option<OfficialInstance>, String> {
    let (mut status, _) = super::mcp::native_commands(&super::science_bin())?;
    official_instance(&mut status)
}

fn window_navigation(url: &Url, port: u16) -> bool {
    // Wry also asks about subframes. Science uses same-origin blobs and
    // empty or srcdoc frames for file previews.
    if matches!(url.as_str(), "about:blank" | "about:srcdoc") { return true; }
    if url.scheme() == "blob" {
        return Url::parse(url.path()).is_ok_and(|inner| official_origin(&inner, port));
    }
    official_origin(url, port)
}

fn official_origin(url: &Url, port: u16) -> bool {
    url.scheme() == "http" && url.host_str() == Some("localhost") && url.port() == Some(port)
        && url.username().is_empty() && url.password().is_none()
}

fn resumable_page(url: &Url, port: u16) -> bool {
    official_origin(url, port)
        && !matches!(url.path().trim_end_matches('/'), "/login" | "/setup")
        && !url.query_pairs().any(|(key, _)| key == "nonce")
}

pub(super) fn close_official_window(app: &tauri::AppHandle) -> Result<(), String> {
    let state = app.state::<std::sync::Mutex<super::AppState>>();
    let label = super::lock(&state).official_window.as_ref().map(|w| w.label.clone());
    if let Some(window) = label.as_deref().and_then(|label| app.get_webview_window(label)) {
        window.destroy().map_err(|_| "无法关闭旧的 Science 窗口。")?;
    }
    super::lock(&state).official_window = None;
    Ok(())
}

fn focus_current(app: &tauri::AppHandle, instance: &OfficialInstance) -> Result<bool, String> {
    let state = app.state::<std::sync::Mutex<super::AppState>>();
    let existing = {
        let mut st = super::lock(&state);
        let proxy = st.science_ui.as_mut()
            .and_then(|p| matches!(p.try_wait(), Ok(None)).then(|| p.id()));
        st.official_window.as_ref()
            .filter(|w| &w.instance == instance && Some(w.proxy_pid) == proxy)
            .map(|w| (w.label.clone(), st.science_ui_port))
    };
    let Some((label, port)) = existing else { return Ok(false) };
    let Some(window) = app.get_webview_window(&label) else { return Ok(false) };
    if !window.url().is_ok_and(|url| resumable_page(&url, port)) {
        return Ok(false);
    }
    if window.is_minimized().unwrap_or(false) {
        window.unminimize().map_err(|_| "无法显示当前 Science 窗口。")?;
    }
    window.show().and_then(|_| window.set_focus())
        .map_err(|_| "无法显示当前 Science 窗口。")?;
    Ok(true)
}

fn open_window(app: &tauri::AppHandle, instance: OfficialInstance, link: &str) -> Result<(), String> {
    static SERIAL: AtomicU64 = AtomicU64::new(1);
    let state = app.state::<std::sync::Mutex<super::AppState>>();
    let (url, port, proxy_pid) = {
        let mut st = super::lock(&state);
        let entry = entry(app, &mut st, instance.port, link, PageMode::Official)?;
        let url = Url::parse(&entry).map_err(|_| "无法打开官方 Science 页面。")?;
        let pid = st.science_ui.as_ref().ok_or("Science 页面入口已关闭。")?.id();
        (url, st.science_ui_port, pid)
    };
    close_official_window(app)?;
    let label = format!("science-official-{}", SERIAL.fetch_add(1, Ordering::Relaxed));
    // A separate, nonpersistent cookie store uses only the native one-time
    // sign-in page. No Tauri capability grants this remote window IPC access.
    tauri::WebviewWindowBuilder::new(app, &label, tauri::WebviewUrl::External(url))
        .title("Claude Science · CSSwitch")
        .inner_size(1200., 820.).min_inner_size(600., 480.).center()
        .incognito(true)
        .disable_drag_drop_handler()
        .on_navigation(move |next| window_navigation(next, port))
        .on_new_window(|_, _| tauri::webview::NewWindowResponse::Deny)
        .on_download(move |_, event| match event {
            tauri::webview::DownloadEvent::Requested { url, .. } => window_navigation(&url, port),
            _ => true,
        })
        .build().map_err(|_| "无法创建官方 Science 窗口，请重新打开。")?;
    super::lock(&state).official_window = Some(OfficialWindow {label, instance, proxy_pid});
    Ok(())
}

fn native_page_link(url: &mut Command) -> Result<Option<String>, String> {
    let out = url.output().map_err(|_| "无法获取官方 Science 页面地址。")?;
    Ok(super::first_http_url(&String::from_utf8_lossy(&out.stdout)).filter(|_| out.status.success()))
}

#[tauri::command]
pub(super) async fn open_official_browser(app: tauri::AppHandle) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let _operation = super::RUNTIME_OPERATION.lock().unwrap_or_else(|e| e.into_inner());
        let cfg = super::config::load_from(&super::config::default_dir()).map_err(|_| "无法读取 Science 设置。")?;
        if cfg.mode != "official" { return Err("请先切换到官方账号模式。".into()); }
        let (mut status, mut url) = super::mcp::native_commands(&super::science_bin())?;
        let instance = official_instance(&mut status)?.ok_or("请先打开官方 Science。")?;
        let link = native_page_link(&mut url)?.ok_or("官方 Science 页面尚未就绪。")?;
        let state = app.state::<std::sync::Mutex<super::AppState>>();
        let page = entry(&app, &mut super::lock(&state), instance.port, &link, PageMode::Official)?;
        super::open_in_browser(&page).map_err(|_| "无法打开系统浏览器。")?;
        Ok("已在系统浏览器中打开官方 Science。".into())
    }).await.map_err(|_| "打开浏览器任务异常。".to_string())?
}

pub(super) fn open_official_page(app: &tauri::AppHandle, mut known: Option<OfficialInstance>, already_launched: bool) -> Result<(), String> {
    let (mut status, mut url) = super::mcp::native_commands(&super::science_bin())?;
    let deadline = Instant::now() + Duration::from_secs(20);
    let mut launched = already_launched;
    loop {
        let instance = match known.take() {
            Some(instance) => Some(instance),
            None => official_instance(&mut status)?,
        };
        if let Some(instance) = instance {
            if !launched && focus_current(app, &instance)? { return Ok(()); }
            if let Some(link) = native_page_link(&mut url)? {
                return open_window(app, instance, &link);
            }
        } else if !launched {
            super::open_official_direct(true)?;
            launched = true;
        }
        if Instant::now() >= deadline {
            return Err("官方 Science 页面尚未就绪，请完成官方客户端登录后从 CSSwitch 重新打开。".into());
        }
        std::thread::sleep(Duration::from_millis(350));
    }
}

pub fn entry(
    app: &tauri::AppHandle,
    state: &mut super::AppState,
    upstream: u16,
    native_url: &str,
    mode: PageMode,
) -> Result<String, String> {
    let mut link = url::Url::parse(native_url).map_err(|_| "Science 页面地址无效。")?;
    if link.scheme() != "http"
        || !matches!(link.host_str(), Some("localhost" | "127.0.0.1"))
        || link.port() != Some(upstream)
        || !link.username().is_empty()
        || link.password().is_some()
    {
        return Err("Science 页面地址不属于当前本地服务。".into());
    }
    let alive = state
        .science_ui
        .as_mut()
        .is_some_and(|child| matches!(child.try_wait(), Ok(None)));
    if !alive || state.science_ui_upstream != upstream || state.science_ui_mode != Some(mode) {
        super::kill_child(&mut state.science_ui);
        let root = super::asset_root(app).ok_or("找不到 Science 页面插件资源。")?;
        let ready = super::config::default_dir().join(format!(
            "ui-{}.json",
            super::proc::gen_secret().map_err(|_| "无法初始化页面入口。")?
        ));
        let (child, port) = start_proxy(
            &root,
            &super::config::default_dir().join("config.json"),
            &ready,
            upstream,
            mode,
        )?;
        state.science_ui = Some(child);
        state.science_ui_port = port;
        state.science_ui_upstream = upstream;
        state.science_ui_mode = Some(mode);
    }
    // Browsers scope cookies by hostname, without port. Give each mode a distinct host.
    link.set_host(Some(if mode == PageMode::Official { "localhost" } else { "127.0.0.1" }))
        .map_err(|_| "无法生成页面入口。")?;
    link.set_port(Some(state.science_ui_port))
        .map_err(|_| "无法生成页面入口。")?;
    Ok(link.into())
}

fn start_proxy(
    root: &Path,
    config: &Path,
    ready: &Path,
    upstream: u16,
    mode: PageMode,
) -> Result<(Child, u16), String> {
    let py = super::proc::find_exe("python3").ok_or("Science 页面插件需要 Python 3。")?;
    let mut child = crate::platform::command(py)
        .arg("-B")
        .arg(root.join("scripts/science-ui-proxy.py"))
        .arg("--upstream-port")
        .arg(upstream.to_string())
        .arg("--mode")
        .arg(if mode == PageMode::Official { "official" } else { "proxy" })
        .arg("--config")
        .arg(config)
        .arg("--ready")
        .arg(ready)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(if cfg!(test) { Stdio::inherit() } else { Stdio::null() })
        .spawn()
        .map_err(|_| "无法启动 Science 页面入口。")?;
    let mut port = None;
    // Allow a cold Python interpreter to start on slower machines. Readiness
    // requires a successful HTTP probe, not just the file announcing its port.
    for _ in 0..150 {
        if let Ok(bytes) = std::fs::read(ready) {
            port = serde_json::from_slice::<serde_json::Value>(&bytes)
                .ok()
                .and_then(|v| v["port"].as_u64())
                .and_then(|p| u16::try_from(p).ok());
            if port.is_some_and(|p| super::proc::http_health_path(p, "/__csswitch/health", 400)) {
                break;
            }
        }
        if !matches!(child.try_wait(), Ok(None)) {
            break;
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    let _ = std::fs::remove_file(ready);
    let Some(port) = port.filter(|p| super::proc::http_health_path(*p, "/__csswitch/health", 400))
    else {
        let _ = child.kill();
        let _ = child.wait();
        return Err("Science 页面入口启动失败，请重新打开 Science。".into());
    };
    Ok((child, port))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn subscription_actions_open_files_page_only_when_they_opened_a_science_window() {
        use serde_json::json;
        for operation in ["switch", "sync_login", "recover"] {
            assert!(subscription_opened_window(operation, &json!({"opened_science":true})));
            assert!(!subscription_opened_window(operation, &json!({})));
        }
        for operation in ["hot_enable", "hot_disable", "pause_switch"] {
            assert!(subscription_opened_window(operation, &json!({"same_process":false})));
            assert!(!subscription_opened_window(operation, &json!({"same_process":true})));
        }
        for operation in ["status", "usage", "priority", "select", "auto", "login"] {
            assert!(!subscription_opened_window(operation, &json!({"same_process":false})));
        }
    }

    #[test]
    fn official_window_allows_its_own_origin_and_preview_frames_only() {
        for href in ["http://localhost:14321/setup?nonce=fixture", "http://localhost:14321/projects/p",
            "about:blank", "about:srcdoc", "blob:http://localhost:14321/example"] {
            assert!(window_navigation(&Url::parse(href).unwrap(), 14321), "{href}");
        }
        for href in ["https://claude.ai/", "http://localhost:14322/", "http://127.0.0.1:14321/",
            "http://localhost.evil.example:14321/", "http://user@localhost:14321/",
            "tauri://localhost/", "https://tauri.localhost/", "file:///tmp/fixture",
            "blob:http://localhost:42/example", "blob:tauri://localhost/example", "data:text/html,test"] {
            assert!(!window_navigation(&Url::parse(href).unwrap(), 14321), "{href}");
        }
    }

    #[test]
    fn reopening_preserves_a_project_but_renews_a_pending_or_expired_login() {
        for path in ["/", "/projects/p", "/projects/p/artifacts/a?v=b"] {
            assert!(resumable_page(&Url::parse(&format!("http://localhost:2000{path}")).unwrap(), 2000));
        }
        for path in ["/login", "/login/", "/setup", "/?nonce=fixture"] {
            assert!(!resumable_page(&Url::parse(&format!("http://localhost:2000{path}")).unwrap(), 2000));
        }
        let active = OfficialInstance {port: 2000, pid: 5, started_at: Some("test1".into()), version: Some("fixture".into())};
        assert_ne!(active, OfficialInstance {pid: 6, ..active.clone()});
        assert_ne!(active, OfficialInstance {started_at: Some("test2".into()), ..active.clone()});
    }

    #[test]
    fn file_preferences_in_both_modes_preserve_third_party_translation_settings() {
        let mut cfg: super::super::config::Config = serde_json::from_str(
            r#"{"mode":"official","science_zh":true,"science_zh_online":true,"science_zh_engine":"api"}"#
        ).unwrap();
        apply_features(&mut cfg, Some(false), Some(false), Some(true), Some(false), Some("edge".into()));
        assert!(cfg.science_local_files && cfg.science_zh && cfg.science_zh_online && cfg.science_local_mcp);
        assert_eq!(cfg.science_zh_engine, "api");
        cfg.mode = "proxy".into();
        apply_features(&mut cfg, None, None, Some(false), None, None);
        assert!(!cfg.science_local_files && cfg.science_zh && cfg.science_zh_online);
        apply_features(&mut cfg, None, Some(false), Some(true), Some(false), Some("edge".into()));
        assert!(cfg.science_local_files && !cfg.science_zh && !cfg.science_zh_online);
        assert_eq!(cfg.science_zh_engine, "edge");
    }

    #[test]
    fn browser_entry_starts_with_its_own_health_endpoint() {
        let temp = tempfile::tempdir().unwrap();
        let ready = temp.path().join("ready.json");
        let config = temp.path().join("config.json");
        std::fs::write(&config, r#"{"science_zh":false}"#).unwrap();
        let root = Path::new(env!("CARGO_MANIFEST_DIR"))
            .parent()
            .unwrap()
            .parent()
            .unwrap();
        assert!(root.join("scripts/science-ui-proxy.py").is_file());
        let python = super::super::proc::find_exe("python3").unwrap();
        eprintln!("Page entry Python: {}", python.display());
        // Run the production launcher and actual Python proxy, without a Science
        // daemon. Entry readiness must never depend on the upstream /health route.
        let (mut child, port) =
            start_proxy(root, &config, &ready, 0, PageMode::Official).expect("page entry should start");
        let alive = matches!(child.try_wait(), Ok(None));
        let _ = child.kill();
        let _ = child.wait();
        assert!(alive);
        assert!(port > 0);
        assert!(!ready.exists());
    }
}

pub fn running_policy(config: &Path) -> Option<bool> {
    let text = std::fs::read_to_string(config).ok()?;
    let settings: toml::Value = toml::from_str(&text).ok()?;
    let Some(disabled) = settings
        .get("connectors")
        .and_then(|v| v.get("disabled"))
        .and_then(toml::Value::as_array)
    else {
        return Some(false);
    };
    Some(
        ["pubmed", "biorxiv", "chembl", "clinical-trials"]
            .iter()
            .all(|name| disabled.iter().any(|v| v.as_str() == Some(name))),
    )
}

fn apply_features(
    cfg: &mut super::config::Config,
    local_mcp: Option<bool>,
    zh: Option<bool>,
    local_files: Option<bool>,
    online_zh: Option<bool>,
    translation_engine: Option<String>,
) {
    if let Some(enabled) = local_files { cfg.science_local_files = enabled; }
    if cfg.mode != "proxy" { return; }
    if let Some(enabled) = local_mcp { cfg.science_local_mcp = enabled; }
    if let Some(enabled) = zh { cfg.science_zh = enabled; }
    if let Some(enabled) = online_zh { cfg.science_zh_online = enabled; }
    if let Some(engine) = translation_engine { cfg.science_zh_engine = engine; }
}

#[tauri::command]
pub async fn set_science_features(
    app: tauri::AppHandle,
    local_mcp: Option<bool>,
    zh: Option<bool>,
    local_files: Option<bool>,
    online_zh: Option<bool>,
    translation_engine: Option<String>,
) -> Result<serde_json::Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        if translation_engine.as_deref().is_some_and(|s| !matches!(s, "edge" | "api")) {
            return Err("不支持的翻译服务。".to_string());
        }
        let _guard = super::RUNTIME_OPERATION.lock().unwrap_or_else(|e| e.into_inner());
        let cfg = super::config::update(&super::config::default_dir(), |cfg| {
            apply_features(cfg, local_mcp, zh, local_files, online_zh, translation_engine);
        }).map_err(|_| "无法保存 Science 插件设置。")?;
        let pending = cfg.mode == "proxy" && super::sandbox_running_ours(cfg.sandbox_port) &&
            super::science_shared::load(&super::shared_root())?.and_then(|s| running_policy(&s.config)) != Some(cfg.science_local_mcp);
        let state = app.state::<std::sync::Mutex<super::AppState>>();
        let st = super::lock(&state);
        Ok(serde_json::json!({"mcp_pending": pending, "ui_open": st.science_ui.is_some(), "message": if pending { "插件设置已保存；MCP 策略在下次启动 Science 时生效。" } else { "设置已保存；通过 CSSwitch 打开的 Science 页面会自动应用插件设置。" }}))
    }).await.map_err(|_| "保存插件设置失败。".to_string())?
}
