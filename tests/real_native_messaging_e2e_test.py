"""Real production-mode native-messaging E2E test (NO NOVA_BRIDGE_TEST_MODE, NO NOVA_BRIDGE_PROFILE_DIR).

Verifies:
1. Real BridgePipeServer writes bridge.session.json into default shared profile dir.
2. Real Microsoft Edge launches a disposable profile loading C:\\Users\\Administrator\\Workspace\\nova-cross-app-dev\\extension.
3. Edge assigns the exact deterministic extension ID (ngbheddadbhgjhkpgfaaedonoklpggeh).
4. Edge automatically launches nova-native-host.exe via the registered HKCU native messaging manifest.
5. nova-native-host.exe passes PRODUCTION parent-process check (msedge.exe), argv extension-ID check,
   reparse-free profile discovery, server PID check, and 256-bit token handshake.
6. Unpermitted origin (http://127.0.0.1) fails closed with `origin_permission_not_granted`.
7. Clipboard sequence number is unchanged.
"""
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(r"C:\Users\Administrator\Workspace\nova-cross-app-dev")
sys.path.insert(0, str(ROOT / "stage"))
sys.path.insert(0, str(ROOT / "bridge"))

from pipe_server import BridgePipeServer

EXT_ID = "ngbheddadbhgjhkpgfaaedonoklpggeh"
EXT_DIR = ROOT / "extension"
HOST_EXE = ROOT / "bridge" / "native-host" / "target" / "release" / "nova-native-host.exe"
PROFILE_DIR = Path(os.environ["LOCALAPPDATA"]) / "NovaCrossAppBridge" / "profile"
NODE_SCRIPT = ROOT / "tests" / "real_native_messaging_driver.cjs"


def main():
    seq_before = ctypes.windll.user32.GetClipboardSequenceNumber()
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    server = BridgePipeServer(
        profile_dir=PROFILE_DIR,
        allowed_host_exe=HOST_EXE,
        pinned_extension_id=EXT_ID,
        allow_test_browser=False,  # STRICT PRODUCTION MODE: chrome.exe or msedge.exe only
        server_exe_pin=Path(sys.executable),
    )
    server.start()
    proc = None
    try:
        proc = subprocess.Popen(
            ["node", str(NODE_SCRIPT)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        connected = server.wait_connected(timeout=15.0)
        if not connected:
            out, err = proc.communicate(timeout=5)
            raise AssertionError(
                f"Edge did NOT connect to production pipe server! reject={server.last_reject_reason}\nstdout={out}\nstderr={err}"
            )
        info = dict(server.connection_info)
        print("PASS production native-host connected:", json.dumps(info))
        assert info["extension_id"] == EXT_ID
        assert info["browser_exe"] in ("msedge.exe", "chrome.exe")

        # Drive fail-closed capture against an unpermitted loopback origin
        res = server.rpc("capture", {"frame_id": 0}, timeout=5.0)
        print("capture (unpermitted origin) reply:", json.dumps(res))
        assert res.get("result") in ("blocked", "unsupported"), f"Expected fail-closed capture, got {res}"

        # Drive cancel for unknown ticket -> must report canceled-before-apply
        cres = server.rpc("cancel", {"ticket": "00000000-0000-0000-0000-000000000000"}, timeout=3.0)
        print("cancel (unknown ticket) reply:", json.dumps(cres))
        assert cres.get("result") == "canceled-before-apply"

        out, err = proc.communicate(timeout=20)
        print("driver stdout:", out.strip())
        if proc.returncode != 0:
            raise AssertionError(f"driver failed (rc={proc.returncode}): {err}")
    finally:
        if proc and proc.poll() is None:
            proc.kill()
            proc.wait()
        server.close()

    seq_after = ctypes.windll.user32.GetClipboardSequenceNumber()
    assert seq_before == seq_after, f"Clipboard modified: {seq_before} -> {seq_after}"
    assert not (PROFILE_DIR / "bridge.session.json").exists(), "session file leaked after close"
    print(f"PASS full production Edge -> HKCU -> nova-native-host.exe -> BridgePipeServer E2E (clipboard {seq_before} == {seq_after})")


if __name__ == "__main__":
    main()
