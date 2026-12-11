use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::Duration;

use tauri::{
    menu::{CheckMenuItem, Menu, MenuItem, PredefinedMenuItem, Submenu},
    tray::TrayIconBuilder,
    Emitter, LogicalSize, Manager, PhysicalPosition, RunEvent, WindowEvent,
};

#[derive(serde::Deserialize)]
struct HostMenuEntry {
    id: String,
    label: String,
    selected: bool,
}

#[derive(serde::Deserialize)]
struct PetContextMenuPayload {
    mode: String,
    dnd_active: bool,
    hosts: Vec<HostMenuEntry>,
}

const PET_COMPACT_W: f64 = 108.0;
const PET_COMPACT_H: f64 = 108.0;
const PET_EXPANDED_W: f64 = 310.0;
const PET_EXPANDED_H: f64 = 340.0;

struct PetWindowState {
    expanded: bool,
    applied_delta: (i32, i32),
}

struct PetLayoutGuard(Mutex<PetWindowState>);

struct EngineGuard(Mutex<Option<Child>>);

impl EngineGuard {
    fn shutdown(&self) {
        if let Ok(mut slot) = self.0.lock() {
            if let Some(mut child) = slot.take() {
                // EOF lets the Python server exit and its PyInstaller parent reap it.
                drop(child.stdin.take());
                for _ in 0..100 {
                    match child.try_wait() {
                        Ok(Some(_)) => return,
                        Ok(None) => std::thread::sleep(Duration::from_millis(50)),
                        Err(_) => break,
                    }
                }
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    }
}

fn port_is_listening(port: u16) -> bool {
    let addr: SocketAddr = ([127, 0, 0, 1], port).into();
    TcpStream::connect_timeout(&addr, Duration::from_millis(150)).is_ok()
}

fn find_sidecar_binary() -> Option<PathBuf> {
    let exe = std::env::current_exe().ok()?;
    let dir = exe.parent()?;
    #[cfg(target_os = "windows")]
    let names = ["owhen-engine.exe", "owhen-engine-x86_64-pc-windows-msvc.exe"];
    #[cfg(not(target_os = "windows"))]
    let names = [
        "owhen-engine",
        "owhen-engine-aarch64-apple-darwin",
        "owhen-engine-x86_64-apple-darwin",
        "owhen-engine-x86_64-unknown-linux-gnu",
    ];
    for name in names {
        let cand = dir.join(name);
        if cand.is_file() {
            return Some(cand);
        }
    }
    // Dev fallback: desktop/src-tauri/binaries/
    if let Ok(cwd) = std::env::current_dir() {
        for base in [cwd.join("binaries"), cwd.join("src-tauri").join("binaries")] {
            for name in names {
                let cand = base.join(name);
                if cand.is_file() {
                    return Some(cand);
                }
            }
        }
    }
    None
}

fn spawn_embedded_engine(app: &tauri::App) -> Option<Child> {
    // Reuse an already-running local engine if present (e.g. during dev)
    if port_is_listening(18790) {
        return None;
    }
    let bin = find_sidecar_binary()?;
    let home_dir = std::env::var("ONLYWHEN_HOME")
        .ok()
        .filter(|s| !s.trim().is_empty())
        .map(PathBuf::from)
        .or_else(|| app.path().home_dir().ok().map(|h| h.join(".onlywhen")))?;
    let _ = std::fs::create_dir_all(&home_dir);

    let mut cmd = Command::new(&bin);
    cmd.args([
        "--home",
        &home_dir.to_string_lossy(),
        "start",
        "--foreground",
        "--desktop-owned",
    ]);
    cmd.stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::null());

    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }

    cmd.spawn().ok()
}

#[tauri::command]
fn open_external_url(url: String) -> Result<(), String> {
    let trimmed = url.trim();
    if !(trimmed.starts_with("https://") || trimmed.starts_with("http://")) {
        return Err("Only http/https URLs are allowed".into());
    }
    #[cfg(target_os = "macos")]
    let status = Command::new("open").arg(trimmed).status();
    #[cfg(target_os = "windows")]
    let status = Command::new("cmd").args(["/c", "start", "", trimmed]).status();
    #[cfg(all(not(target_os = "macos"), not(target_os = "windows")))]
    let status = Command::new("xdg-open").arg(trimmed).status();

    status
        .map_err(|e| format!("Failed to launch browser: {e}"))
        .and_then(|s| if s.success() { Ok(()) } else { Err("Browser launcher exited with error".into()) })
}

#[tauri::command]
fn show_main_window(app: tauri::AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.show();
        let _ = win.unminimize();
        let _ = win.set_focus();
    }
}

#[tauri::command]
fn focus_window(window: tauri::WebviewWindow) {
    let _ = window.set_focus();
}

#[tauri::command]
fn set_pet_visible(app: tauri::AppHandle, visible: bool) -> bool {
    if let Some(win) = app.get_webview_window("pet") {
        if visible {
            let _ = win.show();
        } else {
            let _ = win.hide();
        }
        return visible;
    }
    false
}

#[tauri::command]
fn get_pet_visible(app: tauri::AppHandle) -> bool {
    app.get_webview_window("pet")
        .and_then(|w| w.is_visible().ok())
        .unwrap_or(false)
}

#[tauri::command]
fn set_pet_expanded(app: tauri::AppHandle, expanded: bool) {
    let Some(win) = app.get_webview_window("pet") else {
        return;
    };
    let guard = app.state::<PetLayoutGuard>();
    let Ok(mut state) = guard.0.lock() else {
        return;
    };
    if state.expanded == expanded {
        return;
    }

    let scale = win.scale_factor().unwrap_or(1.0);
    let Ok(pos) = win.outer_position() else {
        return;
    };

    if expanded {
        let want_dx = -((PET_EXPANDED_W - PET_COMPACT_W) * scale).round() as i32;
        let want_dy = -((PET_EXPANDED_H - PET_COMPACT_H) * scale).round() as i32;
        let mut target_x = pos.x + want_dx;
        let mut target_y = pos.y + want_dy;

        if let Some(monitor) = win
            .current_monitor()
            .ok()
            .flatten()
            .or_else(|| win.primary_monitor().ok().flatten())
        {
            let mpos = monitor.position();
            target_x = target_x.max(mpos.x);
            target_y = target_y.max(mpos.y);
        }

        let applied = (target_x - pos.x, target_y - pos.y);
        let _ = win.set_position(PhysicalPosition::new(target_x, target_y));
        let _ = win.set_size(LogicalSize::new(PET_EXPANDED_W, PET_EXPANDED_H));
        state.expanded = true;
        state.applied_delta = applied;
    } else {
        let (dx, dy) = state.applied_delta;
        let target_x = pos.x - dx;
        let target_y = pos.y - dy;
        let _ = win.set_size(LogicalSize::new(PET_COMPACT_W, PET_COMPACT_H));
        let _ = win.set_position(PhysicalPosition::new(target_x, target_y));
        state.expanded = false;
        state.applied_delta = (0, 0);
    }
}

#[tauri::command]
fn show_pet_context_menu(
    app: tauri::AppHandle,
    window: tauri::WebviewWindow,
    payload: PetContextMenuPayload,
) -> Result<(), String> {
    let menu = Menu::new(&app).map_err(|e| e.to_string())?;

    let open_main = MenuItem::with_id(&app, "pet_open_main", "打开 OnlyWhen", true, None::<&str>)
        .map_err(|e| e.to_string())?;
    menu.append(&open_main).map_err(|e| e.to_string())?;
    menu.append(&PredefinedMenuItem::separator(&app).map_err(|e| e.to_string())?)
        .map_err(|e| e.to_string())?;

    // Submenu 1: 提醒模式（安静 / 实时 / 暂时勿扰）
    let mode_title = if payload.dnd_active {
        "提醒模式（勿扰中）"
    } else {
        "提醒模式"
    };
    let mode_sub = Submenu::new(&app, mode_title, true).map_err(|e| e.to_string())?;
    let is_companion = payload.mode == "companion";
    let m_silent = CheckMenuItem::with_id(
        &app,
        "pet_mode_silent",
        "安静模式",
        true,
        !is_companion,
        None::<&str>,
    )
    .map_err(|e| e.to_string())?;
    let m_companion = CheckMenuItem::with_id(
        &app,
        "pet_mode_companion",
        "实时模式",
        true,
        is_companion,
        None::<&str>,
    )
    .map_err(|e| e.to_string())?;
    mode_sub.append(&m_silent).map_err(|e| e.to_string())?;
    mode_sub.append(&m_companion).map_err(|e| e.to_string())?;
    mode_sub
        .append(&PredefinedMenuItem::separator(&app).map_err(|e| e.to_string())?)
        .map_err(|e| e.to_string())?;
    let dnd_30 = MenuItem::with_id(&app, "pet_dnd_30", "勿扰 30 分钟", true, None::<&str>)
        .map_err(|e| e.to_string())?;
    let dnd_60 = MenuItem::with_id(&app, "pet_dnd_60", "勿扰 1 小时", true, None::<&str>)
        .map_err(|e| e.to_string())?;
    mode_sub.append(&dnd_30).map_err(|e| e.to_string())?;
    mode_sub.append(&dnd_60).map_err(|e| e.to_string())?;
    if payload.dnd_active {
        let dnd_off = MenuItem::with_id(&app, "pet_dnd_off", "取消勿扰", true, None::<&str>)
            .map_err(|e| e.to_string())?;
        mode_sub.append(&dnd_off).map_err(|e| e.to_string())?;
    }
    menu.append(&mode_sub).map_err(|e| e.to_string())?;

    // Submenu 2: 当前设备
    let host_sub = Submenu::new(&app, "当前设备", true).map_err(|e| e.to_string())?;
    if payload.hosts.is_empty() {
        let local_item = CheckMenuItem::with_id(
            &app,
            "pet_host:local",
            "本机",
            true,
            true,
            None::<&str>,
        )
        .map_err(|e| e.to_string())?;
        host_sub.append(&local_item).map_err(|e| e.to_string())?;
    } else {
        for h in &payload.hosts {
            let item_id = format!("pet_host:{}", h.id);
            let item = CheckMenuItem::with_id(
                &app,
                item_id,
                &h.label,
                true,
                h.selected,
                None::<&str>,
            )
            .map_err(|e| e.to_string())?;
            host_sub.append(&item).map_err(|e| e.to_string())?;
        }
    }
    host_sub
        .append(&PredefinedMenuItem::separator(&app).map_err(|e| e.to_string())?)
        .map_err(|e| e.to_string())?;
    let manage_hosts =
        MenuItem::with_id(&app, "pet_manage_hosts", "管理设备…", true, None::<&str>)
            .map_err(|e| e.to_string())?;
    host_sub.append(&manage_hosts).map_err(|e| e.to_string())?;
    menu.append(&host_sub).map_err(|e| e.to_string())?;

    menu.append(&PredefinedMenuItem::separator(&app).map_err(|e| e.to_string())?)
        .map_err(|e| e.to_string())?;

    let hide_pet = MenuItem::with_id(&app, "pet_hide", "隐藏悬浮气泡", true, None::<&str>)
        .map_err(|e| e.to_string())?;
    let quit_app = MenuItem::with_id(&app, "pet_quit", "退出 OnlyWhen", true, None::<&str>)
        .map_err(|e| e.to_string())?;
    menu.append(&hide_pet).map_err(|e| e.to_string())?;
    menu.append(&quit_app).map_err(|e| e.to_string())?;

    window.popup_menu(&menu).map_err(|e| e.to_string())?;
    Ok(())
}

#[tauri::command]
fn prepare_for_update(app: tauri::AppHandle) {
    app.state::<EngineGuard>().shutdown();
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_updater::Builder::new().build())
        .plugin(tauri_plugin_process::init())
        .manage(EngineGuard(Mutex::new(None)))
        .manage(PetLayoutGuard(Mutex::new(PetWindowState {
            expanded: false,
            applied_delta: (0, 0),
        })))
        .invoke_handler(tauri::generate_handler![
            open_external_url,
            show_main_window,
            focus_window,
            set_pet_visible,
            get_pet_visible,
            set_pet_expanded,
            show_pet_context_menu,
            prepare_for_update
        ])
        .on_menu_event(|app, event| {
            let id = event.id().as_ref();
            match id {
                "pet_open_main" => show_main_window(app.clone()),
                "pet_hide" => {
                    let _ = set_pet_visible(app.clone(), false);
                }
                "pet_quit" => {
                    app.state::<EngineGuard>().shutdown();
                    app.exit(0);
                }
                "pet_mode_silent" => {
                    let _ = app.emit(
                        "pet-menu-action",
                        serde_json::json!({ "action": "mode", "mode": "silent" }),
                    );
                }
                "pet_mode_companion" => {
                    let _ = app.emit(
                        "pet-menu-action",
                        serde_json::json!({ "action": "mode", "mode": "companion" }),
                    );
                }
                "pet_dnd_30" => {
                    let _ = app.emit(
                        "pet-menu-action",
                        serde_json::json!({ "action": "dnd", "minutes": 30 }),
                    );
                }
                "pet_dnd_60" => {
                    let _ = app.emit(
                        "pet-menu-action",
                        serde_json::json!({ "action": "dnd", "minutes": 60 }),
                    );
                }
                "pet_dnd_off" => {
                    let _ = app.emit(
                        "pet-menu-action",
                        serde_json::json!({ "action": "dnd", "minutes": 0 }),
                    );
                }
                "pet_manage_hosts" => {
                    show_main_window(app.clone());
                    let _ = app.emit(
                        "main-navigate",
                        serde_json::json!({ "tab": "settings", "section": "link" }),
                    );
                }
                _ => {
                    if let Some(host_id) = id.strip_prefix("pet_host:") {
                        let _ = app.emit(
                            "pet-menu-action",
                            serde_json::json!({ "action": "select_host", "host_id": host_id }),
                        );
                    }
                }
            }
        })
        .setup(|app| {
            #[cfg(target_os = "macos")]
            {
                let _ = app.set_activation_policy(tauri::ActivationPolicy::Regular);
                if let Ok(default_menu) = Menu::default(app.handle()) {
                    let _ = app.set_menu(default_menu);
                }
            }

            // Auto-launch embedded sidecar engine so the desktop app works out-of-the-box
            if let Some(child) = spawn_embedded_engine(app) {
                let guard = app.state::<EngineGuard>();
                if let Ok(mut slot) = guard.0.lock() {
                    *slot = Some(child);
                };
            }

            // Place floating pet in bottom-right corner of primary monitor (compact size)
            if let Some(pet) = app.get_webview_window("pet") {
                if let Ok(Some(monitor)) = pet.primary_monitor() {
                    let size = monitor.size();
                    let scale = monitor.scale_factor();
                    let pet_w = (PET_COMPACT_W * scale) as i32;
                    let pet_h = (PET_COMPACT_H * scale) as i32;
                    let pad = (24.0 * scale) as i32;
                    let x = (size.width as i32 - pet_w - pad).max(0);
                    let y = (size.height as i32 - pet_h - pad - (48.0 * scale) as i32).max(0);
                    let _ = pet.set_position(PhysicalPosition::new(x, y));
                }

                // Background cursor hit-test so hover works reliably even when the pet window
                // is NOT focused (macOS WKWebView ignores mouseenter/mouseleave on inactive windows).
                let pet_hover_win = pet.clone();
                std::thread::spawn(move || {
                    let mut was_inside = false;
                    loop {
                        std::thread::sleep(Duration::from_millis(80));
                        if !pet_hover_win.is_visible().unwrap_or(false) {
                            if was_inside {
                                was_inside = false;
                                let _ = pet_hover_win.emit("pet-hover", false);
                            }
                            continue;
                        }
                        let inside = match (
                            pet_hover_win.cursor_position(),
                            pet_hover_win.outer_position(),
                            pet_hover_win.outer_size(),
                        ) {
                            (Ok(cur), Ok(pos), Ok(sz)) => {
                                let x0 = pos.x as f64;
                                let y0 = pos.y as f64;
                                let x1 = x0 + sz.width as f64;
                                let y1 = y0 + sz.height as f64;
                                cur.x >= x0 && cur.x <= x1 && cur.y >= y0 && cur.y <= y1
                            }
                            _ => false,
                        };
                        if inside != was_inside {
                            was_inside = inside;
                            let _ = pet_hover_win.emit("pet-hover", inside);
                        }
                    }
                });
            }

            // Hide main window on close button instead of quitting (macOS native habit)
            if let Some(main_win) = app.get_webview_window("main") {
                let win_clone = main_win.clone();
                main_win.on_window_event(move |event| {
                    if let WindowEvent::CloseRequested { api, .. } = event {
                        api.prevent_close();
                        let _ = win_clone.hide();
                    }
                });
            }

            // Always-visible Menu Bar / Tray icon (cannot be hidden)
            let open_item = MenuItem::with_id(app, "open", "打开 OnlyWhen", true, None::<&str>)?;
            let toggle_pet = MenuItem::with_id(app, "toggle_pet", "显示 / 隐藏桌面气泡", true, None::<&str>)?;
            let sep = PredefinedMenuItem::separator(app)?;
            let quit_item = MenuItem::with_id(app, "quit", "退出 OnlyWhen", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&open_item, &toggle_pet, &sep, &quit_item])?;

            let mut tray_builder = TrayIconBuilder::new()
                .menu(&menu)
                .tooltip("OnlyWhen")
                .show_menu_on_left_click(true)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "open" => show_main_window(app.clone()),
                    "toggle_pet" => {
                        let visible = get_pet_visible(app.clone());
                        let _ = set_pet_visible(app.clone(), !visible);
                    }
                    "quit" => {
                        app.state::<EngineGuard>().shutdown();
                        app.exit(0);
                    }
                    _ => {}
                });

            if let Some(icon) = app.default_window_icon() {
                #[cfg(target_os = "macos")]
                {
                    tray_builder = tray_builder.icon_templated(icon.clone());
                }
                #[cfg(not(target_os = "macos"))]
                {
                    tray_builder = tray_builder.icon(icon.clone());
                }
            }
            let _tray = tray_builder.build(app)?;

            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building OnlyWhen Desktop");

    app.run(|app_handle, event| {
        if matches!(event, RunEvent::Exit) {
            app_handle.state::<EngineGuard>().shutdown();
        }
    });
}
