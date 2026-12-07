use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::Duration;

use tauri::{
    menu::{Menu, MenuItem, PredefinedMenuItem},
    tray::TrayIconBuilder,
    Manager, PhysicalPosition, RunEvent, WindowEvent,
};

struct EngineGuard(Mutex<Option<Child>>);

impl EngineGuard {
    fn shutdown(&self) {
        if let Ok(mut slot) = self.0.lock() {
            if let Some(mut child) = slot.take() {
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
        .or_else(|| app.path().app_data_dir().ok())?;
    let _ = std::fs::create_dir_all(&home_dir);

    let mut cmd = Command::new(&bin);
    cmd.args(["--home", &home_dir.to_string_lossy(), "action-server"])
        .stdin(Stdio::null())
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

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .manage(EngineGuard(Mutex::new(None)))
        .invoke_handler(tauri::generate_handler![
            show_main_window,
            focus_window,
            set_pet_visible,
            get_pet_visible
        ])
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

            // Place floating pet in bottom-right corner of primary monitor
            if let Some(pet) = app.get_webview_window("pet") {
                if let Ok(Some(monitor)) = pet.primary_monitor() {
                    let size = monitor.size();
                    let scale = monitor.scale_factor();
                    let pet_px = (290.0 * scale) as i32;
                    let pad = (24.0 * scale) as i32;
                    let x = (size.width as i32 - pet_px - pad).max(0);
                    let y = (size.height as i32 - pet_px - pad - (48.0 * scale) as i32).max(0);
                    let _ = pet.set_position(PhysicalPosition::new(x, y));
                }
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
