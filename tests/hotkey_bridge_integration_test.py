"""Integration test for speech21.py hotkey -> browser bridge -> quarantine release lifecycle.

Uses an isolated temp stage profile and mocked bridge transport (zero real microphone,
zero personal browser/drafts, zero clipboard mutation).
"""
import ctypes
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(r"C:\Users\Administrator\Workspace\nova-cross-app-dev")
STAGE = ROOT / "stage"
PROFILE_NAME = "hotkey_bridge_test_" + os.urandom(4).hex()
PROFILE_DIR = STAGE / "profiles" / PROFILE_NAME
os.environ["NOVA_STAGE_PROFILE"] = PROFILE_NAME
sys.path.insert(0, str(STAGE))

import speech21
from bridge_broker import BridgeBroker


class _FakeSession:
    def __init__(self, conn_info):
        self.connection_info = conn_info


class FakeBridgeServer:
    def __init__(self):
        self.conn = {
            "connection_id": "conn-chrome-1",
            "extension_id": speech21.PINNED_EXTENSION_ID,
            "browser_exe": "chrome.exe",
            "browser_pid": 1234,
            "host_pid": 5678,
            "host_exe": "nova-native-host.exe",
        }
        self._sessions = {"conn-chrome-1": _FakeSession(self.conn)}
        self.connection_info = self.conn
        self.last_rpc_connection_id = "conn-chrome-1"
        self.calls = []
        self.capture_n = 0
        self.commit_result = "submitted-unverified"

    def is_connected(self):
        return True

    def connected_browsers(self):
        return ["chrome.exe"]

    def _foreground_browser_exe(self):
        return "chrome.exe"

    def rpc(self, op, payload, timeout=2.0, connection_id=None):
        self.calls.append((op, connection_id))
        if op == "capture":
            self.capture_n += 1
            return {
                "result": "captured",
                "target": {
                    "origin": "https://chatgpt.com",
                    "app_policy": "ai_chatgpt",
                    "tab_id": 1,
                    "frame_id": 0,
                    "document_id": "doc-1",
                    "editor_fingerprint": "ed-1",
                    "recipient_hash": "rc-1",
                    "window_id": 1,
                    "generation": self.capture_n,
                    "ticket": f"ticket-{self.capture_n}",
                },
            }
        if op == "validate":
            return {"result": "ok"}
        if op == "commit":
            return {"result": self.commit_result}
        if op == "cancel":
            return {"result": "canceled-before-apply"}
        return {"result": "blocked"}

    def close(self):
        pass


def main():
    seq_before = ctypes.windll.user32.GetClipboardSequenceNumber()
    fake = FakeBridgeServer()
    speech21.bridge_server = fake
    speech21.bridge_allowed_origins.clear()
    speech21.bridge_allowed_origins.update(speech21.DEFAULT_BRIDGE_ORIGINS)
    speech21.bridge_broker = BridgeBroker(
        speech21.ledger,
        speech21.store,
        fake,
        allowed_origins=speech21.bridge_allowed_origins,
    )
    orig_finish = speech21.command

    try:
        # 1. Capture on hotkey press binds bridge_target
        tgt = speech21._try_capture_bridge_target()
        assert tgt is not None and tgt.origin == "https://chatgpt.com"
        assert tgt.connection_id == "conn-chrome-1"

        # 2. Cancel clears bridge_target and cancels active ticket
        speech21._cancel_bridge_target()
        assert speech21.bridge_target is None
        assert ("cancel", "conn-chrome-1") in fake.calls

        # 3. Full outside delivery creates uncertain state and quarantines broker
        tgt2 = speech21._try_capture_bridge_target()
        assert tgt2 is not None
        uid = speech21.store.new()
        speech21.store.queue(uid)
        gen = speech21.store.claim(uid)
        speech21.store.commit(uid, gen, "Nova synthetic hotkey test", 10)

        # Stub only command('finish') so we test the real 'outside' routing branch without mic hardware
        def patched_command(cmd):
            if cmd == "finish":
                return {"id": uid, "text": "Nova synthetic hotkey test"}
            return orig_finish(cmd)

        speech21.command = patched_command
        res = patched_command("outside")
        assert res["delivery_state"] == "uncertain", res
        assert res["delivery_reason"] == "submitted-unverified", res
        assert speech21.bridge_broker.is_quarantined is True

        # 4. Second hotkey capture MUST be blocked while quarantined
        assert speech21._try_capture_bridge_target() is None

        # 5. Explicit UI db:delivery-confirm releases quarantine
        ds = orig_finish("db:" + json.dumps({"op": "delivery-status", "id": uid}))
        assert ds["state"] == "uncertain"
        orig_finish("db:" + json.dumps({
            "op": "delivery-confirm",
            "id": uid,
            "request": ds["request"],
            "revision": ds["revision"],
            "acknowledged": True,
        }))
        assert speech21.bridge_broker.is_quarantined is False

        # 6. Next hotkey capture succeeds after explicit confirmation
        tgt3 = speech21._try_capture_bridge_target()
        assert tgt3 is not None and tgt3.ticket == "ticket-3"
        speech21._cancel_bridge_target()
        print("PASS hotkey capture -> outside bridge delivery -> quarantine block -> delivery-confirm release -> next capture")
    finally:
        speech21.command = orig_finish
        speech21.bridge_server = None
        speech21.bridge_broker = None
        speech21.bridge_target = None
        speech21.scheduler.close()
        speech21.engine.close()
        speech21.store.db.close()
        speech21.owner_fence.close()
        speech21.instance_gate.close()
        if PROFILE_DIR.exists() and PROFILE_DIR.name.startswith("hotkey_bridge_test_"):
            shutil.rmtree(PROFILE_DIR, ignore_errors=True)

    seq_after = ctypes.windll.user32.GetClipboardSequenceNumber()
    assert seq_before == seq_after, f"Clipboard modified: {seq_before} -> {seq_after}"
    print(f"PASS clipboard preserved ({seq_before} == {seq_after})")


if __name__ == "__main__":
    main()
