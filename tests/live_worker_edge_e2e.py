"""Full live E2E test: real speech21.py worker -> BridgePipeServer -> HKCU Registry
-> compiled Rust nova-native-host.exe -> visible Microsoft Edge with unpacked extension.

Zero test mode flags, zero personal accounts/cookies, zero Enter/Send.
"""
import ctypes
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(r"C:\Users\Administrator\Workspace\nova-cross-app-dev")
PY = Path(r"C:\Users\Administrator\Documents\Codex\2026-12-19\wja\work\bench\Scripts\python.exe")
WORKER = ROOT / "stage" / "speech21.py"
EXT_ID = "ngbheddadbhgjhkpgfaaedonoklpggeh"
DRIVER = ROOT / "tests" / "live_worker_edge_driver.cjs"
SESSION_FILE = Path(os.environ["LOCALAPPDATA"]) / "NovaCrossAppBridge" / "profile" / "bridge.session.json"


def send_cmd(proc, cmd):
    proc.stdin.write(cmd + "\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    if not line:
        raise RuntimeError(f"Worker exited unexpectedly on cmd={cmd}")
    return json.loads(line)


def main():
    seq_before = ctypes.windll.user32.GetClipboardSequenceNumber()
    env = dict(os.environ)
    env["NOVA_STAGE_PROFILE"] = "stage_user"
    env.pop("NOVA_BRIDGE_TEST_MODE", None)
    env.pop("NOVA_BRIDGE_PROFILE_DIR", None)

    worker = subprocess.Popen(
        [str(PY), "-B", str(WORKER)],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    edge = None
    try:
        en = send_cmd(worker, "bridge:" + json.dumps({
            "op": "enable",
            "origins": ["https://chatgpt.com"],
            "extension_id": EXT_ID,
            "allow_test_browser": False,
        }))
        print("WORKER_ENABLE:", json.dumps(en))
        assert en.get("enabled") is True
        assert SESSION_FILE.exists(), f"Expected session file at {SESSION_FILE}"

        edge = subprocess.Popen(
            ["node", str(DRIVER)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        # Wait up to 15s for real Edge + HKCU nova-native-host.exe to connect to speech21.py
        connected = False
        st = None
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            st = send_cmd(worker, "bridge:" + json.dumps({"op": "status"}))
            if st.get("connected"):
                connected = True
                break
            time.sleep(0.25)

        print("WORKER_STATUS:", json.dumps(st))
        assert connected, f"Real Edge did NOT connect to speech21.py! status={st}"

        # Wait briefly for driver to open ChatGPT and focus the blank unauthenticated textarea
        time.sleep(5.0)
        cap = send_cmd(worker, "bridge:" + json.dumps({"op": "capture", "frame_id": 0}))
        print("CAPTURE_BEFORE_GRANT:", json.dumps(cap))
        assert cap.get("result") in ("blocked", "unsupported")

        out, err = edge.communicate(timeout=30)
        print("EDGE_DRIVER_STDOUT:\n" + out.strip())
        if err.strip():
            print("EDGE_DRIVER_STDERR:\n" + err.strip())
        assert edge.returncode == 0, f"Edge driver failed rc={edge.returncode}"

        dis = send_cmd(worker, "bridge:" + json.dumps({"op": "disable"}))
        print("WORKER_DISABLE:", json.dumps(dis))
        assert dis.get("enabled") is False
    finally:
        if edge and edge.poll() is None:
            edge.kill()
            edge.wait()
        try:
            worker.stdin.close()
        except Exception:
            pass
        try:
            worker.wait(timeout=5)
        except subprocess.TimeoutExpired:
            worker.kill()
            worker.wait()

    assert not SESSION_FILE.exists(), f"Session file left behind: {SESSION_FILE}"
    seq_after = ctypes.windll.user32.GetClipboardSequenceNumber()
    assert seq_before == seq_after, f"Clipboard modified: {seq_before} -> {seq_after}"
    print(f"PASS live speech21.py + visible Edge + HKCU nova-native-host.exe E2E (clipboard {seq_before} == {seq_after})")


if __name__ == "__main__":
    main()
