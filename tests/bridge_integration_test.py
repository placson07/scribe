"""Comprehensive end-to-end tests for the authenticated named pipe server,
compiled Rust nova-native-host.exe, BridgeBroker, SQLite ledger, receiver fencing,
and desktop adapter fail-closed policies.

Uses synthetic text only and an isolated temp directory. Never installs registry keys
or browser extensions, and never touches Nova 1.9.1 or any user profile.
"""
import ctypes
import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(r"C:\Users\Administrator\Workspace\nova-cross-app-dev")
sys.path.insert(0, str(ROOT / "stage"))
sys.path.insert(0, str(ROOT / "bridge"))
sys.path.insert(0, str(ROOT / "stage" / "desktop_adapters"))

from nova_delivery import DeliveryStore
from bridge_broker import BridgeBroker, BridgeTarget
from pipe_server import BridgePipeServer, MAX_FRAME_LEN, _create_logon_sid_sd, get_self_identity
from desktop_policy import resolve_desktop_policy

HOST_EXE = ROOT / "bridge" / "native-host" / "target" / "release" / "nova-native-host.exe"
TEST_EXT_ID = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"


def write_native_msg(pipe, obj):
    body = json.dumps(obj).encode("utf-8")
    pipe.write(struct.pack("<I", len(body)) + body)
    pipe.flush()


def read_native_msg(pipe):
    hdr = pipe.read(4)
    if not hdr or len(hdr) < 4:
        return None
    (n,) = struct.unpack("<I", hdr)
    body = pipe.read(n)
    return json.loads(body.decode("utf-8"))


def make_target(conn_id="conn1", ext_id=TEST_EXT_ID, origin="https://chatgpt.com",
                policy="ai_chatgpt", ticket=None, ttl=10.0):
    return BridgeTarget(
        connection_id=conn_id,
        extension_id=ext_id,
        origin=origin,
        app_policy=policy,
        tab_id=1,
        frame_id=0,
        document_id="doc-abc",
        editor_fingerprint="ed-1234-10",
        recipient_hash="rc-5678-12",
        window_id=1,
        generation=1,
        ticket=ticket or os.urandom(8).hex(),
        deadline=time.time() + ttl,
    )


def pending_record(store, text="synthetic bridge text"):
    uid = store.new()
    store.queue(uid)
    gen = store.claim(uid)
    store.commit(uid, gen, text, 10)
    return uid


def test_desktop_policies():
    assert resolve_desktop_policy("notepad.exe", False)["supported"] is True
    assert resolve_desktop_policy("notepad.exe", True)["mode"] == "blocked_elevated"
    assert resolve_desktop_policy("notepad.exe", None)["mode"] == "blocked_elevated"
    assert resolve_desktop_policy("ms-teams.exe", False)["supported"] is False
    assert resolve_desktop_policy("olk.exe", False)["supported"] is False
    assert resolve_desktop_policy("outlook.exe", False)["supported"] is False
    assert resolve_desktop_policy("unknown.exe", False)["supported"] is False
    print("PASS desktop fail-closed policies")


def test_pipe_auth_and_native_host():
    assert HOST_EXE.exists(), "nova-native-host.exe missing"
    with tempfile.TemporaryDirectory(prefix="nova-bridge-auth-") as td:
        profile = Path(td)
        events = []
        server = BridgePipeServer(
            profile_dir=profile,
            allowed_host_exe=HOST_EXE,
            pinned_extension_id=TEST_EXT_ID,
            allow_test_browser=True,
            server_exe_pin=Path(sys.executable).resolve(),
        )
        server.start()
        try:
            # 1. Duplicate first-instance pipe creation MUST fail
            dup = BridgePipeServer(
                profile_dir=profile,
                allowed_host_exe=HOST_EXE,
                pinned_extension_id=TEST_EXT_ID,
                pipe_name=server.pipe_name,
            )
            try:
                dup._create_pipe()
                raise AssertionError("Duplicate pipe instance should have been rejected")
            except OSError:
                pass

            # 2. Wrong executable (direct Python connect) MUST be rejected by server
            raw = open(server.full_pipe_name, "r+b", buffering=0)
            try:
                write_native_msg(raw, {
                    "type": "hello", "protocol": 1, "token": server.token,
                    "extension_id": TEST_EXT_ID, "browser_exe": "chrome.exe", "browser_pid": os.getpid(),
                })
                # Server disconnects immediately without sending hello_ok
                ans = read_native_msg(raw)
                assert ans is None, f"Expected disconnect for wrong peer exe, got {ans}"
            except OSError:
                pass
            finally:
                raw.close()
            time.sleep(0.1)
            assert not server.is_connected()
            assert server.last_reject_reason and "peer_exe_mismatch" in server.last_reject_reason

            # 3. Real Rust nova-native-host.exe with WRONG extension ID MUST exit non-zero (code 22)
            env_bad_ext = dict(os.environ)
            env_bad_ext["NOVA_BRIDGE_TEST_MODE"] = "1"
            env_bad_ext["NOVA_BRIDGE_PROFILE_DIR"] = str(profile)
            bad = subprocess.run(
                [str(HOST_EXE), "chrome-extension://bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb/"],
                env=env_bad_ext, input=b"", capture_output=True, timeout=5,
            )
            assert bad.returncode == 22, f"Expected exit 22 for mismatched extension ID, got {bad.returncode}"

            # 4. Real Rust nova-native-host.exe without test mode MUST reject non-browser parent (code 12)
            env_prod = dict(os.environ)
            env_prod.pop("NOVA_BRIDGE_TEST_MODE", None)
            env_prod["NOVA_BRIDGE_PROFILE_DIR"] = str(profile)
            bad_parent = subprocess.run(
                [str(HOST_EXE), f"chrome-extension://{TEST_EXT_ID}/"],
                env=env_prod, input=b"", capture_output=True, timeout=5,
            )
            assert bad_parent.returncode == 12, f"Expected exit 12 for non-browser parent, got {bad_parent.returncode}"

            # 5. Real Rust nova-native-host.exe valid end-to-end authenticated connection + RPC round-trip
            env_ok = dict(os.environ)
            env_ok["NOVA_BRIDGE_TEST_MODE"] = "1"
            env_ok["NOVA_BRIDGE_PROFILE_DIR"] = str(profile)
            proc = subprocess.Popen(
                [str(HOST_EXE), f"chrome-extension://{TEST_EXT_ID}/"],
                env=env_ok, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
            try:
                assert server.wait_connected(timeout=4.0), f"Server did not accept valid host: {server.last_reject_reason}"
                assert server.connection_info["extension_id"] == TEST_EXT_ID
                assert server.connection_info["host_pid"] == proc.pid

                # Echo responder simulating extension service worker (skip unsolicited bridge_ready event)
                def next_rpc(pipe):
                    while True:
                        m = read_native_msg(pipe)
                        if m is None or m.get("type") != "bridge_ready":
                            return m

                def responder():
                    msg = next_rpc(proc.stdout)
                    assert msg["op"] == "validate"
                    write_native_msg(proc.stdin, {"id": msg["id"], "result": "ok"})
                    msg2 = next_rpc(proc.stdout)
                    assert msg2["op"] == "commit"
                    write_native_msg(proc.stdin, {"id": msg2["id"], "result": "submitted-unverified"})

                t = threading.Thread(target=responder, daemon=True)
                t.start()
                r1 = server.rpc("validate", {"target": {"ticket": "t1"}}, timeout=2.0)
                assert r1["result"] == "ok"
                r2 = server.rpc("commit", {"target": {"ticket": "t1"}, "text": "hello"}, timeout=2.0)
                assert r2["result"] == "submitted-unverified"
                t.join(timeout=2.0)

                # Oversized frame rejected cleanly
                try:
                    proc.stdin.write(struct.pack("<I", MAX_FRAME_LEN + 10))
                    proc.stdin.flush()
                except OSError:
                    pass
                proc.wait(timeout=3.0)
                assert proc.returncode == 0
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
        finally:
            server.close()
        assert not (profile / "bridge.session.json").exists(), "session file not cleaned up on close"
    print("PASS named-pipe ACL, first-instance collision, peer exe pin, extension ID check, non-browser parent block, and Rust host RPC round-trip")


def test_broker_fencing_and_quarantine():
    seq_before = ctypes.windll.user32.GetClipboardSequenceNumber()
    with tempfile.TemporaryDirectory(prefix="nova-broker-fence-") as td:
        with DeliveryStore(td) as owner:
            # A. Receiver proves canceled-before-apply -> blocked, quarantine NOT engaged, record editable
            class CancelBeforeApplyTransport:
                def __init__(self): self.calls = []
                def rpc(self, op, payload, timeout=2.0):
                    self.calls.append(op)
                    if op == "validate": return {"result": "ok"}
                    if op == "commit": return {"result": "canceled-before-apply", "reason": "dom_mutated"}
                    return {"result": "blocked"}

            t1 = CancelBeforeApplyTransport()
            broker = BridgeBroker(owner.ledger, owner.store, t1, allowed_origins={"https://chatgpt.com"})
            uid1 = pending_record(owner.store, "synthetic fenced text")
            res1 = broker.deliver(make_target(ticket="fence-cancel-1"), uid1, "synthetic fenced text")
            assert res1["state"] == "blocked"
            assert not broker.is_quarantined
            assert owner.store.status(uid1)["state"] == "held"

            # B. Receiver returns submitted-unverified -> uncertain, quarantined, duplicate blocked
            class UnverifiedTransport:
                def __init__(self): self.commits = 0
                def rpc(self, op, payload, timeout=2.0):
                    if op == "validate": return {"result": "ok"}
                    if op == "commit":
                        self.commits += 1
                        return {"result": "submitted-unverified"}
                    return {"result": "uncertain"}

            t2 = UnverifiedTransport()
            broker2 = BridgeBroker(owner.ledger, owner.store, t2, allowed_origins={"https://chatgpt.com"})
            uid2 = pending_record(owner.store, "synthetic applied text")
            res2 = broker2.deliver(make_target(ticket="fence-apply-1"), uid2, "synthetic applied text")
            assert res2["state"] == "uncertain"
            assert broker2.is_quarantined
            assert t2.commits == 1
            # Duplicate attempt blocked while quarantined
            res_dup = broker2.deliver(make_target(ticket="fence-apply-2"), uid2, "synthetic applied text")
            assert res_dup["state"] == "blocked" and res_dup["reason"] == "connection_quarantined"
            assert t2.commits == 1
            # Release blocked for WRONG request ID (even if another record is confirmed/blocked)
            assert not broker2.release_quarantine_after_resolution("some-other-completed-request")
            # Release blocked before user resolution
            assert not broker2.release_quarantine_after_resolution(res2["request_id"])
            # Explicit user confirmation releases quarantine cleanly
            rev = owner.store.db.execute("SELECT rev FROM records WHERE id=?", (uid2,)).fetchone()[0]
            assert owner.ledger.resolve_uncertain(res2["request_id"], rev, "delivered")
            assert broker2.release_quarantine_after_resolution(res2["request_id"])
            assert not broker2.is_quarantined

            # C. Disallowed origin rejected before ledger claim
            uid3 = pending_record(owner.store, "synthetic blocked origin")
            res3 = broker2.deliver(make_target(origin="https://evil.example", ticket="bad-orig-1"), uid3, "synthetic blocked origin")
            assert res3["state"] == "blocked" and res3["reason"] == "invalid_or_disallowed_target"

            # D. Timeout on commit treated as uncertain & quarantined
            class TimeoutTransport:
                def rpc(self, op, payload, timeout=2.0):
                    if op == "validate": return {"result": "ok"}
                    return {"error": "timeout"}

            broker3 = BridgeBroker(owner.ledger, owner.store, TimeoutTransport(), allowed_origins={"https://mail.google.com"})
            uid4 = pending_record(owner.store, "synthetic timeout text")
            res4 = broker3.deliver(make_target(origin="https://mail.google.com", policy="gmail", ticket="to-1"), uid4, "synthetic timeout text")
            assert res4["state"] == "uncertain" and broker3.is_quarantined

            # E. Revoking origin blocks delivery immediately
            broker.revoke_origin("https://chatgpt.com")
            res5 = broker.deliver(make_target(ticket="revoked-1"), uid1, "synthetic fenced text")
            assert res5["state"] == "blocked"

    seq_after = ctypes.windll.user32.GetClipboardSequenceNumber()
    assert seq_before == seq_after, f"Clipboard modified: {seq_before} -> {seq_after}"
    print(f"PASS broker receiver fencing, quarantine lifecycle, origin revocation, timeout handling, clipboard preserved ({seq_before} == {seq_after})")


def test_real_native_host_with_broker_and_ledger():
    """Full vertical slice: Python BridgeBroker -> PipeServer -> Rust nova-native-host.exe -> simulated extension."""
    with tempfile.TemporaryDirectory(prefix="nova-e2e-slice-") as td:
        profile = Path(td)
        with DeliveryStore(profile) as owner:
            server = BridgePipeServer(
                profile_dir=profile,
                allowed_host_exe=HOST_EXE,
                pinned_extension_id=TEST_EXT_ID,
                allow_test_browser=True,
                server_exe_pin=Path(sys.executable).resolve(),
            )
            server.start()
            env = dict(os.environ)
            env["NOVA_BRIDGE_TEST_MODE"] = "1"
            env["NOVA_BRIDGE_PROFILE_DIR"] = str(profile)
            proc = subprocess.Popen(
                [str(HOST_EXE), f"chrome-extension://{TEST_EXT_ID}/"],
                env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            )
            try:
                assert server.wait_connected(timeout=4.0)
                broker = BridgeBroker(owner.ledger, owner.store, server, allowed_origins={"https://teams.microsoft.com"})
                uid = pending_record(owner.store, "synthetic teams e2e")
                received = []

                def fake_ext():
                    while True:
                        msg = read_native_msg(proc.stdout)
                        if not msg:
                            break
                        if msg.get("type") == "bridge_ready":
                            continue
                        op = msg.get("op")
                        if op == "validate":
                            write_native_msg(proc.stdin, {"id": msg["id"], "result": "ok"})
                        elif op == "commit":
                            received.append(msg["text"])
                            write_native_msg(proc.stdin, {"id": msg["id"], "result": "submitted-unverified"})
                            break

                th = threading.Thread(target=fake_ext, daemon=True)
                th.start()
                tgt = make_target(
                    conn_id=server.connection_info["connection_id"],
                    origin="https://teams.microsoft.com",
                    policy="teams_web",
                    ticket="e2e-teams-1",
                )
                out = broker.deliver(tgt, uid, "synthetic teams e2e")
                th.join(timeout=3.0)
                assert out["state"] == "uncertain"
                assert received == ["synthetic teams e2e"]
                assert owner.ledger.status(out["request_id"]) == "uncertain"
                assert broker.is_quarantined
            finally:
                proc.stdin.close()
                proc.wait(timeout=3.0)
                server.close()
    print("PASS full vertical slice: Broker + Ledger + PipeServer + Rust native host + simulated extension")


def test_multi_client_concurrent_hosts():
    """Verify two simultaneous native-host processes connect and route without cross-talk."""
    with tempfile.TemporaryDirectory(prefix="nova-multi-client-") as td:
        profile = Path(td)
        server = BridgePipeServer(
            profile_dir=profile,
            allowed_host_exe=HOST_EXE,
            pinned_extension_id=TEST_EXT_ID,
            allow_test_browser=True,
            server_exe_pin=Path(sys.executable).resolve(),
        )
        server.start()
        env = dict(os.environ)
        env["NOVA_BRIDGE_TEST_MODE"] = "1"
        env["NOVA_BRIDGE_PROFILE_DIR"] = str(profile)
        p1 = subprocess.Popen([str(HOST_EXE), f"chrome-extension://{TEST_EXT_ID}/"], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        p2 = subprocess.Popen([str(HOST_EXE), f"chrome-extension://{TEST_EXT_ID}/"], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 4.0
            while time.monotonic() < deadline and len(server._sessions) < 2:
                time.sleep(0.05)
            assert len(server._sessions) == 2, f"Expected 2 concurrent sessions, got {len(server._sessions)}"
            cids = list(server._sessions.keys())
            assert cids[0] != cids[1]

            def echo_tag(proc, tag):
                while True:
                    msg = read_native_msg(proc.stdout)
                    if msg is None:
                        return
                    if msg.get("type") == "bridge_ready":
                        continue
                    write_native_msg(proc.stdin, {"id": msg["id"], "result": tag})
                    return

            t1 = threading.Thread(target=echo_tag, args=(p1, "from-host-1"), daemon=True)
            t2 = threading.Thread(target=echo_tag, args=(p2, "from-host-2"), daemon=True)
            t1.start(); t2.start()

            pid_to_cid = {s.connection_info["host_pid"]: cid for cid, s in server._sessions.items()}
            r1 = server.rpc("ping", {}, timeout=2.0, connection_id=pid_to_cid[p1.pid])
            r2 = server.rpc("ping", {}, timeout=2.0, connection_id=pid_to_cid[p2.pid])
            t1.join(timeout=2.0); t2.join(timeout=2.0)
            assert r1["result"] == "from-host-1", f"Cross-talk on p1: {r1}"
            assert r2["result"] == "from-host-2", f"Cross-talk on p2: {r2}"

            # Unknown connection_id fails closed
            rbad = server.rpc("ping", {}, timeout=1.0, connection_id="nonexistent")
            assert rbad.get("error") == "connection_not_found"
        finally:
            for p in (p1, p2):
                try: p.stdin.close()
                except Exception: pass
                try: p.wait(timeout=3.0)
                except Exception: p.kill(); p.wait()
            server.close()
    print("PASS multi-browser concurrent native-host connections and isolated RPC routing")


if __name__ == "__main__":
    test_desktop_policies()
    test_pipe_auth_and_native_host()
    test_broker_fencing_and_quarantine()
    test_real_native_host_with_broker_and_ledger()
    test_multi_client_concurrent_hosts()
