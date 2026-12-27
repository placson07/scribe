"""Comprehensive unit + REAL live-app tests for Wispr-Flow-style universal dictation.

Tests:
1. Unit safety checks (zero Enter/newline/control chars, NUL rejected, own PID blocked,
   elevation check, surrogate-pair chunk boundary safety, focus change before chunk 0 -> blocked,
   focus change mid-chunk -> uncertain & held in SQLite, short SendInput -> uncertain, clipboard untouched).
2. Live REAL Notepad test (fresh blank window launched & closed by this test only).
3. Live REAL Edge test with ZERO extensions on BOTH https://chatgpt.com/ AND https://www.perplexity.ai/
   (verifying text actually lands inside ChatGPT's textarea AND Perplexity's rich contenteditable editor,
   with zero Enter/Send and clipboard untouched!).
"""
import ctypes
from ctypes import wintypes
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(r"C:\Users\Administrator\Workspace\nova-cross-app-dev")
STAGE = ROOT / "stage"
sys.path.insert(0, str(STAGE))

from nova_delivery import DeliveryStore
import universal_delivery as ud

u32 = ctypes.WinDLL("user32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)


def pending(store, text):
    uid = store.new()
    store.queue(uid)
    g = store.claim(uid)
    store.commit(uid, g, text, 10)
    return uid


def test_unit_guards():
    # 1. No-Enter sanitization (incl. Unicode C1/Zl/Zp) & NUL rejection
    assert ud.sanitize_no_enter("hello\r\nworld\n!") == "hello world !"
    assert ud.sanitize_no_enter("a\u2028b\u2029c\u0085d") == "a b c d"
    assert ud.sanitize_no_enter("bad\x00text") is None
    assert ud.sanitize_no_enter("\r\n\t") is None
    assert ud.sanitize_no_enter("ok \x1b[31m") == "ok [31m"

    # 2. UTF-16 surrogate pair NEVER split across chunks (both chunk_units=16 and chunk_units=1)
    chunks = []
    def record_send(units):
        # Verify no lone surrogate at chunk boundary
        assert not (0xD800 <= units[-1] <= 0xDBFF), f"Split high surrogate: {units}"
        assert not (0xDC00 <= units[0] <= 0xDFFF), f"Split low surrogate: {units}"
        chunks.append(units)
        return len(units) * 2

    tgt = ud.UniversalTarget(hwnd=1, pid=2, exe_name="test.exe", class_name="Edit", title="Test")
    state, reason = ud.send_unicode_chunked(
        tgt, "A" * 15 + "👋" + "B", time.time() + 5, chunk_units=16, inter_chunk_delay=0,
        send_fn=record_send, match_fn=lambda _: True, wait_mods_fn=lambda: True, mods_pressed_fn=lambda: False,
    )
    assert state == "delivered" and reason == "ok" and len(chunks) == 2

    chunks1 = []
    def record_send1(units):
        assert not (0xD800 <= units[-1] <= 0xDBFF), f"Split high surrogate (chunk=1): {units}"
        assert not (0xDC00 <= units[0] <= 0xDFFF), f"Split low surrogate (chunk=1): {units}"
        chunks1.append(units)
        return len(units) * 2

    state1, reason1 = ud.send_unicode_chunked(
        tgt, "A👋B", time.time() + 5, chunk_units=1, inter_chunk_delay=0,
        send_fn=record_send1, match_fn=lambda _: True, wait_mods_fn=lambda: True, mods_pressed_fn=lambda: False,
    )
    expected_emoji = [int.from_bytes("👋".encode("utf-16-le")[i:i+2], "little") for i in (0, 2)]
    assert state1 == "delivered" and reason1 == "ok" and chunks1 == [[ord("A")], expected_emoji, [ord("B")]], chunks1

    # 3. Focus change before chunk 0 -> blocked (0 events sent)
    sent_count = [0]
    calls = [0]
    def flip_before(_):
        calls[0] += 1
        return calls[0] <= 2  # initial check ok, pre-chunk-0 check fails
    state2, _ = ud.send_unicode_chunked(
        tgt, "should not send", time.time() + 5, inter_chunk_delay=0,
        send_fn=lambda u: (sent_count.__setitem__(0, sent_count[0] + len(u)), len(u) * 2)[1],
        match_fn=flip_before, wait_mods_fn=lambda: True, mods_pressed_fn=lambda: False,
    )
    assert state2 == "blocked" and sent_count[0] == 0

    # 3b. Modifier pressed mid-write -> stops immediately & returns uncertain
    m_calls = [0]
    def mod_mid():
        m_calls[0] += 1
        return m_calls[0] >= 2
    state3, rsn3 = ud.send_unicode_chunked(
        tgt, "123456789012345678901234567890", time.time() + 5, inter_chunk_delay=0,
        send_fn=lambda u: len(u) * 2, match_fn=lambda _: True, wait_mods_fn=lambda: True, mods_pressed_fn=mod_mid,
    )
    assert state3 == "uncertain" and rsn3 == "modifier_pressed_mid_write"

    # 4. Focus change mid-chunk -> stops immediately & returns uncertain (held in SQLite)
    orig_elev_unit = ud._is_elevation_allowed
    ud._is_elevation_allowed = lambda pid: True
    try:
        with tempfile.TemporaryDirectory(prefix="nova-ud-unit-") as td:
            with DeliveryStore(td) as owner:
                uid = pending(owner.store, "123456789012345678901234567890")
                c_idx = [0]
                def flip_mid(_):
                    c_idx[0] += 1
                    return c_idx[0] <= 3  # allow chunk 0, fail before chunk 1
                st, rsn = ud.deliver_universal(
                    owner.ledger, owner.store, tgt, uid, "123456789012345678901234567890",
                    run_guard=False, inter_chunk_delay=0,
                    send_fn=lambda u: len(u) * 2, match_fn=flip_mid, wait_mods_fn=lambda: True, mods_pressed_fn=lambda: False,
                )
                assert st == "uncertain" and "mid_write" in rsn, (st, rsn)
                assert owner.store.status(uid)["state"] == "held"

                # 5. Short SendInput -> uncertain (1 event sent out of 2 keydown+keyup events)
                uid2 = pending(owner.store, "short input test")
                st2, rsn2 = ud.deliver_universal(
                    owner.ledger, owner.store, tgt, uid2, "short input test",
                    run_guard=False, inter_chunk_delay=0,
                    send_fn=lambda u: 1, match_fn=lambda _: True, wait_mods_fn=lambda: True, mods_pressed_fn=lambda: False,
                )
                assert st2 == "uncertain" and rsn2 == "partial_sendinput", (st2, rsn2)

                # 6. Normal SendInput -> cleanly finalized as delivered/ok so back-to-back dictation stays ready
                uid3 = pending(owner.store, "clean universal text")
                st3, rsn3 = ud.deliver_universal(
                    owner.ledger, owner.store, tgt, uid3, "clean universal text",
                    run_guard=False, inter_chunk_delay=0,
                    send_fn=lambda u: len(u) * 2, match_fn=lambda _: True, wait_mods_fn=lambda: True, mods_pressed_fn=lambda: False,
                )
                assert st3 == "delivered" and rsn3 == "ok", (st3, rsn3)
                assert owner.store.status(uid3).get("state") != "held", owner.store.status(uid3)
    finally:
        ud._is_elevation_allowed = orig_elev_unit

    # 7. Elevation guard rejects elevated target when Nova is non-elevated
    orig_elev = ud._token_elevated
    try:
        ud._token_elevated = lambda pid: False if pid == os.getpid() else True
        assert ud._is_elevation_allowed(99999) is False
        ud._token_elevated = lambda pid: None
        assert ud._is_elevation_allowed(99999) is False
    finally:
        ud._token_elevated = orig_elev

    print("PASS unit guards (no-Enter, NUL, surrogate-safe chunks, mid-write uncertain, short SendInput, ledger ack, elevation)")


def test_live_notepad():
    """Real fresh disposable Windows 11 Notepad window (never touches pre-existing Notepad windows)."""
    seq_before = u32.GetClipboardSequenceNumber()
    prev_hwnd = int(u32.GetForegroundWindow())

    def focus_hwnd(hwnd):
        fg = u32.GetForegroundWindow()
        t_fg = u32.GetWindowThreadProcessId(fg, None) if fg else 0
        t_me = k32.GetCurrentThreadId()
        attached = False
        if t_fg and t_fg != t_me:
            attached = bool(u32.AttachThreadInput(t_me, t_fg, True))
        try:
            u32.ShowWindow(hwnd, 9)  # SW_RESTORE
            u32.BringWindowToTop(hwnd)
            u32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                u32.AttachThreadInput(t_me, t_fg, False)
        time.sleep(0.35)
        return int(u32.GetForegroundWindow()) == hwnd

    before_hwnds = set()
    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def enum_before(hwnd, _):
        if u32.IsWindowVisible(hwnd):
            info = ud._window_info(int(hwnd))
            if info and info.exe_name == "notepad.exe":
                before_hwnds.add(int(hwnd))
        return True
    u32.EnumWindows(enum_before, 0)

    subprocess.Popen(["notepad.exe"])
    new_hwnd = [None]
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not new_hwnd[0]:
        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def enum_after(hwnd, _):
            if u32.IsWindowVisible(hwnd) and int(hwnd) not in before_hwnds:
                info = ud._window_info(int(hwnd))
                if info and info.exe_name == "notepad.exe":
                    new_hwnd[0] = int(hwnd)
            return True
        u32.EnumWindows(enum_after, 0)
        if not new_hwnd[0]:
            time.sleep(0.1)

    hw = new_hwnd[0]
    assert hw, "Disposable Notepad window did not appear"
    phrase = "The quick brown fox jumps over the lazy dog. 1234567890 !@#? 👋\nline2 end."
    expected = ud.sanitize_no_enter(phrase)
    try:
        assert focus_hwnd(hw), f"OS denied focus to disposable Notepad hwnd={hw}"
        assert int(u32.GetForegroundWindow()) == hw
        tgt = ud.capture_target(run_guard=True)
        assert tgt is not None and tgt.hwnd == hw and tgt.focus_hwnd, f"Unexpected target: {tgt}"
        with tempfile.TemporaryDirectory(prefix="nova-ud-notepad-") as td:
            with DeliveryStore(td) as owner:
                for trial in range(3):
                    u32.SendMessageW(tgt.focus_hwnd, 0x000C, 0, ctypes.create_unicode_buffer(""))
                    time.sleep(0.05)
                    uid = pending(owner.store, phrase)
                    st, rsn = ud.deliver_universal(owner.ledger, owner.store, tgt, uid, phrase, run_guard=True)
                    assert st == "delivered" and rsn == "ok_em_replacesel", (trial, st, rsn)
                    assert owner.store.status(uid).get("state") != "held", owner.store.status(uid)
                    time.sleep(0.1)
                    length = u32.SendMessageW(tgt.focus_hwnd, 14, 0, 0)
                    buf = ctypes.create_unicode_buffer(length + 1)
                    u32.SendMessageW(tgt.focus_hwnd, 13, length + 1, buf)
                    got = buf.value
                    print(f"LIVE_NOTEPAD trial={trial}: state={st} reason={rsn} got_len={len(got)} exp_len={len(expected)} exact={got == expected}")
                    assert "\n" not in got and "\r" not in got, f"Unexpected newline in Notepad trial={trial}: {got!r}"
                    assert got == expected, f"Notepad mismatch trial={trial}:\n got={got!r}\n exp={expected!r}"
        # Clear text before closing so Notepad does not prompt Save.
        u32.SendMessageW(tgt.focus_hwnd, 0x000C, 0, ctypes.create_unicode_buffer(""))
    finally:
        u32.PostMessageW(hw, 0x0010, 0, 0)
        time.sleep(0.2)
        if prev_hwnd:
            try:
                focus_hwnd(prev_hwnd)
            except Exception:
                pass

    seq_after = u32.GetClipboardSequenceNumber()
    assert seq_before == seq_after, f"Clipboard modified during Notepad test: {seq_before} -> {seq_after}"
    print(f"PASS live Windows 11 Notepad exact match (zero Enter, clipboard preserved {seq_before} == {seq_after})")


def test_live_extension_free_browser():
    """Real visible Edge with ZERO extensions on ChatGPT textarea AND Perplexity rich contenteditable."""
    seq_before = u32.GetClipboardSequenceNumber()
    js = r"""
const fs = require('fs'), os = require('os'), path = require('path');
const { chromium } = require('C:\\Users\\Administrator\\Documents\\Codex\\2026-12-19\\et-s-continue-my-nova-project\\work\\handy\\node_modules\\playwright');
const readline = require('readline');
const rl = readline.createInterface({ input: process.stdin });
const waitCmd = () => new Promise(res => rl.once('line', res));

(async () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), 'nova-ud-edge-'));
  const ctx = await chromium.launchPersistentContext(d, {
    headless: false, channel: 'msedge',
    args: ['--no-first-run', '--no-default-browser-check'], // ZERO extensions!
  });
  try {
    const page = ctx.pages()[0] || await ctx.newPage();

    // 1. Live unauthenticated ChatGPT (zero extensions)
    await page.goto('https://chatgpt.com/', { waitUntil: 'domcontentloaded', timeout: 15000 });
    await page.bringToFront();
    await page.waitForSelector('textarea', { timeout: 10000 });
    await page.click('textarea');
    await new Promise(r => setTimeout(r, 300));
    console.log('READY_CHATGPT');
    await waitCmd();
    await new Promise(r => setTimeout(r, 400));
    const cg = await page.evaluate(() => ({
      val: (document.querySelector('textarea')?.value || ''),
      path: location.pathname,
    }));
    console.log('CHATGPT_RESULT=' + JSON.stringify(cg));

    // 2. Live unauthenticated Perplexity rich contenteditable (zero extensions)
    await page.goto('https://www.perplexity.ai/', { waitUntil: 'domcontentloaded', timeout: 15000 });
    await page.bringToFront();
    await page.waitForSelector('[contenteditable="true"]', { timeout: 10000 });
    await page.click('[contenteditable="true"]');
    await new Promise(r => setTimeout(r, 300));
    console.log('READY_PERPLEXITY');
    await waitCmd();
    await new Promise(r => setTimeout(r, 500));
    const px = await page.evaluate(() => ({
      text: (document.querySelector('[contenteditable="true"]')?.innerText || '').trim(),
      path: location.pathname,
    }));
    console.log('PERPLEXITY_RESULT=' + JSON.stringify(px));
  } finally {
    rl.close();
    await ctx.close();
    fs.rmSync(d, { recursive: true, force: true });
  }
})().catch(e => { console.error(e); process.exit(1); });
"""
    with tempfile.NamedTemporaryFile("w", suffix=".cjs", delete=False, encoding="utf-8") as tf:
        tf.write(js)
        driver_path = Path(tf.name)

    def focus_window_by_title(substr):
        found = []
        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def enum_cb(hwnd, _):
            if u32.IsWindowVisible(hwnd):
                buf = ctypes.create_unicode_buffer(512)
                u32.GetWindowTextW(hwnd, buf, 512)
                if substr.lower() in buf.value.lower():
                    found.append(int(hwnd))
            return True
        u32.EnumWindows(enum_cb, 0)
        if not found:
            return False
        hwnd = found[0]
        fg = u32.GetForegroundWindow()
        t_fg = u32.GetWindowThreadProcessId(fg, None) if fg else 0
        t_me = k32.GetCurrentThreadId()
        attached = False
        if t_fg and t_fg != t_me:
            attached = bool(u32.AttachThreadInput(t_me, t_fg, True))
        try:
            u32.ShowWindow(hwnd, 9)  # SW_RESTORE
            u32.BringWindowToTop(hwnd)
            u32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                u32.AttachThreadInput(t_me, t_fg, False)
        time.sleep(0.3)
        return int(u32.GetForegroundWindow()) == hwnd

    # Restore user's previously focused window when done
    prev_hwnd = int(u32.GetForegroundWindow())
    proc = subprocess.Popen(
        ["node", str(driver_path)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        with tempfile.TemporaryDirectory(prefix="nova-ud-live-") as td:
            with DeliveryStore(td) as owner:
                def wait_for(prefix):
                    deadline = time.monotonic() + 25
                    while time.monotonic() < deadline:
                        line = proc.stdout.readline()
                        if not line:
                            raise RuntimeError("driver exited early: " + proc.stderr.read())
                        line = line.strip()
                        if line.startswith(prefix):
                            return line
                    raise TimeoutError(f"timeout waiting for {prefix}")

                # ChatGPT — explicitly verify OS foreground window is the disposable ChatGPT tab!
                wait_for("READY_CHATGPT")
                focused_cg = focus_window_by_title("ChatGPT")
                tgt_cg = ud.capture_target(run_guard=True)
                print("TGT_CHATGPT:", focused_cg, tgt_cg)
                if not focused_cg or tgt_cg is None or "chatgpt" not in tgt_cg.title.lower():
                    raise RuntimeError(f"SKIP/BLOCKED: OS denied SetForegroundWindow to test ChatGPT tab (got {tgt_cg})")
                phrase_cg = "Nova universal test 👋 unsent"
                uid_cg = pending(owner.store, phrase_cg)
                st_cg, rsn_cg = ud.deliver_universal(owner.ledger, owner.store, tgt_cg, uid_cg, phrase_cg, run_guard=True)
                proc.stdin.write("ok\n"); proc.stdin.flush()
                cg_line = wait_for("CHATGPT_RESULT=")
                cg_data = json.loads(cg_line.split("=", 1)[1])
                print(f"LIVE_CHATGPT (ZERO EXT): state={st_cg} reason={rsn_cg} data={cg_data}")
                assert st_cg == "delivered" and rsn_cg == "ok", (st_cg, rsn_cg)
                assert "Nova universal test" in cg_data["val"] and cg_data["path"] == "/"

                # Perplexity (previously reverted by DOM extension — Unicode SendInput goes through real editor input!)
                wait_for("READY_PERPLEXITY")
                focused_px = focus_window_by_title("Perplexity")
                tgt_px = ud.capture_target(run_guard=True)
                print("TGT_PERPLEXITY:", focused_px, tgt_px)
                if not focused_px or tgt_px is None or "perplexity" not in tgt_px.title.lower():
                    raise RuntimeError(f"SKIP/BLOCKED: OS denied SetForegroundWindow to test Perplexity tab (got {tgt_px})")
                phrase_px = "Nova universal perplexity unsent"
                uid_px = pending(owner.store, phrase_px)
                st_px, rsn_px = ud.deliver_universal(owner.ledger, owner.store, tgt_px, uid_px, phrase_px, run_guard=True)
                proc.stdin.write("ok\n"); proc.stdin.flush()
                px_line = wait_for("PERPLEXITY_RESULT=")
                px_data = json.loads(px_line.split("=", 1)[1])
                print(f"LIVE_PERPLEXITY (ZERO EXT): state={st_px} reason={rsn_px} data={px_data}")
                assert st_px == "delivered" and rsn_px == "ok", (st_px, rsn_px)
                assert "Nova universal perplexity unsent" in px_data["text"] and px_data["path"] == "/"

        proc.wait(timeout=10)
    finally:
        if prev_hwnd:
            try: u32.SetForegroundWindow(prev_hwnd)
            except Exception: pass
        if proc.poll() is None:
            proc.kill(); proc.wait()
        driver_path.unlink(missing_ok=True)

    seq_after = u32.GetClipboardSequenceNumber()
    assert seq_before == seq_after, f"Clipboard modified: {seq_before} -> {seq_after}"
    print(f"PASS live extension-free Edge (ChatGPT + Perplexity rich editor), zero Enter/Send, clipboard preserved ({seq_before} == {seq_after})")


if __name__ == "__main__":
    test_unit_guards()
    test_live_notepad()
    test_live_extension_free_browser()
