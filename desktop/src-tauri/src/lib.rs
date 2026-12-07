use tauri::{
    menu::{Menu, MenuItem, PredefinedMenuItem},
    tray::TrayIconBuilder,
    Manager, PhysicalPosition, WindowEvent,
};

#[tauri::command]
fn show_main_window(app: tauri::AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.show();
        let _ = win.unminimize();
        let _ = win.set_focus();
    }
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
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![
            show_main_window,
            set_pet_visible,
            get_pet_visible
        ])
        .setup(|app| {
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
                    "quit" => app.exit(0),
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
        .run(tauri::generate_context!())
        .expect("error while running OnlyWhen Desktop");
}
