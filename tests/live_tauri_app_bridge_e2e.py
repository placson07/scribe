"""Full automated E2E test of the ACTUAL rebuilt staged Tauri app (`nova-lab.exe`).

Verifies with zero user interaction and zero personal accounts:
1. Launching `nova-lab.exe` (normal `stage_user` mode, NO smoke/test flags) automatically
   starts the multi-browser bridge inside `speech21.py` and publishes `bridge.session.json`.
2. Launching disposable visible Edge with the unpacked Nova extension automatically spawns
   `nova-native-host.exe` via HKCU Registry and connects straight to `nova-lab.exe`.
3. `popup.html` inside Edge displays `Connected` with `lastError: null`.
4. Clipboard sequence number is completely unchanged.
5. Cleanly closes ONLY the `nova-lab.exe` PID we launched and its child worker.
"""
import ctypes
import json
import os
import subprocess
import sys
import time
from pathlib import Path
import psutil

ROOT = Path(r"C:\Users\Administrator\Workspace\nova-cross-app-dev")
APP_EXE = ROOT / "stage" / "app" / "target" / "debug" / "nova-lab.exe"
SESSION_FILE = Path(os.environ["LOCALAPPDATA"]) / "NovaCrossAppBridge" / "profile" / "bridge.session.json"
DRIVER = ROOT / "tests" / "live_worker_edge_driver.cjs"


def kill_tree(pid):
    try:
        parent = psutil.Process(pid)
        children = parent.children(recursive=True)
        for c in children:
            try:
                c.terminate()
            except psutil.Error:
                pass
        parent.terminate()
        psutil.wait_procs(children + [parent], timeout=5)
    except psutil.Error:
        pass


def main():
    assert APP_EXE.exists(), f"Missing {APP_EXE}"
    # Guard against any existing nova-lab instance
    existing = [p.pid for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() == "nova-lab.exe"]
    if existing:
        raise RuntimeError(f"Another nova-lab.exe is already running: {existing}")

    seq_before = ctypes.windll.user32.GetClipboardSequenceNumber()
    if SESSION_FILE.exists():
        SESSION_FILE.unlink()

    env = os.environ.copy()
    for k in ("NOVA_TEST", "NOVA_TEST_SCENARIO", "NOVA_TEST_TRAY", "NOVA_REPLAY", "NOVA_BRIDGE_TEST_MODE", "NOVA_BRIDGE_PROFILE_DIR"):
        env.pop(k, None)

    app = subprocess.Popen([str(APP_EXE)], env=env)
    try:
        # 1. Wait for nova-lab.exe -> library.js boot() -> speech21.py bridge:enable
        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            if app.poll() is not None:
                raise RuntimeError(f"nova-lab.exe exited early with code {app.returncode}")
            if SESSION_FILE.exists():
                break
            time.sleep(0.25)
        assert SESSION_FILE.exists(), "nova-lab.exe did NOT auto-publish bridge.session.json!"
        sess = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
        print(f"PASS nova-lab.exe auto-started bridge pipe={sess['pipe_name']} server_pid={sess['server_pid']}")

        # 2. Launch visible disposable Edge and confirm popup reports Connected to nova-lab.exe
        r = subprocess.run(["node", str(DRIVER)], capture_output=True, text=True, timeout=45)
        print("EDGE_DRIVER_STDOUT:\n" + r.stdout.strip())
        if r.stderr.strip():
            print("EDGE_DRIVER_STDERR:\n" + r.stderr.strip())
        assert r.returncode == 0, f"Edge driver failed rc={r.returncode}"
        assert "EXT_ID_OK=ngbheddadbhgjhkpgfaaedonoklpggeh" in r.stdout
        assert "POPUP_BRIDGE_STATUS=Connected" in r.stdout, f"Popup did NOT show Connected: {r.stdout}"
        assert '"lastError":null' in r.stdout, f"Unexpected SW lastError: {r.stdout}"
        print("PASS real rebuilt nova-lab.exe <-> HKCU nova-native-host.exe <-> visible Edge Connected!")
    finally:
        kill_tree(app.pid)

    # Allow brief moment for cleanup
    time.sleep(0.5)
    if SESSION_FILE.exists():
        # Terminate leaves session file unless graceful quit; remove only stale file for our dead server_pid
        try:
            data = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
            if not psutil.pid_exists(int(data.get("server_pid", 0))):
                SESSION_FILE.unlink(missing_ok=True)
                print("NOTE removed stale bridge.session.json after hard process terminate (expected on force-close)")
        except Exception:
            pass

    seq_after = ctypes.windll.user32.GetClipboardSequenceNumber()
    assert seq_before == seq_after, f"Clipboard modified: {seq_before} -> {seq_after}"
    print(f"PASS clipboard preserved ({seq_before} == {seq_after})")


if __name__ == "__main__":
    main()
