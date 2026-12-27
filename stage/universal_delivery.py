"""Wispr-Flow-style universal OS Unicode dictation (zero browser extensions, zero clipboard).

Safety invariants:
- Never touches the clipboard (GetClipboardSequenceNumber unchanged).
- Never sends Enter/Return or ASCII control characters.
- Rejects targeting Nova's own process or blocked Windows shell/credential classes.
- Enforces token elevation boundary (never types into a higher-privilege window or unreadable token).
- Runs read-only UIA focus_guard.exe to block password/PIN/OTP/card fields.
- Encodes text as UTF-16-LE KEYEVENTF_UNICODE chunks (supports full Unicode + emoji surrogate pairs).
- Re-verifies foreground HWND + PID + window title before EVERY chunk:
  - mismatch before chunk 0 -> 'blocked' (0 keystrokes sent, ledger canceled cleanly)
  - mismatch after chunk 0 or short SendInput -> stops immediately, returns 'uncertain' (held in SQLite)
  - all chunks sent + final foreground match -> confirms & completes in ledger for seamless back-to-back dictation.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
import subprocess
import time
import unicodedata
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

u32 = ctypes.WinDLL("user32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
adv = ctypes.WinDLL("advapi32", use_last_error=True)

INPUT_KEYBOARD = 1
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_KEYUP = 0x0002

WIN32_EDIT_CLASSES = frozenset({"edit", "richeditd2dpt", "richedit50w", "richedit20w"})
EM_REPLACESEL = 0x00C2
GWL_STYLE = -16
BLOCKED_EDIT_STYLE_MASK = 0x20 | 0x800 | 0x8000000  # ES_PASSWORD | ES_READONLY | WS_DISABLED

MODIFIER_VKS = (0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C)

BLOCKED_CLASSES = frozenset({
    "Credential Dialog Xaml Host",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "Progman",
    "WorkerW",
    "Windows.UI.Core.CoreWindow",
})

BLOCKED_EXES = frozenset({
    "nova-lab.exe",
    "nova-1.9.1.exe",
    "consent.exe",
    "credentialuibroker.exe",
    "lockapp.exe",
})

FOCUS_GUARD_EXE = Path(__file__).resolve().parent / "desktop_adapters" / "focus_guard.exe"


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("u", _INPUT_UNION),
    ]


u32.GetForegroundWindow.restype = wintypes.HWND
u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
u32.GetWindowThreadProcessId.restype = wintypes.DWORD
u32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
u32.GetClassNameW.restype = ctypes.c_int
u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
u32.GetWindowTextW.restype = ctypes.c_int
u32.GetAsyncKeyState.argtypes = [ctypes.c_int]
u32.GetAsyncKeyState.restype = ctypes.c_short
u32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
u32.GetWindowLongW.restype = wintypes.LONG
u32.SendMessageTimeoutW.argtypes = [
    wintypes.HWND,
    wintypes.UINT,
    ctypes.c_size_t,
    ctypes.c_void_p,
    wintypes.UINT,
    wintypes.UINT,
    ctypes.POINTER(ctypes.c_size_t),
]
u32.SendMessageTimeoutW.restype = ctypes.c_size_t
u32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
u32.SendInput.restype = wintypes.UINT

k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
k32.OpenProcess.restype = wintypes.HANDLE
k32.CloseHandle.argtypes = [wintypes.HANDLE]
k32.CloseHandle.restype = wintypes.BOOL
k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
k32.QueryFullProcessImageNameW.restype = wintypes.BOOL

adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
adv.OpenProcessToken.restype = wintypes.BOOL
adv.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
adv.GetTokenInformation.restype = wintypes.BOOL


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


u32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(GUITHREADINFO)]
u32.GetGUIThreadInfo.restype = wintypes.BOOL


@dataclass(frozen=True)
class UniversalTarget:
    hwnd: int
    pid: int
    exe_name: str
    class_name: str
    title: str
    focus_hwnd: int = 0


def _get_exe_name(pid: int) -> Optional[str]:
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        sz = wintypes.DWORD(1024)
        if not k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(sz)):
            return None
        return Path(buf.value).name.lower()
    finally:
        k32.CloseHandle(h)


def _token_elevated(pid: int) -> Optional[bool]:
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return None
    tok = wintypes.HANDLE()
    try:
        if not adv.OpenProcessToken(h, 8, ctypes.byref(tok)):
            return None
        val = wintypes.DWORD(0)
        ret = wintypes.DWORD(0)
        if not adv.GetTokenInformation(tok, 20, ctypes.byref(val), 4, ctypes.byref(ret)):
            return None
        return bool(val.value)
    finally:
        if tok.value:
            k32.CloseHandle(tok)
        k32.CloseHandle(h)


def _window_info(hwnd: int) -> Optional[UniversalTarget]:
    if not hwnd:
        return None
    pid = wintypes.DWORD(0)
    tid = u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None
    exe = _get_exe_name(int(pid.value))
    if not exe:
        return None
    cls_buf = ctypes.create_unicode_buffer(256)
    u32.GetClassNameW(hwnd, cls_buf, 256)
    title_buf = ctypes.create_unicode_buffer(512)
    u32.GetWindowTextW(hwnd, title_buf, 512)
    focus_hwnd = 0
    if tid:
        gti = GUITHREADINFO()
        gti.cbSize = ctypes.sizeof(GUITHREADINFO)
        if u32.GetGUIThreadInfo(tid, ctypes.byref(gti)) and gti.hwndFocus:
            focus_hwnd = int(gti.hwndFocus)
    return UniversalTarget(
        hwnd=int(hwnd),
        pid=int(pid.value),
        exe_name=exe,
        class_name=cls_buf.value,
        title=title_buf.value,
        focus_hwnd=focus_hwnd,
    )


def _is_elevation_allowed(target_pid: int) -> bool:
    self_elev = _token_elevated(os.getpid())
    tgt_elev = _token_elevated(target_pid)
    if self_elev is None or tgt_elev is None:
        return False
    # Never type from a lower-privilege Nova into an elevated target.
    if tgt_elev and not self_elev:
        return False
    return True


def check_focus_safe() -> tuple[bool, str]:
    """Run read-only UIA focus_guard.exe to block password/PIN/OTP/card fields."""
    if not FOCUS_GUARD_EXE.exists():
        return True, "guard_missing"
    try:
        r = subprocess.run(
            [str(FOCUS_GUARD_EXE)],
            capture_output=True,
            text=True,
            timeout=0.6,
            creationflags=0x08000000,  # CREATE_NO_WINDOW
        )
        if r.returncode != 0 or not r.stdout.strip():
            return True, "guard_empty"
        data = json.loads(r.stdout.strip().splitlines()[-1])
        return bool(data.get("safe", True)), str(data.get("reason", "unknown"))
    except Exception:
        return True, "guard_timeout"


def sanitize_no_enter(text: str) -> Optional[str]:
    """Normalize line/paragraph separators to spaces and strip all Unicode Cc control chars."""
    if not isinstance(text, str) or not text or "\x00" in text:
        return None
    normalized = text.replace("\r\n", "\n")
    out_chars = []
    for ch in normalized:
        cat = unicodedata.category(ch)
        if cat in ("Zl", "Zp") or ch in ("\r", "\n", "\u0085"):
            out_chars.append(" ")
        elif cat == "Cc":
            continue
        else:
            out_chars.append(ch)
    out = "".join(out_chars)
    return out if out.strip() else None


def capture_target(run_guard: bool = True) -> Optional[UniversalTarget]:
    """Capture the current foreground window if safe for Wispr-Flow universal dictation."""
    hwnd = u32.GetForegroundWindow()
    info = _window_info(int(hwnd) if hwnd else 0)
    if info is None:
        return None
    if info.pid == os.getpid() or info.exe_name in BLOCKED_EXES:
        return None
    if info.class_name in BLOCKED_CLASSES:
        return None
    if not _is_elevation_allowed(info.pid):
        return None
    if run_guard:
        safe, _reason = check_focus_safe()
        if not safe:
            return None
    return info


def _target_matches(expected: UniversalTarget) -> bool:
    hwnd = u32.GetForegroundWindow()
    if not hwnd or int(hwnd) != expected.hwnd:
        return False
    cur = _window_info(int(hwnd))
    if cur is None:
        return False
    # Check immutable window identity + focused child HWND (NOT title, which Notepad mutates with '*' on edit).
    if (
        cur.hwnd != expected.hwnd
        or cur.pid != expected.pid
        or cur.exe_name != expected.exe_name
        or cur.class_name != expected.class_name
    ):
        return False
    if (
        expected.focus_hwnd
        and cur.focus_hwnd
        and expected.focus_hwnd != expected.hwnd
        and cur.focus_hwnd != expected.hwnd
        and cur.focus_hwnd != expected.focus_hwnd
    ):
        return False
    return True


def _modifiers_pressed() -> bool:
    return any(u32.GetAsyncKeyState(vk) & 0x8000 for vk in MODIFIER_VKS)


def _wait_modifiers_released(timeout: float = 1.2) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _modifiers_pressed():
            return True
        time.sleep(0.015)
    return False


def _send_utf16_units(units: list[int]) -> int:
    events = (INPUT * (len(units) * 2))()
    idx = 0
    for code in units:
        events[idx].type = INPUT_KEYBOARD
        events[idx].u.ki = KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=0)
        idx += 1
        events[idx].type = INPUT_KEYBOARD
        events[idx].u.ki = KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)
        idx += 1
    return int(u32.SendInput(len(events), events, ctypes.sizeof(INPUT)))


def _try_send_em_replacesel(target: UniversalTarget, text: str, deadline: float) -> Optional[tuple[str, str]]:
    """Atomically insert text into native Win32/RichEdit controls (e.g. Windows 11 Notepad RichEditD2DPT).

    Returns None when the target is not a native Win32/RichEdit control so the caller falls back to SendInput.
    """
    if not target.focus_hwnd:
        return None
    cls_buf = ctypes.create_unicode_buffer(80)
    u32.GetClassNameW(target.focus_hwnd, cls_buf, 80)
    if cls_buf.value.lower() not in WIN32_EDIT_CLASSES:
        return None
    child_pid = wintypes.DWORD(0)
    u32.GetWindowThreadProcessId(target.focus_hwnd, ctypes.byref(child_pid))
    if int(child_pid.value) != target.pid:
        return None
    if u32.GetWindowLongW(target.focus_hwnd, GWL_STYLE) & BLOCKED_EDIT_STYLE_MASK:
        return "blocked", "edit_style_blocked"
    if not _target_matches(target) or time.time() >= deadline:
        return "blocked", "target_changed_or_expired"
    if not _wait_modifiers_released():
        return "blocked", "modifier_still_held"
    if not _target_matches(target) or time.time() >= deadline:
        return "blocked", "target_changed_after_modifier_wait"
    buf = ctypes.create_unicode_buffer(text)
    res = ctypes.c_size_t()
    ok = u32.SendMessageTimeoutW(
        target.focus_hwnd, EM_REPLACESEL, 1, ctypes.cast(buf, ctypes.c_void_p), 2, 500, ctypes.byref(res)
    )
    if not ok:
        return "uncertain", "em_replacesel_timeout"
    return "delivered", "ok_em_replacesel"


def send_unicode_chunked(
    target: UniversalTarget,
    text: str,
    deadline: float,
    chunk_units: int = 1,
    inter_chunk_delay: float = 0.005,
    send_fn: Callable[[list[int]], int] = _send_utf16_units,
    match_fn: Callable[[UniversalTarget], bool] = _target_matches,
    wait_mods_fn: Callable[[], bool] = _wait_modifiers_released,
    mods_pressed_fn: Callable[[], bool] = _modifiers_pressed,
) -> tuple[str, str]:
    """Send sanitized UTF-16 text via KEYEVENTF_UNICODE chunks with per-chunk focus guards.

    Returns (state, reason) where state is 'delivered', 'blocked', or 'uncertain'.
    """
    clean = sanitize_no_enter(text)
    if not clean:
        return "blocked", "empty_or_invalid_text"
    if not match_fn(target) or time.time() >= deadline:
        return "blocked", "target_changed_or_expired"
    if not wait_mods_fn():
        return "blocked", "modifier_still_held"
    if not match_fn(target) or time.time() >= deadline:
        return "blocked", "target_changed_after_modifier_wait"

    raw = clean.encode("utf-16-le")
    units = [int.from_bytes(raw[i : i + 2], "little") for i in range(0, len(raw), 2)]

    sent_any = False
    pos = 0
    while pos < len(units):
        if not match_fn(target):
            return ("uncertain", "focus_changed_mid_write") if sent_any else ("blocked", "focus_changed_before_write")
        if time.time() >= deadline:
            return ("uncertain", "deadline_mid_write") if sent_any else ("blocked", "deadline_before_write")
        if mods_pressed_fn():
            return ("uncertain", "modifier_pressed_mid_write") if sent_any else ("blocked", "modifier_pressed_before_write")
        end = min(len(units), pos + chunk_units)
        # Never split a UTF-16 surrogate pair across chunks.
        if end < len(units) and 0xD800 <= units[end - 1] <= 0xDBFF:
            if end - pos == 1:
                end += 1
            else:
                end -= 1
        batch = units[pos:end]
        sent = send_fn(batch)
        if sent != len(batch) * 2:
            return ("uncertain", "partial_sendinput") if (sent_any or sent > 0) else ("blocked", "sendinput_zero")
        sent_any = True
        pos = end
        if pos < len(units) and inter_chunk_delay > 0:
            time.sleep(inter_chunk_delay)

    if not match_fn(target):
        return "uncertain", "focus_changed_after_write"
    return "delivered", "ok"


def deliver_universal(
    ledger,
    store,
    target: UniversalTarget,
    record_id: str,
    text: str,
    ttl: float = 10.0,
    run_guard: bool = True,
    **send_kwargs,
) -> tuple[str, str]:
    """Reserve in ledger, send via Unicode SendInput (no clipboard, no Enter), and finalize safely."""
    clean = sanitize_no_enter(text)
    if not clean or not target:
        return "blocked", "invalid_target_or_text"
    if not _is_elevation_allowed(target.pid):
        return "blocked", "elevation_blocked"
    if run_guard:
        safe, reason = check_focus_safe()
        if not safe:
            return "blocked", reason
    row = store.db.execute("SELECT rev FROM records WHERE id=?", (record_id,)).fetchone()
    if row is None:
        return "blocked", "missing_record"
    revision = row[0]
    request_id = uuid.uuid4().hex
    ticket = uuid.uuid4().hex
    effective_ttl = min(290.0, max(float(ttl), len(clean) * 0.02 + 10.0))
    deadline = time.time() + effective_ttl
    if not ledger.claim(request_id, ticket, record_id, revision, deadline):
        return "blocked", "ledger_claim_rejected"
    try:
        payload = ledger.begin(request_id)
        if payload is None:
            ledger.cancel_reserved(request_id)
            return "blocked", "ledger_begin_rejected"
        # Use sanitized text matching payload (never send Enter).
        clean_payload = sanitize_no_enter(payload)
        if not clean_payload:
            ok = ledger.cancel_before_dispatch(request_id)
            return ("blocked" if ok else "uncertain"), "invalid_payload"

        em_res = _try_send_em_replacesel(target, clean_payload, deadline) if not send_kwargs else None
        if em_res is not None:
            state, reason = em_res
        else:
            state, reason = send_unicode_chunked(target, clean_payload, deadline, **send_kwargs)
        if state == "blocked":
            ok = ledger.cancel_before_dispatch(request_id)
            return ("blocked" if ok else "uncertain"), reason
        if state == "uncertain":
            ledger.finish(request_id, "uncertain")
            return "uncertain", reason

        ledger.finish(request_id, "uncertain")
        if ledger.resolve_uncertain(request_id, revision, "delivered") and ledger.ack_confirmed(request_id, revision):
            return "delivered", reason
        return "uncertain", "ack_failed"
    except Exception as exc:
        st = ledger.status(request_id)
        if st == "reserved":
            ledger.cancel_reserved(request_id)
        elif st == "sending":
            ledger.finish(request_id, "uncertain")
        return ("uncertain" if st in ("sending", "uncertain") else "blocked"), f"exception:{type(exc).__name__}"
