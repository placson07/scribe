use crate::paths::{atomic_write_bytes, debug_log};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::VecDeque;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicIsize, AtomicU32, Ordering};
use std::sync::{mpsc, Arc, Mutex, OnceLock};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};
use windows::Win32::Foundation::{HANDLE, LPARAM, LRESULT, WPARAM};
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::System::SystemInformation::GetTickCount;
use windows::Win32::System::Threading::{CreateEventW, GetCurrentThreadId, SetEvent};
use windows::Win32::UI::Input::KeyboardAndMouse::{
    GetAsyncKeyState, RegisterHotKey, UnregisterHotKey, HOT_KEY_MODIFIERS, MOD_NOREPEAT,
};
use windows::Win32::UI::WindowsAndMessaging::{
    CallNextHookEx, DispatchMessageW, GetMessageW, PostThreadMessageW, SetWindowsHookExW,
    TranslateMessage, UnhookWindowsHookEx, HHOOK, KBDLLHOOKSTRUCT, MSG, WH_KEYBOARD_LL, WM_APP,
    WM_HOTKEY, WM_KEYDOWN, WM_KEYUP, WM_QUIT, WM_SYSKEYDOWN, WM_SYSKEYUP,
};

const WM_CONTROL: u32 = WM_APP + 1;
const LLKHF_INJECTED: u32 = 0x10;
const HOTKEY_ID_BASE: i32 = 612;

fn mod_bit(vk: u32) -> u32 {
    match vk {
        16 | 160 | 161 => 4,
        17 | 162 | 163 => 2,
        18 | 164 | 165 => 1,
        91 | 92 => 8,
        _ => 0,
    }
}

fn is_special(mods: u32, key: u32) -> bool {
    mods == 4 && key == 90
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Binding {
    pub mods: u32,
    pub key: u32,
    #[serde(default)]
    pub phrase: String,
    #[serde(default = "default_double")]
    pub double: u32,
}

fn default_double() -> u32 {
    17
}

impl Default for Binding {
    fn default() -> Self {
        Self {
            mods: 4,
            key: 90,
            phrase: String::new(),
            double: 17,
        }
    }
}

impl Binding {
    fn validate(&self) -> Result<Self, String> {
        let phrase = self.phrase.trim().to_string();
        let valid_key = self.key == 32
            || (48..=57).contains(&self.key)
            || (65..=90).contains(&self.key)
            || (112..=122).contains(&self.key);
        if !matches!(self.mods, 0 | 1 | 2 | 4)
            || (self.mods == 0 && !(112..=122).contains(&self.key))
            || (self.mods == 4 && self.key != 90 && !(112..=122).contains(&self.key))
            || !valid_key
            || phrase.chars().count() > 60
            || (!phrase.is_empty() && phrase.chars().any(char::is_control))
        {
            return Err("invalid shortcut".into());
        }
        Ok(Self {
            mods: self.mods,
            key: self.key,
            phrase,
            double: 17,
        })
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum EdgeKind {
    Press,
    Release,
    Cancel,
}

/// Bounded, synchronized physical shortcut edge state (ported from hotkey_state21.py).
#[derive(Debug)]
pub struct ShortcutState {
    capacity: usize,
    events: VecDeque<(EdgeKind, u64, Instant)>,
    pub binding: Option<(u32, u32)>,
    pub enabled: bool,
    pub accept: bool,
    pub key_down: bool,
    pub suppress: bool,
    live: Option<u64>,
    active: Option<u64>,
    cancel_serial: Option<u64>,
    serial: u64,
    overflow: bool,
}

impl ShortcutState {
    pub fn new(capacity: usize) -> Self {
        Self {
            capacity,
            events: VecDeque::new(),
            binding: None,
            enabled: false,
            accept: true,
            key_down: false,
            suppress: false,
            live: None,
            active: None,
            cancel_serial: None,
            serial: 0,
            overflow: false,
        }
    }

    pub fn configure(&mut self, mods: u32, key: u32, key_down: bool) -> Result<(), String> {
        if self.suppress {
            return Err("Release shortcut before changing it".into());
        }
        self.binding = Some((mods, key));
        self.enabled = true;
        self.accept = true;
        self.key_down = key_down;
        self.live = None;
        self.active = None;
        self.cancel_serial = None;
        self.events.clear();
        self.overflow = false;
        Ok(())
    }

    pub fn disable(&mut self) {
        self.enabled = false;
        self.live = None;
        self.active = None;
        self.cancel_serial = None;
        self.events.clear();
        self.overflow = false;
    }

    pub fn finish(&mut self) {
        self.active = None;
        self.cancel_serial = None;
        self.events.clear();
        self.overflow = false;
        self.accept = false;
    }

    pub fn ready(&mut self) {
        self.accept = true;
    }

    pub fn manual_start(&mut self) {
        self.events.clear();
        self.overflow = false;
        self.cancel_serial = None;
        self.accept = true;
        self.active = Some(0);
    }

    fn push(&mut self, kind: EdgeKind, serial: u64, now: Instant) {
        if self.events.len() >= self.capacity {
            self.events.clear();
            self.overflow = true;
        } else {
            self.events.push_back((kind, serial, now));
        }
    }

    pub fn event(&mut self, vk: u32, is_down: bool, mods: u32, injected: bool, now: Instant) -> bool {
        let Some((b_mods, b_key)) = self.binding else {
            return false;
        };
        if injected {
            return false;
        }
        if vk == 27 && is_down {
            if self.active.is_some() {
                self.cancel_serial = self.active;
            } else {
                self.events.clear();
                self.live = None;
                self.overflow = false;
            }
            return false;
        }
        if vk != b_key {
            let bit = mod_bit(vk);
            if let Some(live) = self.live {
                if bit != 0 && mods != b_mods {
                    self.push(EdgeKind::Release, live, now);
                    self.live = None;
                }
            }
            return false;
        }
        if !is_down {
            self.key_down = false;
            if let Some(live) = self.live.take() {
                self.push(EdgeKind::Release, live, now);
            }
            self.suppress = false;
            return false;
        }
        let was_down = self.key_down;
        self.key_down = true;
        if !was_down && self.enabled && mods == b_mods {
            self.suppress = true;
            if self.accept {
                self.serial += 1;
                let s = self.serial;
                self.live = Some(s);
                self.push(EdgeKind::Press, s, now);
            }
            return false;
        }
        was_down && self.suppress
    }

    pub fn poll(&mut self, recording: bool, toggle: bool, now: Instant) -> &'static str {
        if recording && self.cancel_serial.is_some() && self.cancel_serial == self.active {
            self.events.clear();
            self.overflow = false;
            self.cancel_serial = None;
            return "cancel";
        }
        if self.overflow {
            self.overflow = false;
            self.events.clear();
            return "lost";
        }
        let fresh = Duration::from_millis(250);
        if !recording && toggle {
            let presses: Vec<(u64, Instant)> = self
                .events
                .iter()
                .filter(|(k, _, ts)| *k == EdgeKind::Press && now.saturating_duration_since(*ts) < fresh)
                .map(|(_, s, ts)| (*s, *ts))
                .collect();
            if presses.len() >= 2 {
                self.events.clear();
                if presses.len() % 2 == 0 {
                    return "";
                }
                let (serial, stamp) = *presses.last().unwrap();
                if now.saturating_duration_since(stamp) < fresh {
                    self.active = Some(serial);
                    return "press";
                }
                return "";
            }
        }
        while let Some((kind, serial, stamp)) = self.events.pop_front() {
            match kind {
                EdgeKind::Cancel => {
                    if recording && self.active == Some(serial) {
                        return "cancel";
                    }
                }
                EdgeKind::Release => {
                    if recording && !toggle && self.active == Some(serial) {
                        return "release";
                    }
                }
                EdgeKind::Press => {
                    if recording {
                        if toggle && self.active != Some(serial) {
                            return "press";
                        }
                    } else if now.saturating_duration_since(stamp) < fresh
                        && (toggle || self.live == Some(serial))
                    {
                        self.active = Some(serial);
                        return "press";
                    }
                }
            }
        }
        ""
    }
}

#[derive(Debug, Default)]
struct DoubleState {
    ctrl_down: bool,
    dirty: bool,
    last_up: Option<Instant>,
    fire: bool,
    stop: bool,
    last_diag: Option<String>,
}

impl DoubleState {
    fn clear(&mut self) {
        self.ctrl_down = false;
        self.dirty = false;
        self.last_up = None;
        self.fire = false;
        self.stop = false;
        self.last_diag = None;
    }

    fn note(&mut self, vk: u32, is_down: bool, mods: u32, injected: bool, tracking: bool, now: Instant) {
        if injected {
            return;
        }
        let is_ctrl = matches!(vk, 17 | 162 | 163);
        if is_ctrl {
            if is_down {
                if !self.ctrl_down {
                    self.ctrl_down = true;
                    self.dirty = (mods & !2) != 0;
                }
            } else if self.ctrl_down {
                let clean = !self.dirty;
                self.ctrl_down = false;
                let dt_ms = self
                    .last_up
                    .map(|prev| now.saturating_duration_since(prev).as_millis() as i64)
                    .unwrap_or(-1);
                if clean {
                    if tracking {
                        self.stop = true;
                        self.last_up = None;
                    } else if self
                        .last_up
                        .is_some_and(|prev| now.saturating_duration_since(prev) <= Duration::from_millis(500))
                    {
                        self.fire = true;
                        self.last_up = None;
                    } else {
                        self.last_up = Some(now);
                    }
                }
                self.last_diag = Some(format!(
                    "vk={vk} clean={clean} mods={mods} dt_ms={dt_ms} tracking={tracking} fire={} stop={}",
                    self.fire, self.stop
                ));
            }
        } else if is_down
            && !matches!(vk, 16 | 160 | 161 | 17 | 162 | 163 | 18 | 164 | 165 | 91 | 92)
        {
            self.dirty = true;
        }
    }

    fn consume(&mut self) -> (bool, bool) {
        let out = (self.fire, self.stop);
        self.fire = false;
        self.stop = false;
        out
    }

    fn take_diag(&mut self) -> Option<String> {
        self.last_diag.take()
    }
}

struct SharedHook {
    special: Mutex<ShortcutState>,
    dbl: Mutex<DoubleState>,
    binding: Mutex<Option<Binding>>,
    has_binding: AtomicBool,
    binding_mods: AtomicU32,
    binding_key: AtomicU32,
    talk_mode_double: AtomicBool,
    tracking: AtomicBool,
    hook_enabled: AtomicBool,
    hook_armed: AtomicBool,
    hook_down: AtomicBool,
    hook_handle: AtomicIsize,
    allow_injected_test: AtomicBool,
    wake_event: usize,
    hotkey_events: Mutex<VecDeque<u32>>,
    hotkey_id: Mutex<i32>,
}

fn signal_wake(ev: usize) {
    if ev != 0 {
        unsafe {
            let _ = SetEvent(HANDLE(ev as *mut _));
        }
    }
}

static GLOBAL_HOOK: OnceLock<Arc<SharedHook>> = OnceLock::new();
#[cfg(test)]
static TEST_ALLOW_INJECTED: std::sync::atomic::AtomicBool =
    std::sync::atomic::AtomicBool::new(false);
#[cfg(test)]
static TEST_HOOK_CALLS: std::sync::atomic::AtomicUsize =
    std::sync::atomic::AtomicUsize::new(0);
#[cfg(test)]
static TEST_CTRL_EVENTS: std::sync::atomic::AtomicUsize =
    std::sync::atomic::AtomicUsize::new(0);

fn key_down_async(vk: u32) -> bool {
    unsafe { (GetAsyncKeyState(vk as i32) as u16 & 0x8000) != 0 }
}

fn current_mods() -> u32 {
    let mut mods = 0u32;
    if key_down_async(18) {
        mods |= 1;
    }
    if key_down_async(17) {
        mods |= 2;
    }
    if key_down_async(16) {
        mods |= 4;
    }
    if key_down_async(91) || key_down_async(92) {
        mods |= 8;
    }
    mods
}

fn chord_held(b: &Binding) -> bool {
    key_down_async(b.key) && current_mods() == b.mods
}

unsafe extern "system" fn ll_keyboard_proc(code: i32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    let hhook = GLOBAL_HOOK
        .get()
        .map(|s| HHOOK(s.hook_handle.load(Ordering::Relaxed) as *mut _))
        .unwrap_or_default();
    if code >= 0 {
        let msg = wparam.0 as u32;
        if matches!(msg, WM_KEYDOWN | WM_KEYUP | WM_SYSKEYDOWN | WM_SYSKEYUP) {
            if let Some(shared) = GLOBAL_HOOK.get() {
                let kb = &*(lparam.0 as *const KBDLLHOOKSTRUCT);
                let vk = kb.vkCode;
                let is_down = matches!(msg, WM_KEYDOWN | WM_SYSKEYDOWN);
                let mut mods = current_mods();
                if matches!(vk, 160 | 161) {
                    let other = if vk == 160 { 161 } else { 160 };
                    if is_down || key_down_async(other) {
                        mods |= 4;
                    } else {
                        mods &= !4;
                    }
                } else if vk == 16 {
                    if is_down {
                        mods |= 4;
                    } else {
                        mods &= !4;
                    }
                }

                let has_binding = shared.has_binding.load(Ordering::Relaxed);
                let b_mods = shared.binding_mods.load(Ordering::Relaxed);
                let b_key = shared.binding_key.load(Ordering::Relaxed);
                let special_mode = has_binding && is_special(b_mods, b_key);
                if special_mode {
                    let bit = mod_bit(vk);
                    if bit != 0 && bit != 4 {
                        if is_down {
                            mods |= bit;
                        } else {
                            mods &= !bit;
                        }
                    }
                }

                let mut injected = (kb.flags.0 & LLKHF_INJECTED) != 0;
                if injected && shared.allow_injected_test.load(Ordering::Relaxed) {
                    injected = false;
                }
                #[cfg(test)]
                {
                    TEST_HOOK_CALLS.fetch_add(1, Ordering::Relaxed);
                    if matches!(vk, 17 | 162 | 163) {
                        TEST_CTRL_EVENTS.fetch_add(1, Ordering::Relaxed);
                    }
                    if TEST_ALLOW_INJECTED.load(Ordering::Relaxed) {
                        injected = false;
                    }
                }
                let is_double = shared.talk_mode_double.load(Ordering::Acquire);
                let tracking = shared.tracking.load(Ordering::Acquire);
                let now = Instant::now();

                if is_double {
                    let mut woke = false;
                    if let Ok(mut d) = shared.dbl.lock() {
                        d.note(vk, is_down, mods, injected, tracking, now);
                        woke = d.fire || d.stop;
                    }
                    if woke {
                        signal_wake(shared.wake_event);
                    }
                }

                let suppress = if !is_double {
                    if special_mode {
                        let (sup, woke) = shared
                            .special
                            .lock()
                            .map(|mut s| {
                                let before = s.events.len();
                                let cancel_before = s.cancel_serial;
                                let sup = s.event(vk, is_down, mods, injected, now);
                                (sup, s.events.len() != before || s.cancel_serial != cancel_before)
                            })
                            .unwrap_or((false, false));
                        if woke {
                            signal_wake(shared.wake_event);
                        }
                        sup
                    } else if !injected && has_binding && vk == b_key {
                        let enabled = shared.hook_enabled.load(Ordering::Acquire);
                        if !is_down {
                            shared.hook_armed.store(false, Ordering::Release);
                            shared.hook_down.store(false, Ordering::Release);
                            false
                        } else {
                            let was_down = shared.hook_down.swap(true, Ordering::AcqRel);
                            if !was_down && enabled && mods == b_mods {
                                shared.hook_armed.store(true, Ordering::Release);
                                false
                            } else {
                                let armed = shared.hook_armed.load(Ordering::Acquire);
                                was_down && armed
                            }
                        }
                    } else {
                        false
                    }
                } else {
                    false
                };

                if suppress {
                    return LRESULT(1);
                }
            }
        }
    }
    CallNextHookEx(hhook, code, wparam, lparam)
}

enum ThreadCmd {
    Register {
        id: i32,
        mods: u32,
        key: u32,
        reply: mpsc::Sender<bool>,
    },
    Unregister {
        id: i32,
        reply: mpsc::Sender<bool>,
    },
    Shutdown,
}

pub struct HotkeyController {
    config_path: PathBuf,
    shared: Arc<SharedHook>,
    cmd_tx: Option<mpsc::Sender<ThreadCmd>>,
    thread_id: u32,
    join: Option<JoinHandle<()>>,
    hook_error: Option<String>,
    registered: bool,
    ident: i32,
    pub paused: bool,
    pub down: bool,
    previous_chord: bool,
    pub talk_mode: String,
    pub external: bool,
}

impl HotkeyController {
    pub fn new(profile_dir: &Path, double_mode: bool) -> Self {
        let allow_inj = std::env::var_os("NOVA_TEST").is_some_and(|v| !v.is_empty())
            && std::env::var_os("NOVA_HOOK_TEST").is_some_and(|v| !v.is_empty());
        let shared = GLOBAL_HOOK
            .get_or_init(|| {
                let ev = unsafe { CreateEventW(None, false, false, None) }
                    .map(|h| h.0 as usize)
                    .unwrap_or(0);
                Arc::new(SharedHook {
                    special: Mutex::new(ShortcutState::new(64)),
                    dbl: Mutex::new(DoubleState::default()),
                    binding: Mutex::new(None),
                    has_binding: AtomicBool::new(false),
                    binding_mods: AtomicU32::new(0),
                    binding_key: AtomicU32::new(0),
                    talk_mode_double: AtomicBool::new(double_mode),
                    tracking: AtomicBool::new(false),
                    hook_enabled: AtomicBool::new(false),
                    hook_armed: AtomicBool::new(false),
                    hook_down: AtomicBool::new(false),
                    hook_handle: AtomicIsize::new(0),
                    allow_injected_test: AtomicBool::new(allow_inj),
                    wake_event: ev,
                    hotkey_events: Mutex::new(VecDeque::new()),
                    hotkey_id: Mutex::new(HOTKEY_ID_BASE),
                })
            })
            .clone();
        shared.allow_injected_test.store(allow_inj, Ordering::Release);
        shared.talk_mode_double.store(double_mode, Ordering::Release);

        let (cmd_tx, cmd_rx) = mpsc::channel::<ThreadCmd>();
        let (ready_tx, ready_rx) = mpsc::channel::<Result<u32, String>>();
        let shared_thread = shared.clone();

        let join = thread::spawn(move || unsafe {
            let tid = GetCurrentThreadId();
            let hmod = GetModuleHandleW(None).unwrap_or_default();
            let hook = SetWindowsHookExW(WH_KEYBOARD_LL, Some(ll_keyboard_proc), hmod, 0);
            let Ok(hook) = hook else {
                let _ = ready_tx.send(Err("Keyboard shortcut protection unavailable".into()));
                return;
            };
            shared_thread
                .hook_handle
                .store(hook.0 as isize, Ordering::Release);
            let _ = ready_tx.send(Ok(tid));

            let mut msg = MSG::default();
            loop {
                let r = GetMessageW(&mut msg, None, 0, 0);
                if r.0 <= 0 {
                    break;
                }
                if msg.message == WM_HOTKEY {
                    let wanted_id = *shared_thread.hotkey_id.lock().unwrap();
                    if msg.wParam.0 as i32 == wanted_id {
                        if let Ok(mut q) = shared_thread.hotkey_events.lock() {
                            q.push_back(msg.time);
                        }
                        signal_wake(shared_thread.wake_event);
                    }
                    continue;
                }
                if msg.message == WM_CONTROL {
                    let mut quit = false;
                    while let Ok(cmd) = cmd_rx.try_recv() {
                        match cmd {
                            ThreadCmd::Register { id, mods, key, reply } => {
                                let ok = RegisterHotKey(
                                    None,
                                    id,
                                    HOT_KEY_MODIFIERS(mods) | MOD_NOREPEAT,
                                    key,
                                )
                                .is_ok();
                                let _ = reply.send(ok);
                            }
                            ThreadCmd::Unregister { id, reply } => {
                                let ok = UnregisterHotKey(None, id).is_ok();
                                let _ = reply.send(ok);
                            }
                            ThreadCmd::Shutdown => {
                                quit = true;
                            }
                        }
                    }
                    if quit {
                        break;
                    }
                    continue;
                }
                let _ = TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
            let _ = UnhookWindowsHookEx(hook);
            shared_thread.hook_handle.store(0, Ordering::Release);
        });

        let (thread_id, hook_error, tx_opt) = match ready_rx.recv_timeout(Duration::from_secs(3)) {
            Ok(Ok(tid)) => (tid, None, Some(cmd_tx)),
            Ok(Err(err)) => (0, Some(err), None),
            Err(_) => (0, Some("Keyboard hook timeout".into()), None),
        };
        debug_log(
            profile_dir,
            &format!(
                "hotkey init: thread_id={thread_id} double_mode={double_mode} hook_error={hook_error:?}"
            ),
        );

        Self {
            config_path: profile_dir.join("preferences.json"),
            shared,
            cmd_tx: tx_opt,
            thread_id,
            join: Some(join),
            hook_error,
            registered: false,
            ident: HOTKEY_ID_BASE,
            paused: false,
            down: false,
            previous_chord: false,
            talk_mode: if double_mode {
                "double".to_string()
            } else {
                "hold".to_string()
            },
            external: false,
        }
    }

    fn send_register(&self, id: i32, mods: u32, key: u32) -> bool {
        let Some(ref tx) = self.cmd_tx else {
            return false;
        };
        let (rtx, rrx) = mpsc::channel();
        if tx
            .send(ThreadCmd::Register {
                id,
                mods,
                key,
                reply: rtx,
            })
            .is_err()
        {
            return false;
        }
        unsafe {
            let _ = PostThreadMessageW(self.thread_id, WM_CONTROL, WPARAM(0), LPARAM(0));
        }
        rrx.recv_timeout(Duration::from_secs(2)).unwrap_or(false)
    }

    fn send_unregister(&self, id: i32) -> bool {
        let Some(ref tx) = self.cmd_tx else {
            return false;
        };
        let (rtx, rrx) = mpsc::channel();
        if tx.send(ThreadCmd::Unregister { id, reply: rtx }).is_err() {
            return false;
        }
        unsafe {
            let _ = PostThreadMessageW(self.thread_id, WM_CONTROL, WPARAM(0), LPARAM(0));
        }
        rrx.recv_timeout(Duration::from_secs(2)).unwrap_or(false)
    }

    pub fn set_talk_mode(&mut self, double: bool) {
        let want = if double { "double" } else { "hold" };
        if self.talk_mode == want && self.shared.talk_mode_double.load(Ordering::Acquire) == double {
            return;
        }
        self.talk_mode = want.to_string();
        self.shared.talk_mode_double.store(double, Ordering::Release);
        self.sync_mode();
    }

    pub fn set_tracking(&self, on: bool) {
        self.shared.tracking.store(on, Ordering::Release);
    }

    pub fn is_tracking(&self) -> bool {
        self.shared.tracking.load(Ordering::Acquire)
    }

    pub fn wake_event(&self) -> usize {
        self.shared.wake_event
    }

    pub fn signal_wake(&self) {
        signal_wake(self.shared.wake_event);
    }

    pub fn take_double_diag(&self) -> Option<String> {
        self.shared.dbl.lock().ok().and_then(|mut d| d.take_diag())
    }

    pub fn configure(&mut self, raw: Option<&Value>) -> Result<Value, String> {
        let first = raw.is_none();
        let mut binding = if let Some(v) = raw {
            serde_json::from_value::<Binding>(v.clone()).map_err(|e| e.to_string())?
        } else if self.config_path.exists() {
            let text = fs::read_to_string(&self.config_path).map_err(|e| e.to_string())?;
            serde_json::from_str::<Binding>(&text).unwrap_or_default()
        } else {
            Binding::default()
        };

        let migrate = first && matches!(binding.mods, 3 | 5 | 6 | 7);
        if migrate {
            binding.mods = 4;
            binding.key = 90;
        }
        let validated = binding.validate()?;

        let prev = self.shared.binding.lock().unwrap().clone();
        let change = prev
            .as_ref()
            .is_none_or(|p| (p.mods, p.key) != (validated.mods, validated.key));

        let armed = self.shared.hook_armed.load(Ordering::Acquire);
        let special_held = self.shared.special.lock().unwrap().suppress;
        if armed || special_held {
            return Err("Release shortcut before changing it".into());
        }

        let is_double = self.talk_mode == "double";
        let use_special = is_special(validated.mods, validated.key);
        let new_id = 1225 - self.ident;
        let mut registered_now = false;

        if change && !is_double {
            if !self.send_register(new_id, validated.mods, validated.key) {
                return Ok(json!({
                    "conflict": true,
                    "settings": prev.unwrap_or(validated),
                }));
            }
            registered_now = true;
        }

        if !first || migrate {
            let bytes = serde_json::to_vec(&validated).map_err(|e| e.to_string())?;
            if let Err(e) = atomic_write_bytes(&self.config_path, &bytes) {
                if registered_now {
                    let _ = self.send_unregister(new_id);
                }
                return Err(e);
            }
        }

        if change && self.registered {
            let _ = self.send_unregister(self.ident);
            self.registered = false;
        }
        if registered_now {
            self.ident = new_id;
            *self.shared.hotkey_id.lock().unwrap() = new_id;
            self.registered = true;
        }

        self.shared.binding_mods.store(validated.mods, Ordering::Relaxed);
        self.shared.binding_key.store(validated.key, Ordering::Relaxed);
        self.shared.has_binding.store(true, Ordering::Release);
        *self.shared.binding.lock().unwrap() = Some(validated.clone());
        let hold_on = !is_double;
        self.shared.hook_enabled.store(hold_on && !use_special, Ordering::Release);
        self.shared.hook_armed.store(false, Ordering::Release);
        self.shared.hook_down.store(key_down_async(validated.key), Ordering::Release);

        if use_special && hold_on {
            let _ = self
                .shared
                .special
                .lock()
                .unwrap()
                .configure(validated.mods, validated.key, key_down_async(validated.key));
        } else {
            self.shared.special.lock().unwrap().disable();
        }

        if let Some(ref err) = self.hook_error {
            if self.registered {
                let _ = self.send_unregister(self.ident);
                self.registered = false;
            }
            self.shared.has_binding.store(false, Ordering::Release);
            *self.shared.binding.lock().unwrap() = None;
            self.shared.hook_enabled.store(false, Ordering::Release);
            return Ok(json!({
                "conflict": true,
                "settings": validated,
                "hook_error": true,
                "reason": err,
            }));
        }

        Ok(json!({ "settings": validated }))
    }

    pub fn has_binding(&self) -> bool {
        self.shared.binding.lock().unwrap().is_some()
    }

    pub fn pause(&mut self, on: bool) -> Result<Value, String> {
        if self.paused == on {
            return Ok(json!({ "paused": self.paused }));
        }
        if on {
            if self.registered {
                let _ = self.send_unregister(self.ident);
                self.registered = false;
            }
            self.shared.has_binding.store(false, Ordering::Release);
            *self.shared.binding.lock().unwrap() = None;
            self.shared.hook_enabled.store(false, Ordering::Release);
            self.shared.special.lock().unwrap().disable();
            self.paused = true;
            self.down = false;
        } else {
            let res = self.configure(None)?;
            if res.get("conflict").and_then(Value::as_bool) == Some(true) {
                return Ok(json!({ "conflict": true, "paused": true }));
            }
            self.paused = false;
        }
        Ok(json!({ "paused": self.paused }))
    }

    pub fn flush(&mut self) {
        self.down = false;
        if let Some(b) = self.shared.binding.lock().unwrap().as_ref() {
            if is_special(b.mods, b.key) {
                self.shared.special.lock().unwrap().finish();
            }
        }
    }

    pub fn manual_start(&self) {
        if self.down {
            return;
        }
        if let Some(b) = self.shared.binding.lock().unwrap().as_ref() {
            if is_special(b.mods, b.key) {
                self.shared.special.lock().unwrap().manual_start();
            }
        }
    }

    fn sync_mode(&mut self) {
        let Some(b) = self.shared.binding.lock().unwrap().clone() else {
            return;
        };
        if self.paused {
            return;
        }
        if self.talk_mode == "double" {
            if self.registered {
                let _ = self.send_unregister(self.ident);
                self.registered = false;
            }
            self.shared.special.lock().unwrap().disable();
            self.shared.hook_enabled.store(false, Ordering::Release);
            return;
        }
        self.shared.dbl.lock().unwrap().clear();
        if is_special(b.mods, b.key) {
            {
                let mut sp = self.shared.special.lock().unwrap();
                if !sp.enabled {
                    let _ = sp.configure(b.mods, b.key, key_down_async(b.key));
                }
            }
            self.shared.hook_enabled.store(false, Ordering::Release);
            if !self.registered && self.send_register(self.ident, b.mods, b.key) {
                self.registered = true;
            }
        } else {
            self.shared.hook_enabled.store(true, Ordering::Release);
            if !self.registered && self.send_register(self.ident, b.mods, b.key) {
                self.registered = true;
            }
        }
    }

    pub fn poll(&mut self, local: bool, toggle: bool) -> (&'static str, bool) {
        let tracking = self.is_tracking();
        if self.paused {
            let ev = if tracking && key_down_async(27) {
                "cancel"
            } else {
                ""
            };
            return (ev, false);
        }
        self.sync_mode();
        let Some(b) = self.shared.binding.lock().unwrap().clone() else {
            return ("unbound", false);
        };
        let use_double = self.talk_mode == "double";
        if !use_double {
            let _ = self.shared.dbl.lock().unwrap().consume();
        }
        let now = Instant::now();
        let trailing = key_down_async(b.key);

        if is_special(b.mods, b.key) {
            let mut sp = self.shared.special.lock().unwrap();
            if !tracking && !self.down && !use_double {
                sp.ready();
            }
            let mut event = if use_double {
                ""
            } else {
                sp.poll(tracking, toggle || (tracking && !self.down), now)
            };
            drop(sp);
            if event == "press" {
                self.down = true;
            } else if event == "release" {
                self.down = false;
            }
            // Fallback to WM_HOTKEY when Scribe itself is foreground and WH_KEYBOARD_LL is bypassed.
            let tick_now = unsafe { GetTickCount() };
            let pressed = chord_held(&b);
            let mut hk_events = self.shared.hotkey_events.lock().unwrap();
            while let Some(msg_time) = hk_events.pop_front() {
                if !use_double
                    && !self.down
                    && event.is_empty()
                    && (pressed || toggle)
                    && tick_now.wrapping_sub(msg_time) < 250
                {
                    self.down = true;
                    event = "press";
                }
            }
            drop(hk_events);
            if tracking && key_down_async(27) {
                event = "cancel";
                self.down = false;
            }
            if self.down && event.is_empty() && !pressed {
                event = "release";
                self.down = false;
            }
            if use_double && event.is_empty() {
                let (fired, stop) = self.shared.dbl.lock().unwrap().consume();
                if stop && tracking {
                    event = "stop";
                } else if fired && !tracking {
                    event = "double";
                }
            }
            return (event, trailing);
        }

        let mut event = "";
        if use_double {
            let (fired, stop) = self.shared.dbl.lock().unwrap().consume();
            if stop && tracking {
                event = "stop";
            } else if fired && !tracking {
                event = "double";
            }
        }
        let pressed = chord_held(&b);
        let fresh = pressed && !self.previous_chord;
        self.previous_chord = pressed;

        let tick_now = unsafe { GetTickCount() };
        let mut hk_events = self.shared.hotkey_events.lock().unwrap();
        while let Some(msg_time) = hk_events.pop_front() {
            if !use_double
                && !self.down
                && (pressed || toggle)
                && tick_now.wrapping_sub(msg_time) < 250
            {
                self.down = true;
                event = "press";
            }
        }
        drop(hk_events);

        if !use_double && local && fresh && !self.down && pressed {
            self.down = true;
            event = "press";
        }
        if tracking && key_down_async(27) {
            event = "cancel";
            self.down = false;
        }
        if self.down && event.is_empty() {
            if key_down_async(27) {
                event = "cancel";
                self.down = false;
            } else if !pressed {
                event = "release";
                self.down = false;
            }
        }
        (event, trailing)
    }
}

impl Drop for HotkeyController {
    fn drop(&mut self) {
        if self.registered {
            let _ = self.send_unregister(self.ident);
            self.registered = false;
        }
        if let Some(ref tx) = self.cmd_tx {
            let _ = tx.send(ThreadCmd::Shutdown);
        }
        if self.thread_id != 0 {
            unsafe {
                let _ = PostThreadMessageW(self.thread_id, WM_QUIT, WPARAM(0), LPARAM(0));
            }
        }
        if let Some(handle) = self.join.take() {
            let _ = handle.join();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shortcut_state_order_repeats_dual_shift_toggle_and_overflow() {
        let mut now = Instant::now();
        let mut s = ShortcutState::new(3);
        let reset = |st: &mut ShortcutState| st.configure(4, 90, false).unwrap();

        reset(&mut s);
        assert!(!s.event(90, true, 4, false, now));
        assert_eq!(s.poll(false, false, now), "press");
        assert!(s.event(90, true, 4, false, now));
        s.event(16, false, 0, false, now);
        assert_eq!(s.poll(true, false, now), "release");
        assert!(s.event(90, true, 0, false, now));
        assert!(!s.event(90, false, 0, false, now));
        assert!(!s.event(90, true, 0, false, now));
        s.event(90, false, 0, false, now);

        // Stale press ignored
        reset(&mut s);
        s.event(90, true, 4, false, now);
        now += Duration::from_millis(300);
        assert_eq!(s.poll(false, false, now), "");
        s.event(90, false, 4, false, now);

        // Injected ignored
        reset(&mut s);
        assert!(!s.event(90, true, 4, true, now));
        assert_eq!(s.poll(false, false, now), "");

        // Overflow -> lost
        reset(&mut s);
        s.event(90, true, 4, false, now);
        s.event(90, false, 4, false, now);
        s.event(90, true, 4, false, now);
        s.event(90, false, 4, false, now);
        assert_eq!(s.poll(false, true, now), "lost");

        // Dual Shift: releasing one Shift keeps hold until both released
        s.capacity = 64;
        reset(&mut s);
        s.event(90, true, 4, false, now);
        assert_eq!(s.poll(false, false, now), "press");
        s.event(160, false, 4, false, now);
        assert_eq!(s.poll(true, false, now), "");
        s.event(161, false, 0, false, now);
        assert_eq!(s.poll(true, false, now), "release");
        s.event(90, false, 0, false, now);

        // Esc cancels active take
        reset(&mut s);
        s.manual_start();
        s.event(27, true, 0, false, now);
        assert_eq!(s.poll(true, true, now), "cancel");
    }

    #[test]
    fn double_tap_ctrl_fires_rejects_dirty_and_stops() {
        let mut d = DoubleState::default();
        let mut t = Instant::now();
        // First tap
        d.note(162, true, 2, false, false, t);
        d.note(162, false, 0, false, false, t);
        assert_eq!(d.consume(), (false, false));
        // Second tap within 500ms -> fire
        t += Duration::from_millis(200);
        d.note(162, true, 2, false, false, t);
        d.note(162, false, 0, false, false, t);
        assert_eq!(d.consume(), (true, false));

        // Dirty chord (Ctrl+C) never fires
        d.clear();
        d.note(162, true, 2, false, false, t);
        d.note(67, true, 2, false, false, t);
        d.note(162, false, 0, false, false, t);
        t += Duration::from_millis(150);
        d.note(162, true, 2, false, false, t);
        d.note(162, false, 0, false, false, t);
        assert_eq!(d.consume(), (false, false));

        // Single tap while tracking -> stop
        d.note(163, true, 2, false, true, t);
        d.note(163, false, 0, false, true, t);
        assert_eq!(d.consume(), (false, true));
    }

    #[test]
    fn live_diag_hook_double_ctrl_sendinput() {
        use std::sync::atomic::Ordering;
        use windows::Win32::UI::Input::KeyboardAndMouse::{
            SendInput, INPUT, INPUT_0, INPUT_KEYBOARD, KEYBDINPUT, KEYBD_EVENT_FLAGS,
            KEYEVENTF_KEYUP, VIRTUAL_KEY, VK_LCONTROL,
        };

        let tmp = std::env::temp_dir().join(format!("scribe-hotkey-diag-{}", std::process::id()));
        let _ = fs::create_dir_all(&tmp);
        fs::write(
            tmp.join("preferences.json"),
            r#"{"mods": 4, "key": 90, "phrase": "Hey Nova", "double": 17}"#,
        )
        .unwrap();

        TEST_HOOK_CALLS.store(0, Ordering::Relaxed);
        TEST_CTRL_EVENTS.store(0, Ordering::Relaxed);
        TEST_ALLOW_INJECTED.store(true, Ordering::Relaxed);

        let mut keys = HotkeyController::new(&tmp, true);
        let cfg = keys.configure(None);
        println!(
            "HOTKEY init: thread_id={} hook_error={:?} cfg={cfg:?} has_binding={} talk_mode={}",
            keys.thread_id,
            keys.hook_error,
            keys.has_binding(),
            keys.talk_mode
        );

        let send_ctrl = |up: bool| {
            let inp = INPUT {
                r#type: INPUT_KEYBOARD,
                Anonymous: INPUT_0 {
                    ki: KEYBDINPUT {
                        wVk: VIRTUAL_KEY(VK_LCONTROL.0),
                        wScan: 0,
                        dwFlags: if up { KEYEVENTF_KEYUP } else { KEYBD_EVENT_FLAGS(0) },
                        time: 0,
                        dwExtraInfo: 0,
                    },
                },
            };
            unsafe { SendInput(&[inp], std::mem::size_of::<INPUT>() as i32) }
        };

        std::thread::sleep(Duration::from_millis(80));
        let mut events = Vec::new();
        for (i, up) in [(0, false), (1, true), (2, false), (3, true)] {
            let sent = send_ctrl(up);
            std::thread::sleep(Duration::from_millis(60));
            let (ev, tr) = keys.poll(false, true);
            println!("HOTKEY step {i} up={up} sent={sent} poll=({ev:?}, {tr}) hook_calls={} ctrl_events={}",
                TEST_HOOK_CALLS.load(Ordering::Relaxed),
                TEST_CTRL_EVENTS.load(Ordering::Relaxed),
            );
            if !ev.is_empty() {
                events.push(ev);
            }
        }
        TEST_ALLOW_INJECTED.store(false, Ordering::Relaxed);
        let _ = fs::remove_dir_all(&tmp);
        assert!(keys.hook_error.is_none(), "hook_error: {:?}", keys.hook_error);
        assert!(TEST_CTRL_EVENTS.load(Ordering::Relaxed) >= 4, "hook did not receive ctrl events");
        assert!(events.contains(&"double"), "expected double event, got {events:?}");
    }
}
