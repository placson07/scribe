"""Phase 2 verification: wake-word matching, 3s silence auto-stop, EN/TL/Taglish capture classifier,
SQLite sweep survival (days=0, PRAGMA user_version=1), and real Whisper Turbo GPU IPC test.

Never prints or logs private transcript text from Nova voice set.zip.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import wave
import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(r"C:\Users\Administrator\Workspace\nova-cross-app-dev")
STAGE = ROOT / "stage"
sys.path.insert(0, str(STAGE))

from capture_store import CaptureStore, extract_capture_metadata, new_capture_record
from storage18 import Store
from wake_capture import BLOCK_SAMPLES, SAMPLE_RATE, SilenceDetector, match_wake_phrase

PYTHON = Path(r"C:\Users\Administrator\Documents\Codex\2026-12-19\wja\work\bench\Scripts\python.exe")


def _tone_block(amp: int = 1200) -> bytes:
    t = np.arange(BLOCK_SAMPLES, dtype=np.float32) / SAMPLE_RATE
    sig = (amp * np.sin(2.0 * np.pi * 440.0 * t)).astype(np.int16)
    return sig.tobytes()


def _silence_block(amp: int = 10) -> bytes:
    return np.full(BLOCK_SAMPLES, amp, dtype=np.int16).tobytes()


def test_wake_phrase_matching():
    # Positive matches + stripping
    assert match_wake_phrase("Hey Nova, remind me to email Alex tomorrow.", "Hey Nova") == (
        True,
        "remind me to email Alex tomorrow.",
    )
    assert match_wake_phrase("hey noba check the OIPA DSR", "Hey Nova") == (True, "check the OIPA DSR")
    assert match_wake_phrase("Uh hey nova! What if we simplify the UI?", "Hey Nova") == (
        True,
        "What if we simplify the UI?",
    )
    assert match_wake_phrase("Hey Nova", "Hey Nova") == (True, "")

    # False-positive rejections
    for negative in (
        "hello everyone let us start",
        "november release looks solid",
        "normal processing took two seconds",
        "hey there how are you",
        "this is a long conversation mentioning nova way too late in the sentence",
    ):
        matched, _ = match_wake_phrase(negative, "Hey Nova")
        assert not matched, f"False positive on: {negative!r}"
    print("PASS wake-phrase matching & false-positive rejection")


def test_silence_detector_3s():
    det = SilenceDetector(silence_sec=3.0)
    # 0.5s speech (10 blocks * 50ms)
    for _ in range(10):
        st = det.feed(_tone_block(1500))
        assert not st["should_stop"]
    assert det.heard_speech

    # 1.5s mid-sentence pause (30 blocks) -> MUST NOT stop
    for _ in range(30):
        st = det.feed(_silence_block(10))
        assert not st["should_stop"], f"Stopped too early at {st}"

    # 0.5s more speech -> resets silence timer
    for _ in range(10):
        st = det.feed(_tone_block(1500))
        assert not st["should_stop"]
    assert det.silence_s == 0.0

    # 3.0s continuous silence (60 blocks) -> MUST stop on silence at ~3.0s
    stopped = None
    for _ in range(65):
        st = det.feed(_silence_block(10))
        if st["should_stop"]:
            stopped = st
            break
    assert stopped is not None and stopped["reason"] == "silence", stopped
    assert 2.95 <= stopped["silence_s"] <= 3.10, stopped

    # Max duration cap
    det_cap = SilenceDetector(silence_sec=3.0, max_sec=1.0)
    cap_stopped = None
    for _ in range(25):
        st = det_cap.feed(_tone_block(1500))
        if st["should_stop"]:
            cap_stopped = st
            break
    assert cap_stopped is not None and cap_stopped["reason"] == "max_duration", cap_stopped
    print("PASS SilenceDetector 3.0s auto-stop & 1.5s pause survival")


def test_classifier_en_tl_taglish():
    m1 = extract_capture_metadata("Remind me to check the OIPA DSR tomorrow at 9 am")
    assert m1["intent"] == "reminder" and not m1["needs_review"]
    assert "oipa" in m1["tags"] and "dsr" in m1["tags"]
    assert any("tomorrow" in d.lower() for d in m1["deadlines"])

    m2 = extract_capture_metadata("Need to follow up with Alex about CMS Jira ticket next Monday")
    assert m2["intent"] == "task" and not m2["needs_review"]
    assert "cms" in m2["tags"] and "jira" in m2["tags"]
    assert m2["followups"], m2

    # Uncertainty / Taglish MUST route to inbox (needs_review=True)
    m3 = extract_capture_metadata("Maybe send the email tomorrow if approved, baka next week na")
    assert m3["intent"] == "inbox" and m3["needs_review"] and m3["has_uncertainty"], m3

    # Negation (Tagalog) MUST route to inbox (needs_review=True)
    m4 = extract_capture_metadata("Hindi ko pa kailangan i-send ang Origami DSR bukas")
    assert m4["intent"] == "inbox" and m4["needs_review"] and m4["has_negation"], m4

    # Reminder phrase "don't forget" / "wag kalimutan" is still a reminder
    m5 = extract_capture_metadata("Don't forget the meeting with Maxicare today")
    assert m5["intent"] == "reminder" and not m5["needs_review"] and "maxicare" in m5["tags"], m5

    # Idea
    m6 = extract_capture_metadata("Idea: what if Nova shows a subtle badge for pending notes?")
    assert m6["intent"] == "idea" and "nova" in m6["tags"], m6
    print("PASS EN/TL/Taglish capture classifier (uncertainty & negation safe)")


def test_sqlite_sweep_survival():
    with tempfile.TemporaryDirectory(prefix="nova-p2-db-") as td:
        store = Store(td)
        try:
            cstore = CaptureStore(store.db)
            assert store.db.execute("PRAGMA user_version").fetchone()[0] == 1
            assert store.days() == 0  # default dictation history off

            # Dictation with days=0 gets swept when done
            d_uid = store.new()
            store.queue(d_uid)
            g = store.claim(d_uid)
            store.commit(d_uid, g, "temporary dictation", 100)
            store.ack(d_uid)

            # Capture survives store.sweep() with days=0
            item = cstore.save_text_capture(
                store,
                "check the OIPA report tomorrow",
                source="wake_word",
                raw_text="Hey Nova, check the OIPA report tomorrow",
            )
            store.sweep()
            assert store.db.execute("SELECT COUNT(*) FROM records WHERE kind='dictation'").fetchone()[0] == 0
            got = cstore.get_capture(store, item["id"])
            assert got is not None and got["intent"] == "task", got
            assert any(v["source"] == "Original" and "Hey Nova" in v["body"] for v in got["versions"])

            # Edit creates Manual v3 without destroying Original v1
            upd = cstore.update_capture(store, item["id"], title="Check OIPA", intent="note", status="done", text="Edited note body")
            assert upd["title"] == "Check OIPA" and upd["intent"] == "note" and upd["status"] == "done"
            assert any(v["source"] == "Original" for v in upd["versions"])
            assert any(v["source"] == "Manual" and v["body"] == "Edited note body" for v in upd["versions"])
            assert cstore.delete_capture(store, item["id"]) is True
            assert cstore.get_capture(store, item["id"]) is None
        finally:
            store.db.close()
    print("PASS SQLite capture survival (days=0 sweep, user_version=1, v1 Original preserved)")


def test_real_worker_ipc_and_gpu_audio():
    profile_name = f"phase2_test_{os.getpid()}"
    profile_dir = STAGE / "profiles" / profile_name
    env = dict(os.environ)
    env["NOVA_STAGE_PROFILE"] = profile_name
    env["NOVA_TEST"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    proc = subprocess.Popen(
        [str(PYTHON), "-B", str(STAGE / "speech21.py")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=env,
    )

    def send(cmd: str) -> dict:
        proc.stdin.write(cmd + "\n")
        proc.stdin.flush()
        line = proc.stdout.readline()
        if not line:
            raise RuntimeError("Worker exited early: " + proc.stderr.read())
        return json.loads(line)

    try:
        # 1. Default wake state MUST be off
        st = send('capture:{"op":"status"}')
        assert st["enabled"] is False and st["state"] == "off", st

        # 2. Save, list, read, update, delete via IPC
        saved = send('capture:{"op":"save-text","text":"Hey Nova, maybe follow up on CMS ticket tomorrow","source":"wake_word"}')
        assert saved["intent"] == "inbox" and saved["needs_review"] is True, saved
        listed = send('capture:{"op":"list","intent":"inbox"}')
        assert any(r["id"] == saved["id"] for r in listed["rows"])
        read_item = send(f'capture:{json.dumps({"op":"read","id":saved["id"]})}')
        assert read_item["id"] == saved["id"] and len(read_item["versions"]) >= 2
        upd = send(f'capture:{json.dumps({"op":"update","id":saved["id"],"intent":"task","status":"done"})}')
        assert upd["intent"] == "task" and upd["status"] == "done" and upd["needs_review"] is False
        deleted = send(f'capture:{json.dumps({"op":"delete","id":saved["id"]})}')
        assert deleted["deleted"] is True

        # 3. Verify real Whisper Turbo GPU decode + SilenceDetector 3s stop on saved clip (no transcript printed!)
        zip_path = Path.home() / "Documents" / "Nova voice set.zip"
        with zipfile.ZipFile(zip_path) as z:
            with wave.open(io.BytesIO(z.read("0.wav"))) as w:
                clip_pcm = w.readframes(w.getnframes())
        # Feed clip audio + 3.2s silence through SilenceDetector
        det = SilenceDetector(silence_sec=3.0)
        stopped_on_silence = False
        for i in range(0, len(clip_pcm), BLOCK_SAMPLES * 2):
            det.feed(clip_pcm[i : i + BLOCK_SAMPLES * 2])
        for _ in range(70):
            s = det.feed(_silence_block(10))
            if s["should_stop"] and s["reason"] == "silence":
                stopped_on_silence = True
                break
        assert stopped_on_silence, "SilenceDetector failed to stop after saved clip + trailing silence"

        # Real GPU Whisper Turbo call via worker 'clip:0' (asserts non-empty, logs metadata only)
        res = send("clip:0")
        assert res.get("words", 0) > 0 and isinstance(res.get("text"), str) and len(res["text"].strip()) > 0
        print(f"PASS worker IPC + real GPU Whisper Turbo clip check (edits={res.get('edits')}/{res.get('words')}, trailing 3s stop=True)")
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
            proc.wait()
        if profile_dir.exists():
            shutil.rmtree(profile_dir, ignore_errors=True)


if __name__ == "__main__":
    test_wake_phrase_matching()
    test_silence_detector_3s()
    test_classifier_en_tl_taglish()
    test_sqlite_sweep_survival()
    test_real_worker_ipc_and_gpu_audio()
