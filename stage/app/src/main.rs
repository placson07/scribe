#![windows_subsystem = "windows"]

mod audio;
mod cleanup;
mod controls;
mod dictionary;
mod hotkeys;
mod ledger;
mod paths;
mod storage;
mod taglish;
mod tinyasr;
mod universal;
mod update;
mod worker;

use paths::AppPaths;
use std::sync::atomic::{AtomicIsize, Ordering};
use std::sync::Arc;
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{Manager, State};
use windows::Win32::Foundation::HWND;
use windows::Win32::UI::WindowsAndMessaging::{GetForegroundWindow, IsIconic, IsWindowVisible};
use worker::AppRuntime;

static MAIN_HWND: AtomicIsize = AtomicIsize::new(0);

fn in_test() -> bool {
    std::env::var_os("NOVA_TEST")
        .map(|x| !x.is_empty())
        .unwrap_or(false)
}

#[link(name = "kernel32")]
extern "system" {
    fn CreateMutexW(attrs: *const u8, own: i32, name: *const u16) -> *mut u8;
    fn GetLastError() -> u32;
    fn CreateEventW(attrs: *const u8, manual: i32, state: i32, name: *const u16) -> *mut u8;
    fn WaitForSingleObject(h: *mut u8, ms: u32) -> u32;
    fn SetEvent(h: *mut u8) -> i32;
    fn CloseHandle(h: *mut u8) -> i32;
}
#[link(name = "user32")]
extern "system" {
    fn MessageBoxW(hwnd: *mut u8, text: *const u16, caption: *const u16, utype: u32) -> i32;
}
#[link(name = "shell32")]
extern "system" {
    fn ShellExecuteW(
        hwnd: *mut u8,
        op: *const u16,
        file: *const u16,
        params: *const u16,
        dir: *const u16,
        show: i32,
    ) -> *mut u8;
}

extern "C" {
    fn overlay_init() -> i32;
    fn overlay_show(status: i32, pos: i32, size: i32) -> i32;
    fn overlay_poll(volume: i32) -> i32;
    fn overlay_state() -> i32;
    fn overlay_visible() -> i32;
    fn overlay_width() -> i32;
    fn overlay_test_click(kind: i32) -> i32;
}

#[tauri::command]
async fn call(
    app: tauri::AppHandle,
    runtime: State<'_, Arc<AppRuntime>>,
    cmd: String,
) -> Result<String, String> {
    if cmd.contains(['\r', '\n']) {
        return Err("invalid".into());
    }
    if let Some(s) = cmd.strip_prefix("native:") {
        return native(&app, s);
    }
    if cmd == "demo" {
        return Ok(if std::env::args().any(|x| x == "--demo") {
            "true"
        } else {
            "false"
        }
        .into());
    }
    if cmd == "mode" {
        return Ok("false".into());
    }
    let rt = runtime.inner().clone();
    tauri::async_runtime::spawn_blocking(move || rt.dispatch(&cmd))
        .await
        .map_err(|_| "worker".to_string())?
}

fn show_error_box(msg: &str) {
    let text: Vec<u16> = msg.encode_utf16().chain(std::iter::once(0)).collect();
    let cap: Vec<u16> = "Scribe\0".encode_utf16().collect();
    unsafe {
        MessageBoxW(std::ptr::null_mut(), text.as_ptr(), cap.as_ptr(), 0x10);
    }
}

fn main() {
    let is_test = in_test();
    let mutex: Vec<u16> = (if is_test {
        "Local\\NovaLabTest11\0"
    } else {
        "Local\\NovaStageFrontend\0"
    })
    .encode_utf16()
    .collect();
    let ver_mutex: Vec<u16> = (if is_test {
        "Local\\NovaLabTest191\0"
    } else {
        "Local\\NovaStageVersion\0"
    })
    .encode_utf16()
    .collect();

    unsafe {
        let handle = CreateMutexW(std::ptr::null(), 0, mutex.as_ptr());
        if handle.is_null() || GetLastError() == 183 {
            let vh = CreateMutexW(std::ptr::null(), 0, ver_mutex.as_ptr());
            let same_ver = !vh.is_null() && GetLastError() == 183;
            if !vh.is_null() {
                CloseHandle(vh);
            }
            let name: Vec<u16> = (if is_test {
                "Local\\NovaStageRevealTest\0"
            } else {
                "Local\\NovaStageReveal\0"
            })
            .encode_utf16()
            .collect();
            let h = CreateEventW(std::ptr::null(), 0, 0, name.as_ptr());
            if !h.is_null() {
                SetEvent(h);
                CloseHandle(h);
            }
            if !same_ver && !is_test {
                let msg: Vec<u16> = "Scribe is already running.\0".encode_utf16().collect();
                let cap: Vec<u16> = "Scribe\0".encode_utf16().collect();
                MessageBoxW(std::ptr::null_mut(), msg.as_ptr(), cap.as_ptr(), 0x40);
            }
            return;
        }
        let _ver_handle = CreateMutexW(std::ptr::null(), 0, ver_mutex.as_ptr());
    }

    let app_paths = match AppPaths::resolve(is_test) {
        Ok(p) => p,
        Err(e) => {
            show_error_box(&format!("Scribe could not initialize storage: {e}"));
            return;
        }
    };
    if app_paths.find_tinyasr_dir().is_none() {
        show_error_box("Scribe could not find TinyASR runtime next to scribe.exe.");
        return;
    }

    std::env::set_var("NOVA_STAGE_PROFILE", &app_paths.profile_name);
    std::env::set_var(
        "WEBVIEW2_USER_DATA_FOLDER",
        app_paths.profile_dir.join("webview"),
    );
    std::env::set_var(
        "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
        r#"--disable-background-timer-throttling --disable-renderer-backgrounding --disable-backgrounding-occluded-windows --disable-background-networking --disable-component-update --disable-sync --host-resolver-rules="MAP * ~NOTFOUND""#,
    );
    if let Ok(exe) = std::env::current_exe() {
        std::env::set_var("NOVA_EXE", exe);
    }

    paths::debug_log(
        &app_paths.profile_dir,
        &format!(
            "startup: v2.0.0 pid={} is_test={is_test} portable={} profile={}",
            std::process::id(),
            app_paths.portable,
            app_paths.profile_name
        ),
    );
    let runtime = match AppRuntime::new(app_paths) {
        Ok(r) => Arc::new(r),
        Err(e) => {
            show_error_box(&format!("Scribe startup failed: {e}"));
            return;
        }
    };

    tauri::Builder::default()
        .manage(runtime)
        .setup(desktop)
        .on_window_event(|w, e| {
            if let tauri::WindowEvent::CloseRequested { api, .. } = e {
                if !in_test() || std::env::var_os("NOVA_TEST_TRAY").is_some() {
                    api.prevent_close();
                    let _ = w.hide();
                }
            }
        })
        .invoke_handler(tauri::generate_handler![call])
        .run(tauri::generate_context!())
        .expect("Scribe launch");
}

fn show_window(app: &tauri::AppHandle) {
    if let Some(w) = app.get_webview_window("main") {
        let _ = w.show();
        let _ = w.unminimize();
        let _ = w.set_focus();
    }
}

fn action(app: &tauri::AppHandle, id: &str) {
    if matches!(id, "open" | "preferences" | "history" | "quit") {
        show_window(app);
    }
    if let Some(w) = app.get_webview_window("main") {
        let _ = w.eval(format!("window.trayAction?.({:?})", id));
    }
}

fn desktop(app: &mut tauri::App) -> Result<(), Box<dyn std::error::Error>> {
    if unsafe { overlay_init() } == 0 {
        return Err("Unable to create recording indicator".into());
    }
    let menu = Menu::new(app)?;
    for (id, name) in [
        ("open", "Open Scribe"),
        ("record", "Record / Stop"),
        ("cancel", "Cancel recording"),
        ("preferences", "Microphone and shortcut"),
        ("quit", "Quit Scribe"),
    ] {
        let item = MenuItem::with_id(app, id, name, true, None::<&str>)?;
        menu.append(&item)?;
    }
    let mut pixels = vec![0u8; 32 * 32 * 4];
    for y in 0..32i32 {
        for x in 0..32i32 {
            if (x - 16).pow(2) + (y - 16).pow(2) > 244 {
                continue;
            }
            let bar = [(7, 4), (12, 9), (17, 6), (22, 10)]
                .iter()
                .any(|(s, h)| x >= *s && x < *s + 3 && (y - 16).abs() <= *h);
            let i = ((y * 32 + x) * 4) as usize;
            pixels[i..i + 4].copy_from_slice(if bar {
                &[77, 163, 255, 255]
            } else {
                &[18, 18, 20, 255]
            });
        }
    }
    let icon = tauri::image::Image::new_owned(pixels, 32, 32);
    let _tray = TrayIconBuilder::with_id("nova")
        .icon(icon.clone())
        .tooltip("Scribe • Starting")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, e| action(app, e.id().as_ref()))
        .on_tray_icon_event(|tray, e| {
            if matches!(
                e,
                TrayIconEvent::Click {
                    button: MouseButton::Left,
                    button_state: MouseButtonState::Up,
                    ..
                }
            ) {
                show_window(tray.app_handle());
            }
        })
        .build(app)?;
    let w = app.get_webview_window("main").ok_or("Missing Scribe window")?;
    if let Ok(hwnd) = w.hwnd() {
        MAIN_HWND.store(hwnd.0 as isize, Ordering::Release);
    }
    w.set_icon(icon)?;
    if std::env::args().any(|v| v == "--tray") {
        w.hide()?;
    }
    let handle = app.handle().clone();
    let test = in_test();
    let event_name: Vec<u16> = (if test {
        "Local\\NovaStageRevealTest\0"
    } else {
        "Local\\NovaStageReveal\0"
    })
    .encode_utf16()
    .collect();
    let event = unsafe { CreateEventW(std::ptr::null(), 0, 0, event_name.as_ptr()) } as usize;
    if event != 0 {
        std::thread::spawn(move || {
            while unsafe { WaitForSingleObject(event as *mut u8, 0xffff_ffff) } == 0 {
                show_window(&handle);
            }
        });
    }
    Ok(())
}

fn native(app: &tauri::AppHandle, cmd: &str) -> Result<String, String> {
    if in_test() && std::env::var_os("NOVA_TEST_SCENARIO").is_some() {
        if cmd == "inspect" {
            return Ok(serde_json::json!({
                "stage": unsafe { overlay_state() },
                "overlayVisible": unsafe { overlay_visible() } != 0,
                "overlayWidth": unsafe { overlay_width() },
                "windowVisible": app
                    .get_webview_window("main")
                    .map(|w| w.is_visible().unwrap_or(false))
                    .unwrap_or(false),
                "tray": app.tray_by_id("nova").is_some(),
            })
            .to_string());
        }
        if cmd == "show" {
            show_window(app);
            return Ok("{}".into());
        }
        if cmd == "close-window" {
            if let Some(w) = app.get_webview_window("main") {
                w.close().map_err(|e| e.to_string())?;
            }
            return Ok("{}".into());
        }
        if let Some(s) = cmd.strip_prefix("overlay-test:") {
            unsafe {
                overlay_test_click(s.parse().map_err(|_| "invalid")?);
            }
            return Ok("{}".into());
        }
    }
    if cmd == "hide" {
        if let Some(w) = app.get_webview_window("main") {
            w.hide().map_err(|e| e.to_string())?;
        }
    } else if cmd == "exit" {
        app.exit(0);
    } else if cmd == "window-active" {
        let raw = MAIN_HWND.load(Ordering::Acquire);
        let active = if raw != 0 {
            let hwnd = HWND(raw as *mut _);
            unsafe {
                GetForegroundWindow() == hwnd
                    && IsWindowVisible(hwnd).as_bool()
                    && !IsIconic(hwnd).as_bool()
            }
        } else {
            false
        };
        return Ok(active.to_string());
    } else if cmd == "startup" {
        return Ok(std::env::args().any(|v| v == "--tray").to_string());
    } else if let Some(url) = cmd.strip_prefix("open:") {
        if !url.starts_with("https://github.com/placson07/scribe/releases/") {
            return Err("invalid".into());
        }
        let op: Vec<u16> = "open\0".encode_utf16().collect();
        let file: Vec<u16> = format!("{url}\0").encode_utf16().collect();
        let rc = unsafe {
            ShellExecuteW(
                std::ptr::null_mut(),
                op.as_ptr(),
                file.as_ptr(),
                std::ptr::null(),
                std::ptr::null(),
                1,
            )
        } as isize;
        if rc <= 32 {
            return Err("open".into());
        }
    } else if let Some(s) = cmd.strip_prefix("theme:") {
        if let Some(w) = app.get_webview_window("main") {
            let next = match s {
                "light" => Some(tauri::Theme::Light),
                "dark" => Some(tauri::Theme::Dark),
                _ => None,
            };
            let _ = w.set_theme(next);
        }
    } else if let Some(s) = cmd.strip_prefix("tray:") {
        if let Some(t) = app.tray_by_id("nova") {
            let _ = t.set_tooltip(Some(format!("Scribe • {s}")));
        }
    } else if let Some(s) = cmd.strip_prefix("badge:") {
        let args: Vec<i32> = s.split(',').filter_map(|v| v.parse().ok()).collect();
        if args.len() != 3
            || !(0..=14).contains(&args[0])
            || !(0..=2).contains(&args[1])
            || !(80..=130).contains(&args[2])
        {
            return Err("invalid overlay".into());
        }
        unsafe {
            overlay_show(args[0], args[1], args[2]);
        }
    } else if let Some(s) = cmd.strip_prefix("level:") {
        return Ok(unsafe { overlay_poll(s.parse().unwrap_or(0)) }.to_string());
    } else {
        return Err("unknown native request".into());
    }
    Ok("{}".into())
}
