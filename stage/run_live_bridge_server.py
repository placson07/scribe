"""Runs the isolated Nova cross-app bridge worker (`stage/speech21.py`) in production mode.

Does NOT touch Nova 1.9.1 or any real account/draft.
Watches `%LOCALAPPDATA%\\NovaCrossAppBridge\\profile\\live_cmd.json` for local test commands
(`status`, `capture`, `deliver_synthetic`, `stop`) and writes results to `live_result.json`.
"""
import ctypes
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(r"C:\Users\Administrator\Workspace\nova-cross-app-dev")
PY = Path(r"C:\Users\Administrator\Documents\Codex\2026-12-19\wja\work\bench\Scripts\python.exe")
WORKER = ROOT / "stage" / "speech21.py"
EXT_ID = "ngbheddadbhgjhkpgfaaedonoklpggeh"
BASE = Path(os.environ["LOCALAPPDATA"]) / "NovaCrossAppBridge" / "profile"
CMD_FILE = BASE / "live_cmd.json"
RES_FILE = BASE / "live_result.json"

ALLOWED_ORIGINS = [
    "https://chatgpt.com",
    "https://claude.ai",
    "https://gemini.google.com",
    "https://www.perplexity.ai",
    "https://teams.microsoft.com",
    "https://teams.cloud.microsoft",
    "https://mail.google.com",
    "https://outlook.office.com",
    "https://outlook.live.com",
    "https://outlook.cloud.microsoft",
    "https://chat.google.com",
    "https://app.slack.com",
]

stop_flag = False


def _on_signal(_sig, _frame):
    global stop_flag
    stop_flag = True


def send(proc, cmd):
    proc.stdin.write(cmd + "\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    if not line:
        raise RuntimeError(f"worker exited on cmd={cmd}")
    return json.loads(line)


def is_plain_file(path: Path) -> bool:
    try:
        st = os.lstat(path)
        import stat
        if not stat.S_ISREG(st.st_mode):
            return False
        if getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
            return False
        return True
    except OSError:
        return False


def main():
    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)
    BASE.mkdir(parents=True, exist_ok=True)
    if CMD_FILE.exists() and is_plain_file(CMD_FILE):
        CMD_FILE.unlink(missing_ok=True)

    env = dict(os.environ)
    env["NOVA_STAGE_PROFILE"] = "stage_user"
    env.pop("NOVA_BRIDGE_TEST_MODE", None)
    env.pop("NOVA_BRIDGE_PROFILE_DIR", None)

    proc = subprocess.Popen(
        [str(PY), "-B", str(WORKER)],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    try:
        en = send(proc, "bridge:" + json.dumps({
            "op": "enable",
            "origins": ALLOWED_ORIGINS,
            "extension_id": EXT_ID,
            "allow_test_browser": False,
        }))
        print(f"BRIDGE_READY {json.dumps(en)}", flush=True)
        last_conn = None
        last_poll = 0.0
        while not stop_flag:
            now = time.monotonic()
            if CMD_FILE.exists() and is_plain_file(CMD_FILE):
                try:
                    req = json.loads(CMD_FILE.read_text(encoding="utf-8-sig"))
                    CMD_FILE.unlink(missing_ok=True)
                except Exception as exc:
                    print(f"CMD_READ_ERR {exc}", flush=True)
                    req = None
                if req:
                    op = req.get("op")
                    if op == "stop":
                        RES_FILE.write_text(json.dumps({"ok": True, "op": "stop"}), encoding="utf-8")
                        break
                    elif op == "status":
                        res = send(proc, "bridge:" + json.dumps({"op": "status"}))
                        RES_FILE.write_text(json.dumps(res), encoding="utf-8")
                    elif op == "capture":
                        res = send(proc, "bridge:" + json.dumps({"op": "capture", "frame_id": int(req.get("frame_id", 0)), "ttl": 30}))
                        RES_FILE.write_text(json.dumps(res), encoding="utf-8")
                    elif op == "confirm_last":
                        uid = str(req.get("record_id", ""))
                        req_id = str(req.get("request_id", ""))
                        ack = req.get("acknowledged") is True
                        if not ack or not uid or not req_id:
                            RES_FILE.write_text(json.dumps({"error": "record_id, request_id, and acknowledged=true required"}), encoding="utf-8")
                        else:
                            ds = send(proc, "db:" + json.dumps({"op": "delivery-status", "id": uid}))
                            rev = ds.get("revision")
                            c = send(proc, "db:" + json.dumps({"op": "delivery-confirm", "id": uid, "request": req_id, "revision": rev, "acknowledged": True}))
                            rel = send(proc, "bridge:" + json.dumps({"op": "resolve-quarantine", "request_id": req_id}))
                            RES_FILE.write_text(json.dumps({"op": "confirm_last", "confirm": c, "quarantine": rel}), encoding="utf-8")
                    elif op == "deliver_synthetic":
                        text = str(req.get("text", "Nova synthetic live test - unsent"))
                        if not text.startswith("Nova synthetic"):
                            RES_FILE.write_text(json.dumps({"error": "text must start with Nova synthetic"}), encoding="utf-8")
                        else:
                            seq_before = ctypes.windll.user32.GetClipboardSequenceNumber()
                            deadline = time.monotonic() + float(req.get("wait_seconds", 20))
                            cap = None
                            while time.monotonic() < deadline and not stop_flag:
                                cap = send(proc, "bridge:" + json.dumps({"op": "capture", "frame_id": int(req.get("frame_id", 0)), "ttl": 15}))
                                if cap.get("result") == "captured":
                                    break
                                time.sleep(0.5)
                            if not cap or cap.get("result") != "captured":
                                seq_after = ctypes.windll.user32.GetClipboardSequenceNumber()
                                RES_FILE.write_text(json.dumps({
                                    "step": "capture_timeout",
                                    "last_capture": cap,
                                    "seq_before": seq_before,
                                    "seq_after": seq_after,
                                    "clipboard_preserved": seq_before == seq_after,
                                }), encoding="utf-8")
                            else:
                                rec = send(proc, "db:" + json.dumps({"op": "synthetic-held", "text": text}))
                                uid = rec["id"]
                                deliv = send(proc, "bridge:" + json.dumps({"op": "deliver", "id": uid}))
                                seq_after = ctypes.windll.user32.GetClipboardSequenceNumber()
                                RES_FILE.write_text(json.dumps({
                                    "step": "delivered_once",
                                    "capture": cap,
                                    "record_id": uid,
                                    "delivery": deliv,
                                    "seq_before": seq_before,
                                    "seq_after": seq_after,
                                    "clipboard_preserved": seq_before == seq_after,
                                }), encoding="utf-8")
                    print(f"CMD_DONE {op}", flush=True)

            if now - last_poll >= 1.0:
                last_poll = now
                st = send(proc, "bridge:" + json.dumps({"op": "status"}))
                conn = bool(st.get("connected"))
                if conn != last_conn:
                    last_conn = conn
                    print(f"STATE {'CONNECTED' if conn else 'DISCONNECTED'} {json.dumps(st)}", flush=True)
            time.sleep(0.15)
    finally:
        try:
            send(proc, "bridge:" + json.dumps({"op": "disable"}))
        except Exception:
            pass
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        print("BRIDGE_STOPPED", flush=True)


if __name__ == "__main__":
    main()
