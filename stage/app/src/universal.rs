use crate::ledger::{self, now_secs};
use crate::storage::Store;
use serde_json::json;
use std::fs::OpenOptions;
use std::io::Write;
use std::mem::size_of;
use std::path::Path;
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant};
use uuid::Uuid;
use windows::core::PCWSTR;
use windows::Win32::Foundation::{CloseHandle, HANDLE, HWND, LPARAM, WPARAM};
use windows::Win32::Security::{GetTokenInformation, TokenElevation, TOKEN_ELEVATION, TOKEN_QUERY};
use windows::Win32::System::Com::{
    CoCreateInstance, CoInitializeEx, CoUninitialize, CLSCTX_INPROC_SERVER, COINIT_MULTITHREADED,
};
use windows::Win32::System::Threading::{
    OpenProcess, OpenProcessToken, QueryFullProcessImageNameW, PROCESS_NAME_FORMAT,
    PROCESS_QUERY_LIMITED_INFORMATION,
};
use windows::Win32::UI::Accessibility::{
    CUIAutomation, IUIAutomation, UIA_EditControlTypeId,
};
use windows::Win32::UI::Input::KeyboardAndMouse::{
    GetAsyncKeyState, SendInput, INPUT, INPUT_0, INPUT_KEYBOARD, KEYBDINPUT, KEYEVENTF_KEYUP,
    KEYEVENTF_UNICODE, VIRTUAL_KEY,
};
use windows::Win32::UI::WindowsAndMessaging::{
    GetClassNameW, GetForegroundWindow, GetGUIThreadInfo, GetWindowLongW, GetWindowTextW,
    GetWindowThreadProcessId, SendMessageTimeoutW, GUITHREADINFO, GWL_STYLE, SMTO_ABORTIFHUNG,
};

const EM_REPLACESEL: u32 = 0x00C2;

const BLOCKED_CLASSES: &[&str] = &[
    "Credential Dialog Xaml Host",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "Progman",
    "WorkerW",
    "Windows.UI.Core.CoreWindow",
];

const BLOCKED_EXES: &[&str] = &[
    "scribe.exe",
    "nova-lab.exe",
    "nova-1.9.1.exe",
    "consent.exe",
    "credentialuibroker.exe",
    "lockapp.exe",
];

const WIN32_EDIT_CLASSES: &[&str] = &["edit", "richeditd2dpt", "richedit50w", "richedit20w"];
const BLOCKED_EDIT_STYLE_MASK: i32 = 0x20 | 0x800 | 0x0800_0000;
const MODIFIER_VKS: &[i32] = &[0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C];

#[derive(Debug, Clone)]
pub struct UniversalTarget {
    pub hwnd: isize,
    pub pid: u32,
    pub exe_name: String,
    pub class_name: String,
    pub title: String,
    pub focus_hwnd: isize,
}

fn get_exe_name(pid: u32) -> Option<String> {
    unsafe {
        let h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid).ok()?;
        let mut buf = vec![0u16; 1024];
        let mut sz = buf.len() as u32;
        let ok = QueryFullProcessImageNameW(
            h,
            PROCESS_NAME_FORMAT(0),
            windows::core::PWSTR(buf.as_mut_ptr()),
            &mut sz,
        )
        .is_ok();
        let _ = CloseHandle(h);
        if !ok || sz == 0 {
            return None;
        }
        let full = String::from_utf16_lossy(&buf[..sz as usize]);
        Path::new(&full)
            .file_name()
            .and_then(|s| s.to_str())
            .map(|s| s.to_lowercase())
    }
}

fn token_elevated(pid: u32) -> Option<bool> {
    unsafe {
        let h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid).ok()?;
        let mut tok = HANDLE::default();
        let opened = OpenProcessToken(h, TOKEN_QUERY, &mut tok).is_ok();
        let _ = CloseHandle(h);
        if !opened {
            return None;
        }
        let mut elev = TOKEN_ELEVATION::default();
        let mut ret = 0u32;
        let ok = GetTokenInformation(
            tok,
            TokenElevation,
            Some(&mut elev as *mut _ as *mut _),
            size_of::<TOKEN_ELEVATION>() as u32,
            &mut ret,
        )
        .is_ok();
        let _ = CloseHandle(tok);
        if ok {
            Some(elev.TokenIsElevated != 0)
        } else {
            None
        }
    }
}

fn is_elevation_allowed(target_pid: u32) -> bool {
    let Some(self_elev) = token_elevated(std::process::id()) else {
        return false;
    };
    let Some(tgt_elev) = token_elevated(target_pid) else {
        return false;
    };
    !(tgt_elev && !self_elev)
}

fn window_class_name(hwnd: HWND) -> String {
    let mut buf = [0u16; 256];
    let n = unsafe { GetClassNameW(hwnd, &mut buf) };
    if n <= 0 {
        String::new()
    } else {
        String::from_utf16_lossy(&buf[..n as usize])
    }
}

fn window_title(hwnd: HWND) -> String {
    let mut buf = [0u16; 512];
    let n = unsafe { GetWindowTextW(hwnd, &mut buf) };
    if n <= 0 {
        String::new()
    } else {
        String::from_utf16_lossy(&buf[..n as usize])
    }
}

fn window_info(hwnd: HWND) -> Option<UniversalTarget> {
    if hwnd.0.is_null() {
        return None;
    }
    let mut pid = 0u32;
    let tid = unsafe { GetWindowThreadProcessId(hwnd, Some(&mut pid)) };
    if pid == 0 {
        return None;
    }
    let exe_name = get_exe_name(pid)?;
    let class_name = window_class_name(hwnd);
    let title = window_title(hwnd);
    let mut focus_hwnd = 0isize;
    if tid != 0 {
        let mut gti = GUITHREADINFO {
            cbSize: size_of::<GUITHREADINFO>() as u32,
            ..Default::default()
        };
        if unsafe { GetGUIThreadInfo(tid, &mut gti) }.is_ok() && !gti.hwndFocus.0.is_null() {
            focus_hwnd = gti.hwndFocus.0 as isize;
        }
    }
    Some(UniversalTarget {
        hwnd: hwnd.0 as isize,
        pid,
        exe_name,
        class_name,
        title,
        focus_hwnd,
    })
}

fn is_sensitive_name(name: &str) -> bool {
    if name.is_empty() {
        return false;
    }
    let n = name.to_lowercase();
    n.contains("password")
        || n.contains("passcode")
        || n.contains("one-time")
        || n.contains("otp")
        || n.contains("security code")
        || n.contains("cvv")
        || n.contains("cvc")
        || n.contains("card number")
        || n.contains("pin code")
        || n == "pin"
        || n.contains("verification code")
}

/// Native Rust UIA password/sensitive-field guard (replaces focus_guard.exe).
/// Runs on a disposable MTA thread with a 600 ms timeout so COM never conflicts with WebView2 STA.
pub fn check_focus_safe() -> (bool, String) {
    let (tx, rx) = mpsc::channel();
    let _ = thread::spawn(move || {
        let res = unsafe {
            let hr = CoInitializeEx(None, COINIT_MULTITHREADED);
            let need_uninit = hr.is_ok();
            let check = (|| -> Result<(bool, String), String> {
                let uia: IUIAutomation =
                    CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER)
                        .map_err(|e| format!("uia_create_{:?}", e.code()))?;
                let el = match uia.GetFocusedElement() {
                    Ok(e) => e,
                    Err(_) => return Ok((true, "no_uia_focus_element".into())),
                };
                let is_pw = el.CurrentIsPassword().map(|b| b.as_bool()).unwrap_or(false);
                if is_pw {
                    return Ok((false, "password_field".into()));
                }
                let cls = el
                    .CurrentClassName()
                    .map(|b| b.to_string())
                    .unwrap_or_default();
                if cls.to_lowercase().contains("credential") {
                    return Ok((false, "credential_dialog".into()));
                }
                let is_edit = el
                    .CurrentControlType()
                    .map(|t| t == UIA_EditControlTypeId)
                    .unwrap_or(false);
                let enabled = el.CurrentIsEnabled().map(|b| b.as_bool()).unwrap_or(true);
                if is_edit && !enabled {
                    return Ok((false, "disabled_control".into()));
                }
                let name = el.CurrentName().map(|b| b.to_string()).unwrap_or_default();
                if is_edit && name.chars().count() <= 64 && is_sensitive_name(&name) {
                    return Ok((false, "sensitive_field_name".into()));
                }
                Ok((true, "ok".into()))
            })();
            if need_uninit {
                CoUninitialize();
            }
            check.unwrap_or_else(|r| (true, r))
        };
        let _ = tx.send(res);
    });
    rx.recv_timeout(Duration::from_millis(600))
        .unwrap_or_else(|_| (true, "guard_timeout".into()))
}

/// Normalizes line/paragraph separators to spaces and strips Unicode Cc control chars.
pub fn sanitize_no_enter(text: &str) -> Option<String> {
    if text.is_empty() || text.contains('\0') {
        return None;
    }
    let normalized = text.replace("\r\n", "\n");
    let mut out = String::with_capacity(normalized.len());
    for ch in normalized.chars() {
        if matches!(ch, '\r' | '\n' | '\u{0085}' | '\u{2028}' | '\u{2029}') {
            out.push(' ');
        } else if ch.is_control() {
            continue;
        } else {
            out.push(ch);
        }
    }
    if out.trim().is_empty() {
        None
    } else {
        Some(out)
    }
}

pub fn capture_target(run_guard: bool) -> Option<UniversalTarget> {
    let hwnd = unsafe { GetForegroundWindow() };
    let info = window_info(hwnd)?;
    if info.pid == std::process::id() || BLOCKED_EXES.contains(&info.exe_name.as_str()) {
        return None;
    }
    if BLOCKED_CLASSES.contains(&info.class_name.as_str()) {
        return None;
    }
    if !is_elevation_allowed(info.pid) {
        return None;
    }
    if run_guard {
        let (safe, _) = check_focus_safe();
        if !safe {
            return None;
        }
    }
    Some(info)
}

fn target_matches(expected: &UniversalTarget) -> bool {
    let hwnd = unsafe { GetForegroundWindow() };
    if hwnd.0.is_null() || hwnd.0 as isize != expected.hwnd {
        return false;
    }
    let Some(cur) = window_info(hwnd) else {
        return false;
    };
    if cur.hwnd != expected.hwnd
        || cur.pid != expected.pid
        || cur.exe_name != expected.exe_name
        || cur.class_name != expected.class_name
    {
        return false;
    }
    if expected.focus_hwnd != 0
        && cur.focus_hwnd != 0
        && expected.focus_hwnd != expected.hwnd
        && cur.focus_hwnd != expected.hwnd
        && cur.focus_hwnd != expected.focus_hwnd
    {
        return false;
    }
    true
}

fn modifiers_pressed() -> bool {
    MODIFIER_VKS
        .iter()
        .any(|&vk| unsafe { (GetAsyncKeyState(vk) as u16 & 0x8000) != 0 })
}

fn wait_modifiers_released(timeout: Duration) -> bool {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        if !modifiers_pressed() {
            return true;
        }
        thread::sleep(Duration::from_millis(15));
    }
    false
}

fn send_utf16_units(units: &[u16]) -> u32 {
    let mut events = Vec::with_capacity(units.len() * 2);
    for &code in units {
        events.push(INPUT {
            r#type: INPUT_KEYBOARD,
            Anonymous: INPUT_0 {
                ki: KEYBDINPUT {
                    wVk: VIRTUAL_KEY(0),
                    wScan: code,
                    dwFlags: KEYEVENTF_UNICODE,
                    time: 0,
                    dwExtraInfo: 0,
                },
            },
        });
        events.push(INPUT {
            r#type: INPUT_KEYBOARD,
            Anonymous: INPUT_0 {
                ki: KEYBDINPUT {
                    wVk: VIRTUAL_KEY(0),
                    wScan: code,
                    dwFlags: KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                    time: 0,
                    dwExtraInfo: 0,
                },
            },
        });
    }
    unsafe { SendInput(&events, size_of::<INPUT>() as i32) }
}

fn try_send_em_replacesel(
    target: &UniversalTarget,
    text: &str,
    deadline: f64,
) -> Option<(&'static str, &'static str)> {
    if target.focus_hwnd == 0 {
        return None;
    }
    let child = HWND(target.focus_hwnd as *mut _);
    let cls = window_class_name(child).to_lowercase();
    if !WIN32_EDIT_CLASSES.contains(&cls.as_str()) {
        return None;
    }
    let mut child_pid = 0u32;
    unsafe {
        GetWindowThreadProcessId(child, Some(&mut child_pid));
    }
    if child_pid != target.pid {
        return None;
    }
    let style = unsafe { GetWindowLongW(child, GWL_STYLE) };
    if (style & BLOCKED_EDIT_STYLE_MASK) != 0 {
        return Some(("blocked", "edit_style_blocked"));
    }
    if !target_matches(target) || now_secs() >= deadline {
        return Some(("blocked", "target_changed_or_expired"));
    }
    if !wait_modifiers_released(Duration::from_millis(1200)) {
        return Some(("blocked", "modifier_still_held"));
    }
    if !target_matches(target) || now_secs() >= deadline {
        return Some(("blocked", "target_changed_after_modifier_wait"));
    }
    let wide: Vec<u16> = text.encode_utf16().chain(std::iter::once(0)).collect();
    let mut result = 0usize;
    let ok = unsafe {
        SendMessageTimeoutW(
            child,
            EM_REPLACESEL,
            WPARAM(1),
            LPARAM(wide.as_ptr() as isize),
            SMTO_ABORTIFHUNG,
            500,
            Some(&mut result),
        )
    };
    if ok.0 == 0 {
        Some(("uncertain", "em_replacesel_timeout"))
    } else {
        Some(("delivered", "ok_em_replacesel"))
    }
}

fn send_unicode_chunked(
    target: &UniversalTarget,
    text: &str,
    deadline: f64,
    chunk_units: usize,
    inter_chunk_delay: Duration,
    mut send_fn: impl FnMut(&[u16]) -> u32,
    mut match_fn: impl FnMut(&UniversalTarget) -> bool,
    mut wait_mods_fn: impl FnMut() -> bool,
    mut mods_pressed_fn: impl FnMut() -> bool,
) -> (&'static str, &'static str) {
    let Some(clean) = sanitize_no_enter(text) else {
        return ("blocked", "empty_or_invalid_text");
    };
    if !match_fn(target) || now_secs() >= deadline {
        return ("blocked", "target_changed_or_expired");
    }
    if !wait_mods_fn() {
        return ("blocked", "modifier_still_held");
    }
    if !match_fn(target) || now_secs() >= deadline {
        return ("blocked", "target_changed_after_modifier_wait");
    }

    let units: Vec<u16> = clean.encode_utf16().collect();
    let mut sent_any = false;
    let mut pos = 0usize;
    while pos < units.len() {
        if !match_fn(target) {
            return if sent_any {
                ("uncertain", "focus_changed_mid_write")
            } else {
                ("blocked", "focus_changed_before_write")
            };
        }
        if now_secs() >= deadline {
            return if sent_any {
                ("uncertain", "deadline_mid_write")
            } else {
                ("blocked", "deadline_before_write")
            };
        }
        if mods_pressed_fn() {
            return if sent_any {
                ("uncertain", "modifier_pressed_mid_write")
            } else {
                ("blocked", "modifier_pressed_before_write")
            };
        }
        let mut end = (pos + chunk_units).min(units.len());
        // Never split a UTF-16 surrogate pair across chunks.
        if end < units.len() && (0xD800..=0xDBFF).contains(&units[end - 1]) {
            if end - pos == 1 {
                end += 1;
            } else {
                end -= 1;
            }
        }
        let batch = &units[pos..end];
        let sent = send_fn(batch);
        if sent as usize != batch.len() * 2 {
            return if sent_any || sent > 0 {
                ("uncertain", "partial_sendinput")
            } else {
                ("blocked", "sendinput_zero")
            };
        }
        sent_any = true;
        pos = end;
        if pos < units.len() && !inter_chunk_delay.is_zero() {
            thread::sleep(inter_chunk_delay);
        }
    }
    if !match_fn(target) {
        return ("uncertain", "focus_changed_after_write");
    }
    ("delivered", "ok")
}

pub fn deliver_universal(
    store: &mut Store,
    target: &UniversalTarget,
    record_id: &str,
    text: &str,
) -> (String, String) {
    let t0 = Instant::now();
    let (state, reason) = deliver_universal_inner(store, target, record_id, text);
    let log_line = json!({
        "ts": now_secs(),
        "exe": target.exe_name,
        "cls": target.class_name,
        "chars": text.chars().count(),
        "state": state,
        "reason": reason,
        "ms": t0.elapsed().as_millis() as u64,
    });
    let dbg_path = store.root.join("delivery-debug.jsonl");
    if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(dbg_path) {
        let _ = writeln!(f, "{log_line}");
    }
    (state.to_string(), reason.to_string())
}

fn deliver_universal_inner(
    store: &mut Store,
    target: &UniversalTarget,
    record_id: &str,
    text: &str,
) -> (&'static str, String) {
    let Some(clean) = sanitize_no_enter(text) else {
        return ("blocked", "invalid_target_or_text".into());
    };
    if !is_elevation_allowed(target.pid) {
        return ("blocked", "elevation_blocked".into());
    }
    let (safe, guard_reason) = check_focus_safe();
    if !safe {
        return ("blocked", guard_reason);
    }
    let Some(revision) = store.current_revision(record_id) else {
        return ("blocked", "missing_record".into());
    };
    let request_id = Uuid::new_v4().simple().to_string();
    let ticket = Uuid::new_v4().simple().to_string();
    let ttl = ((clean.chars().count() as f64) * 0.02 + 10.0).clamp(10.0, 290.0);
    let deadline = now_secs() + ttl;
    if !ledger::claim(&store.db, &mut store.fence, &request_id, &ticket, record_id, revision, deadline)
        .unwrap_or(false)
    {
        return ("blocked", "ledger_claim_rejected".into());
    }
    let payload = match ledger::begin(&store.db, &mut store.fence, &request_id) {
        Ok(Some(p)) => p,
        _ => {
            let _ = ledger::cancel_reserved(&store.db, &mut store.fence, &request_id);
            return ("blocked", "ledger_begin_rejected".into());
        }
    };
    let Some(clean_payload) = sanitize_no_enter(&payload) else {
        let ok = ledger::cancel_before_dispatch(&store.db, &mut store.fence, &request_id).unwrap_or(false);
        return (if ok { "blocked" } else { "uncertain" }, "invalid_payload".into());
    };

    let (state, reason) = if let Some(res) = try_send_em_replacesel(target, &clean_payload, deadline) {
        res
    } else {
        send_unicode_chunked(
            target,
            &clean_payload,
            deadline,
            1,
            Duration::from_millis(5),
            send_utf16_units,
            target_matches,
            || wait_modifiers_released(Duration::from_millis(1200)),
            modifiers_pressed,
        )
    };

    if state == "blocked" {
        let ok = ledger::cancel_before_dispatch(&store.db, &mut store.fence, &request_id).unwrap_or(false);
        return (if ok { "blocked" } else { "uncertain" }, reason.into());
    }
    if state == "uncertain" {
        let _ = ledger::finish_uncertain(&store.db, &mut store.fence, &request_id);
        return ("uncertain", reason.into());
    }
    let _ = ledger::finish_uncertain(&store.db, &mut store.fence, &request_id);
    if ledger::resolve_uncertain_delivered(&store.db, &mut store.fence, &request_id, revision)
        .unwrap_or(false)
        && ledger::ack_confirmed(&store.db, &mut store.fence, &request_id, revision).unwrap_or(false)
    {
        return ("delivered", reason.into());
    }
    ("uncertain", "ack_failed".into())
}

#[allow(dead_code)]
pub fn unused_pcwstr_check(_: PCWSTR) {}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sanitize_strips_enter_and_controls_keeps_unicode() {
        assert_eq!(
            sanitize_no_enter("hello\r\nworld\u{0007} café 🚀").as_deref(),
            Some("hello world café 🚀")
        );
        assert!(sanitize_no_enter("hi\0bye").is_none());
        assert!(sanitize_no_enter("   \n\r  ").is_none());
    }

    #[test]
    fn chunked_send_keeps_surrogate_pairs_and_guards_focus() {
        let target = UniversalTarget {
            hwnd: 1,
            pid: 2,
            exe_name: "test.exe".into(),
            class_name: "Edit".into(),
            title: "t".into(),
            focus_hwnd: 3,
        };
        let mut batches = Vec::new();
        let (state, reason) = send_unicode_chunked(
            &target,
            "a🚀b",
            now_secs() + 10.0,
            1,
            Duration::ZERO,
            |u| {
                batches.push(u.to_vec());
                (u.len() * 2) as u32
            },
            |_| true,
            || true,
            || false,
        );
        assert_eq!((state, reason), ("delivered", "ok"));
        assert_eq!(batches.len(), 3);
        assert_eq!(batches[1].len(), 2); // surrogate pair stayed together

        // Focus loss mid-write -> uncertain
        let count = std::cell::Cell::new(0usize);
        let (st2, r2) = send_unicode_chunked(
            &target,
            "abcd",
            now_secs() + 10.0,
            1,
            Duration::ZERO,
            |u| {
                count.set(count.get() + 1);
                (u.len() * 2) as u32
            },
            |_| count.get() < 1,
            || true,
            || false,
        );
        assert_eq!((st2, r2), ("uncertain", "focus_changed_mid_write"));
    }

    #[test]
    fn focus_guard_smoke_runs_without_deadlock() {
        let (safe, reason) = check_focus_safe();
        let hwnd = unsafe { GetForegroundWindow() };
        let raw_info = window_info(hwnd);
        let captured = capture_target(true);
        println!("UIA focus guard smoke: safe={safe} reason={reason} fg={raw_info:?} captured={captured:?}");
        assert!(!reason.is_empty());
    }
}
