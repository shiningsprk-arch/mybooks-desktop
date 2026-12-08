// mybooks-desktop Tauri 壳：托盘、单实例、后端子进程生命周期与健康检查。
//
// 职责边界：
// - 后端（mybooks webserver + shim calibre）由 PyInstaller 打成
//   `<install>/backend/mybooks-backend.exe`，本壳只负责拉起/守护/优雅停止；
// - 首启向导写 `<app_config>/desktop.json`（数据目录/书库/端口/开机自启）；
// - 成功后窗口导航到 http://127.0.0.1:<port>/（内嵌 WebView2）；
// - 后端正常退出来自 mybooks 安装页的 os._exit(0)（上游靠 supervisor 拉起），
//   监控线程检测到进程退出/端口失联会自动重启。
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde::{Deserialize, Serialize};
use std::fs;
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager, Url};
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
struct DesktopConfig {
    data_dir: String,
    library: String,
    #[serde(default = "default_port")]
    port: u16,
    #[serde(default)]
    autostart: bool,
}

fn default_port() -> u16 {
    8080
}

struct BackendProc {
    child: Child,
    port: u16,
    control_port: u16,
    token: String,
}

#[derive(Default)]
struct AppState {
    backend: Mutex<Option<BackendProc>>,
    cfg: Mutex<Option<DesktopConfig>>,
    last_error: Mutex<Option<String>>,
    starting: AtomicBool,
    quitting: AtomicBool,
}

/// 安装根目录：壳 exe 所在目录（`<app>\MyBooks.exe`）。
fn install_dir() -> Option<PathBuf> {
    std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(|d| d.to_path_buf()))
}

fn default_data_dir() -> String {
    // 安装版：数据放安装目录下的 data\，卸载时由安装器保留。
    if let Some(dir) = install_dir() {
        return dir.join("data").to_string_lossy().into_owned();
    }
    match std::env::var("LOCALAPPDATA") {
        Ok(v) => format!("{}\\MyBooks", v),
        Err(_) => "C:\\MyBooks".to_string(),
    }
}

fn default_library() -> String {
    // 安装版：书库放安装目录下的 library\；calibre 要求路径 < 75 字符，
    // 安装目录过长时退回用户主目录，避免首启直接失败。
    if let Some(dir) = install_dir() {
        let candidate = dir.join("library");
        if candidate.to_string_lossy().chars().count() < 75 {
            return candidate.to_string_lossy().into_owned();
        }
    }
    match std::env::var("USERPROFILE") {
        Ok(v) => format!("{}\\MyBooks Library", v),
        Err(_) => "C:\\MyBooks Library".to_string(),
    }
}

fn config_path(app: &AppHandle) -> Result<PathBuf, String> {
    let dir = app
        .path()
        .app_config_dir()
        .map_err(|e| format!("无法定位配置目录: {e}"))?;
    Ok(dir.join("desktop.json"))
}

/// 读配置；环境变量（MYBOOKS_DATA_DIR / MYBOOKS_LIBRARY / MYBOOKS_PORT）可覆盖，
/// 便于开发期直接 `cargo run` 而不走首启向导。
fn load_config(app: &AppHandle) -> Result<Option<DesktopConfig>, String> {
    let path = config_path(app)?;
    let mut cfg = if path.is_file() {
        let text = fs::read_to_string(&path).map_err(|e| e.to_string())?;
        serde_json::from_str::<DesktopConfig>(&text).ok()
    } else {
        None
    };
    let mut configured = cfg.is_some();
    let mut base = cfg.take().unwrap_or_else(|| DesktopConfig {
        data_dir: default_data_dir(),
        library: default_library(),
        port: default_port(),
        autostart: false,
    });
    if let Ok(v) = std::env::var("MYBOOKS_DATA_DIR") {
        if !v.trim().is_empty() {
            base.data_dir = v;
            configured = true;
        }
    }
    if let Ok(v) = std::env::var("MYBOOKS_LIBRARY") {
        if !v.trim().is_empty() {
            base.library = v;
            configured = true;
        }
    }
    if let Ok(v) = std::env::var("MYBOOKS_PORT") {
        if let Ok(p) = v.parse::<u16>() {
            base.port = p;
        }
    }
    cfg = Some(base);
    Ok(if configured { cfg } else { None })
}

fn save_config(app: &AppHandle, cfg: &DesktopConfig) -> Result<(), String> {
    let path = config_path(app)?;
    if let Some(dir) = path.parent() {
        fs::create_dir_all(dir).map_err(|e| format!("创建配置目录失败: {e}"))?;
    }
    let text = serde_json::to_string_pretty(cfg).map_err(|e| e.to_string())?;
    fs::write(&path, text).map_err(|e| format!("写配置失败: {e}"))
}

fn backend_exe() -> Option<PathBuf> {
    if let Ok(p) = std::env::var("MYBOOKS_BACKEND_EXE") {
        let path = PathBuf::from(p);
        if path.is_file() {
            return Some(path);
        }
    }
    let exe = std::env::current_exe().ok()?;
    let dir = exe.parent()?;
    for candidate in [
        dir.join("backend").join("mybooks-backend.exe"),
        dir.join("mybooks-backend.exe"),
    ] {
        if candidate.is_file() {
            return Some(candidate);
        }
    }
    None
}

#[derive(Clone)]
struct HealthTarget {
    port: u16,
    control_port: u16,
    token: String,
}

#[derive(Clone, Copy, PartialEq)]
enum Health {
    Ok,
    /// The backend answers but its embedded MyReader static server is dead.
    ReaderDown,
    Down,
}

fn http_ok(port: u16) -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_secs(2)) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_secs(2)));
    let _ = stream.write_all(
        b"GET /api/startup/status HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n",
    );
    let mut buf = [0u8; 32];
    matches!(stream.read(&mut buf), Ok(n) if n >= 3 && buf.starts_with(b"HTT"))
}

/// Read the backend control server's `/health` JSON (token-authenticated).
fn control_health(target: &HealthTarget) -> Option<serde_json::Value> {
    if target.control_port == 0 {
        return None;
    }
    let addr = SocketAddr::from(([127, 0, 0, 1], target.control_port));
    let mut stream = TcpStream::connect_timeout(&addr, Duration::from_secs(2)).ok()?;
    let req = format!(
        "GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\nX-MyBooks-Token: {}\r\nConnection: close\r\n\r\n",
        target.token
    );
    stream.write_all(req.as_bytes()).ok()?;
    let _ = stream.set_read_timeout(Some(Duration::from_secs(2)));
    let mut text = String::new();
    stream.read_to_string(&mut text).ok()?;
    let (head, body) = text.split_once("\r\n\r\n")?;
    if !head.starts_with("HTTP/1.1 200") && !head.starts_with("HTTP/1.0 200") {
        return None;
    }
    serde_json::from_str(body.trim()).ok()
}

/// Health of the whole desktop backend: MyBooks itself plus the embedded
/// MyReader static server the control endpoint reports on.
fn backend_health(target: &HealthTarget) -> Health {
    if let Some(value) = control_health(target) {
        let reader = value.get("reader").and_then(|v| v.as_str()).unwrap_or("");
        let reader_port = value
            .get("reader_port")
            .and_then(|v| v.as_u64())
            .unwrap_or(0);
        // reader_port == 0 means this install has no MyReader static layer
        // (built-in epubjs/pdf.js fallback) — that is not a failure.
        if reader_port != 0 && reader != "ok" {
            return Health::ReaderDown;
        }
        return Health::Ok;
    }
    // The control thread is unreachable. Fall back to the MyBooks probe so a
    // transient control-endpoint hiccup does not restart a healthy backend.
    if http_ok(target.port) {
        Health::Ok
    } else {
        Health::Down
    }
}

fn spawn_backend(cfg: &DesktopConfig) -> Result<BackendProc, String> {
    let exe = backend_exe().ok_or_else(|| {
        "找不到 backend/mybooks-backend.exe（安装不完整或 MYBOOKS_BACKEND_EXE 未设置）"
            .to_string()
    })?;
    let data_dir = PathBuf::from(&cfg.data_dir);
    fs::create_dir_all(data_dir.join("logs")).map_err(|e| format!("创建数据目录失败: {e}"))?;
    let state_file = data_dir.join("backend.json");
    let _ = fs::remove_file(&state_file);
    let stdout = fs::File::create(data_dir.join("logs").join("backend-stdout.log"))
        .map_err(|e| format!("打开后端日志失败: {e}"))?;
    let stderr = stdout.try_clone().map_err(|e| e.to_string())?;

    let mut cmd = Command::new(&exe);
    cmd.arg("--port")
        .arg(cfg.port.to_string())
        .env("MYBOOKS_DATA_DIR", &cfg.data_dir)
        .env("MYBOOKS_LIBRARY", &cfg.library)
        .env("MYBOOKS_PARENT_PID", std::process::id().to_string())
        .stdin(Stdio::null())
        .stdout(Stdio::from(stdout))
        .stderr(Stdio::from(stderr));
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    let mut child = cmd.spawn().map_err(|e| format!("启动后端失败: {e}"))?;

    let deadline = Instant::now() + Duration::from_secs(240);
    loop {
        if Instant::now() > deadline {
            let _ = child.kill();
            return Err("后端启动超时（240s），请查看数据目录 logs/backend-stdout.log".into());
        }
        if let Ok(text) = fs::read_to_string(&state_file) {
            if let Ok(value) = serde_json::from_str::<serde_json::Value>(&text) {
                if let Some(err) = value.get("error").and_then(|x| x.as_str()) {
                    let _ = child.kill();
                    return Err(err.to_string());
                }
                if let Some(port) = value.get("port").and_then(|x| x.as_u64()) {
                    let control_port = value
                        .get("control_port")
                        .and_then(|x| x.as_u64())
                        .unwrap_or(0) as u16;
                    let token = value
                        .get("control_token")
                        .and_then(|x| x.as_str())
                        .unwrap_or("")
                        .to_string();
                    return Ok(BackendProc {
                        child,
                        port: port as u16,
                        control_port,
                        token,
                    });
                }
            }
        }
        if let Ok(Some(status)) = child.try_wait() {
            return Err(format!("后端进程提前退出（{status}），请查看 logs/backend-stdout.log"));
        }
        std::thread::sleep(Duration::from_millis(300));
    }
}

fn stop_backend(proc_: &mut BackendProc) {
    if proc_.control_port != 0 {
        let addr = SocketAddr::from(([127, 0, 0, 1], proc_.control_port));
        if let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_secs(2)) {
            let req = format!(
                "POST /shutdown HTTP/1.1\r\nHost: 127.0.0.1\r\nX-MyBooks-Token: {}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
                proc_.token
            );
            let _ = stream.write_all(req.as_bytes());
            let _ = stream.set_read_timeout(Some(Duration::from_secs(2)));
            let mut buf = [0u8; 256];
            let _ = stream.read(&mut buf);
        }
    }
    let pid = proc_.child.id();
    let deadline = Instant::now() + Duration::from_secs(12);
    while Instant::now() < deadline {
        if let Ok(Some(_)) = proc_.child.try_wait() {
            return;
        }
        std::thread::sleep(Duration::from_millis(200));
    }
    let _ = Command::new("taskkill")
        .args(["/PID", &pid.to_string(), "/T", "/F"])
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status();
    let _ = proc_.child.kill();
    let _ = proc_.child.wait();
}

fn navigate_to_backend(app: &AppHandle, port: u16) {
    if let Some(window) = app.get_webview_window("main") {
        if let Ok(url) = Url::parse(&format!("http://127.0.0.1:{port}/")) {
            let _ = window.navigate(url);
        }
        let _ = window.show();
        let _ = window.set_focus();
    }
}

fn start_backend_blocking(app: &AppHandle) -> Result<u16, String> {
    let state = app.state::<AppState>();
    if state.starting.swap(true, Ordering::SeqCst) {
        return Err("后端正在启动中".into());
    }
    let result: Result<u16, String> = (|| {
        let cfg = state
            .cfg
            .lock()
            .unwrap()
            .clone()
            .ok_or_else(|| "尚未完成首启设置".to_string())?;
        {
            let mut guard = state.backend.lock().unwrap();
            if let Some(mut old) = guard.take() {
                stop_backend(&mut old);
            }
        }
        let backend = spawn_backend(&cfg)?;
        let port = backend.port;
        *state.backend.lock().unwrap() = Some(backend);
        navigate_to_backend(app, port);
        Ok(port)
    })();
    match &result {
        Ok(_) => {
            *state.last_error.lock().unwrap() = None;
        }
        Err(err) => {
            *state.last_error.lock().unwrap() = Some(err.clone());
        }
    }
    state.starting.store(false, Ordering::SeqCst);
    result
}

fn spawn_start_thread(app: &AppHandle) {
    let handle = app.clone();
    std::thread::spawn(move || {
        let _ = start_backend_blocking(&handle);
    });
}

fn start_monitor(app: AppHandle) {
    std::thread::spawn(move || {
        let mut failures = 0u32;
        loop {
            std::thread::sleep(Duration::from_secs(5));
            let state = app.state::<AppState>();
            if state.quitting.load(Ordering::SeqCst) {
                return;
            }
            let target = state.backend.lock().unwrap().as_ref().map(|b| HealthTarget {
                port: b.port,
                control_port: b.control_port,
                token: b.token.clone(),
            });
            let health = match &target {
                Some(target) => backend_health(target),
                None => Health::Down,
            };
            if health == Health::Ok {
                failures = 0;
                continue;
            }
            failures += 1;
            if failures < 2 {
                continue;
            }
            if health == Health::ReaderDown {
                eprintln!("[monitor] MyReader static server unresponsive; restarting backend");
            }
            failures = 0;
            let handle = app.clone();
            std::thread::spawn(move || {
                let _ = start_backend_blocking(&handle);
            });
        }
    });
}

fn apply_autostart(app: &AppHandle, enable: bool) {
    use tauri_plugin_autostart::ManagerExt;
    let manager = app.autolaunch();
    let result = if enable {
        manager.enable()
    } else {
        manager.disable()
    };
    if let Err(err) = result {
        eprintln!("[desktop] 设置开机自启失败: {err}");
    }
}

fn show_main(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

fn open_in_browser(app: &AppHandle) {
    let port = app
        .state::<AppState>()
        .backend
        .lock()
        .unwrap()
        .as_ref()
        .map(|b| b.port);
    if let Some(port) = port {
        let _ = Command::new("cmd")
            .args(["/C", "start", "", &format!("http://127.0.0.1:{port}/")])
            .status();
    }
}

fn open_external_url(url: &str) {
    // 只放行浏览器/邮件协议；WebView 里的 target=_blank 外链交给系统默认程序。
    // 不用 `cmd /C start`：URL 里的 `&` 会被 cmd 当作命令分隔符（命令注入），
    // rundll32 直接接收 argv，不经过 shell。
    if !(url.starts_with("http://") || url.starts_with("https://")
        || url.starts_with("mailto:"))
    {
        return;
    }
    let _ = Command::new("rundll32.exe")
        .args(["url.dll,FileProtocolHandler", url])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn();
}

fn quit_app(app: &AppHandle) {
    let state = app.state::<AppState>();
    state.quitting.store(true, Ordering::SeqCst);
    if let Some(mut backend) = state.backend.lock().unwrap().take() {
        stop_backend(&mut backend);
    }
    app.exit(0);
}

fn build_tray(app: &AppHandle) -> tauri::Result<()> {
    let open = MenuItem::with_id(app, "open", "打开主界面", true, None::<&str>)?;
    let browser = MenuItem::with_id(app, "browser", "在浏览器打开", true, None::<&str>)?;
    let restart = MenuItem::with_id(app, "restart", "重启服务", true, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", "退出", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&open, &browser, &restart, &quit])?;
    let mut builder = TrayIconBuilder::with_id("main")
        .tooltip("MyBooks")
        .menu(&menu)
        // 左键直接唤起主窗口；右键仍然弹菜单。
        .show_menu_on_left_click(false)
        .on_tray_icon_event(|tray, event| {
            // Windows 上左键抬起和双击都会派发；两者都做幂等的 show_main，
            // 避免用户双击时因为吞掉第一次 Click 而毫无反应。
            let activate = matches!(
                event,
                TrayIconEvent::Click {
                    button: MouseButton::Left,
                    button_state: MouseButtonState::Up,
                    ..
                } | TrayIconEvent::DoubleClick {
                    button: MouseButton::Left,
                    ..
                }
            );
            if activate {
                show_main(tray.app_handle());
            }
        })
        .on_menu_event(|app, event| match event.id.as_ref() {
            "open" => show_main(app),
            "browser" => open_in_browser(app),
            "restart" => spawn_start_thread(app),
            "quit" => quit_app(app),
            _ => {}
        });
    if let Some(icon) = app.default_window_icon() {
        builder = builder.icon(icon.clone());
    }
    builder.build(app)?;
    Ok(())
}

// ---------------- 前端命令 ----------------

#[tauri::command]
fn get_bootstrap(app: AppHandle) -> serde_json::Value {
    let state = app.state::<AppState>();
    let cfg = state.cfg.lock().unwrap().clone();
    let (running, port) = {
        let guard = state.backend.lock().unwrap();
        (
            guard.is_some(),
            guard.as_ref().map(|b| b.port),
        )
    };
    let error = state.last_error.lock().unwrap().clone();
    serde_json::json!({
        "configured": cfg.is_some(),
        "dataDir": cfg.as_ref().map(|c| c.data_dir.clone()).unwrap_or_else(default_data_dir),
        "library": cfg.as_ref().map(|c| c.library.clone()).unwrap_or_else(default_library),
        "port": cfg.as_ref().map(|c| c.port).unwrap_or_else(default_port),
        "autostart": cfg.as_ref().map(|c| c.autostart).unwrap_or(false),
        "running": running,
        "webPort": port,
        "error": error,
    })
}

#[tauri::command]
fn get_status(app: AppHandle) -> serde_json::Value {
    let state = app.state::<AppState>();
    let (running, port) = {
        let guard = state.backend.lock().unwrap();
        (guard.is_some(), guard.as_ref().map(|b| b.port))
    };
    serde_json::json!({
        "running": running,
        "webPort": port,
        "error": state.last_error.lock().unwrap().clone(),
    })
}

#[tauri::command]
fn save_setup(
    app: AppHandle,
    data_dir: String,
    library: String,
    port: u16,
    autostart: bool,
) -> Result<(), String> {
    let data_dir = data_dir.trim().to_string();
    let library = library.trim().to_string();
    if data_dir.is_empty() || library.is_empty() {
        return Err("数据目录和书库目录不能为空".into());
    }
    if library.chars().count() >= 75 {
        return Err("书库路径过长：calibre 在 Windows 上要求少于 75 个字符".into());
    }
    let cfg = DesktopConfig {
        data_dir,
        library,
        port: if port == 0 { default_port() } else { port },
        autostart,
    };
    fs::create_dir_all(&cfg.data_dir).map_err(|e| format!("创建数据目录失败: {e}"))?;
    save_config(&app, &cfg)?;
    *app.state::<AppState>().cfg.lock().unwrap() = Some(cfg);
    apply_autostart(&app, autostart);
    spawn_start_thread(&app);
    Ok(())
}

#[tauri::command]
fn restart_backend(app: AppHandle) -> Result<(), String> {
    spawn_start_thread(&app);
    Ok(())
}

#[tauri::command]
fn quit_app_command(app: AppHandle) {
    quit_app(&app);
}

/// 注入到 mybooks 页面：target="_blank" 链接在 WebView 里的正确处理。
///
/// mybooks 前端大量 target="_blank"（管理端书籍卡片、阅读器入口、OPDS/WebDAV
/// 说明等）。WebView2 默认拒绝新窗口 + Nuxt SPA 的动态路由（如 /book/1）直接
/// 整页加载会 404，所以：
/// - 同源 target=_blank → 交给 Nuxt router 做客户端跳转（动态页可用）；
///   没有 router 时退化为整页跳转；
/// - 外链不拦截 → WebView2 触发 new-window，由 Rust 侧用系统浏览器打开。
const PAGE_INIT_SCRIPT: &str = r#"
(function () {
  if (window.__mybooksDesktopInit) return;
  window.__mybooksDesktopInit = true;
  function sameOrigin(u) {
    try { return u.origin === window.location.origin; } catch (e) { return false; }
  }
  // 这些路径由后端直接服务（阅读器 HTML、封面/提取、API、OPDS、WebDAV、
  // Docker 里的 MyReader 反代），不是 Nuxt 页面。交给前端 router 会被
  // generic `/:meta/:name?` 页面接住并去请求 `/api/read/1` → 404。
  function backendPath(path) {
    if (!path) return false;
    if (path === "/read" || path.indexOf("/read/") === 0) return true;
    if (path.indexOf("/readerx/") === 0) return true;
    if (path.indexOf("/get/") === 0) return true;
    if (path.indexOf("/api/") === 0) return true;
    if (path.indexOf("/static/") === 0) return true;
    if (path.indexOf("/__mybooks_static__/") === 0) return true;
    if (path === "/opds" || path.indexOf("/opds/") === 0) return true;
    if (path === "/webdav" || path.indexOf("/webdav/") === 0) return true;
    return false;
  }
  function go(href) {
    var u;
    try { u = new URL(href, window.location.href); } catch (e) { window.location.href = href; return; }
    if (!sameOrigin(u)) { window.location.href = href; return; }
    var target = u.pathname + u.search + u.hash;
    var nuxt = window.$nuxt;
    if (nuxt && nuxt.$router && !backendPath(u.pathname)) {
      nuxt.$router.push(target).catch(function () { window.location.href = href; });
    } else {
      window.location.href = href;
    }
  }
  document.addEventListener('click', function (e) {
    var node = e.target;
    while (node && node.nodeType === 1 && node.tagName !== 'A') node = node.parentNode;
    if (!node || node.tagName !== 'A') return;
    var href = node.getAttribute('href');
    if (!href || href.charAt(0) === '#') return;
    if (node.getAttribute('target') !== '_blank') return;
    e.preventDefault();
    e.stopPropagation();
    go(href);
  }, true);
  var _open = window.open;
  window.open = function (url) {
    if (!url) return null;
    var u;
    try { u = new URL(String(url), window.location.href); } catch (e) { return _open.apply(window, arguments); }
    if (sameOrigin(u)) { go(String(url)); return null; }
    return _open.apply(window, arguments);
  };
})();
"#;


fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            show_main(app);
        }))
        .plugin(tauri_plugin_autostart::init(
            tauri_plugin_autostart::MacosLauncher::LaunchAgent,
            None,
        ))
        .manage(AppState::default())
        .invoke_handler(tauri::generate_handler![
            get_bootstrap,
            get_status,
            save_setup,
            restart_backend,
            quit_app_command
        ])
        .setup(|app| {
            let handle = app.handle().clone();
            eprintln!("[setup] creating main window");
            let nav_app = handle.clone();
            let mut builder = tauri::WebviewWindowBuilder::new(
                app,
                "main",
                tauri::WebviewUrl::App("index.html".into()),
            )
            .title("MyBooks")
            .inner_size(1280.0, 860.0)
            .min_inner_size(960.0, 640.0)
            .visible(false)
            .center()
            .resizable(true)
            .initialization_script(PAGE_INIT_SCRIPT);
            // WebView2 默认把用户数据放 app_local_data_dir；受限环境（如
            // %LOCALAPPDATA% 不可写）可用该环境变量改到可写目录。
            if let Ok(dir) = std::env::var("MYBOOKS_WEBVIEW_DATA_DIR") {
                if !dir.trim().is_empty() {
                    builder = builder.data_directory(PathBuf::from(dir));
                }
            }
            let window = builder
                .on_new_window(move |url, _features| {
                    // mybooks 前端大量 target="_blank"（书籍详情/阅读器/OPDS 说明等）。
                    // WebView2/Tauri 默认 Deny 新窗口 → 点击毫无反应。这里：
                    //  - 本机后端 URL → 在同一个主窗口导航（保持单窗口模型）
                    //  - 外链（GitHub/应用商店/微信文章等）→ 系统默认浏览器
                    let host = url.host_str().unwrap_or("").to_ascii_lowercase();
                    let internal = host == "127.0.0.1" || host == "localhost"
                        || url.scheme() == "tauri";
                    if internal {
                        if let Some(win) = nav_app.get_webview_window("main") {
                            let _ = win.navigate(url.clone());
                            let _ = win.show();
                            let _ = win.set_focus();
                        }
                    } else {
                        open_external_url(url.as_str());
                    }
                    tauri::webview::NewWindowResponse::Deny
                })
                .build()?;
            eprintln!("[setup] loading config");
            let loaded = match load_config(&handle) {
                Ok(value) => value,
                Err(err) => {
                    eprintln!("[setup] load_config failed: {err}");
                    None
                }
            };
            *handle.state::<AppState>().cfg.lock().unwrap() = loaded.clone();
            // 托盘失败不应阻断应用（例如受限会话/无桌面 shell 环境）
            if let Err(err) = build_tray(&handle) {
                eprintln!("[setup] tray unavailable: {err}");
            }
            if loaded.is_some() {
                spawn_start_thread(&handle);
            } else {
                let _ = window.show();
            }
            start_monitor(handle);
            eprintln!("[setup] done");
            Ok(())
        })
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                // 关闭窗口 = 收进托盘，后端继续后台运行（下载/扫描/同步不中断）
                api.prevent_close();
                let _ = window.hide();
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building mybooks desktop")
        .run(|_app, _event| {});
}
