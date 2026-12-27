"""Lightweight local wake-word listener & 3-second silence detector for Phase 2.

- Default OFF: microphone stays completely closed until explicitly enabled.
- Uses pure numpy RMS energy/adaptive noise-floor VAD (~2 MB RAM, <1% CPU).
- Invokes the already-loaded local Whisper Turbo decoder ONLY after speech bursts.
- Hotkey dictation always preempts/suspends wake listening immediately.
"""
from __future__ import annotations

from collections import deque
import queue
import re
import threading
import time
from typing import Callable, Optional

import numpy as np

SAMPLE_RATE = 16000
BLOCK_SAMPLES = 800  # 50 ms at 16 kHz
BLOCK_BYTES = BLOCK_SAMPLES * 2
BLOCK_SEC = BLOCK_SAMPLES / SAMPLE_RATE


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        for j, cb in enumerate(b, 1):
            curr.append(min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = curr
    return prev[-1]


def _tokenize_with_spans(text: str) -> list[tuple[str, int, int]]:
    return [(m.group(0).lower(), m.start(), m.end()) for m in re.finditer(r"[A-Za-z0-9']+", text or "")]


def match_wake_phrase(transcript: str, phrase: str = "Hey Nova") -> tuple[bool, str]:
    """Match configured wake phrase near start of transcript; strip it from remainder.

    Allows edit distance <= 1 on the last word ONLY when a multi-word prefix matches
    exactly (e.g. 'hey noba' matches 'hey nova', while 'hello everyone', 'november',
    and 'normal' never match).
    """
    raw = transcript or ""
    p_tokens = [t[0] for t in _tokenize_with_spans(phrase or "Hey Nova")]
    if not p_tokens:
        return False, raw.strip()
    t_tokens = _tokenize_with_spans(raw)
    if len(t_tokens) < len(p_tokens):
        return False, raw.strip()

    n = len(p_tokens)
    max_start = min(2, len(t_tokens) - n)
    for start in range(max_start + 1):
        window = [tok[0] for tok in t_tokens[start : start + n]]
        if n == 1:
            matched = window[0] == p_tokens[0]
        else:
            prefix_ok = window[:-1] == p_tokens[:-1]
            last_ok = window[-1] == p_tokens[-1] or (
                len(p_tokens[-1]) >= 4 and _levenshtein(window[-1], p_tokens[-1]) <= 1
            )
            matched = prefix_ok and last_ok
        if matched:
            end_idx = t_tokens[start + n - 1][2]
            rem = raw[end_idx:].lstrip(" ,.:;!?-\t\r\n")
            return True, rem.strip()
    return False, raw.strip()


def _pcm_rms(pcm_bytes: bytes) -> float:
    if len(pcm_bytes) < 2:
        return 0.0
    samples = np.frombuffer(pcm_bytes, dtype=np.int16)
    if samples.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(samples.astype(np.float32) ** 2)))


def _speech_threshold(noise_floor: float) -> float:
    """Compute speech RMS threshold cleanly above ambient noise without missing soft speech."""
    return max(120.0, min(750.0, noise_floor * 1.55 + 45.0))


class SilenceDetector:
    """Adaptive RMS silence detector that auto-stops after `silence_sec` continuous silence."""

    def __init__(
        self,
        sample_rate: int = SAMPLE_RATE,
        block_samples: int = BLOCK_SAMPLES,
        silence_sec: float = 3.0,
        max_sec: float = 120.0,
        initial_heard_speech: bool = False,
        initial_noise_floor: float = 65.0,
    ):
        self.sample_rate = sample_rate
        self.block_samples = block_samples
        self.block_sec = block_samples / float(sample_rate)
        self.silence_sec = float(max(2.0, min(10.0, silence_sec)))
        self.max_sec = float(max_sec)
        self.noise_floor = float(max(30.0, min(400.0, initial_noise_floor)))
        self.heard_speech = bool(initial_heard_speech)
        self.speech_run_s = 0.15 if initial_heard_speech else 0.0
        self.silence_s = 0.0
        self.elapsed_s = 0.0

    @property
    def threshold(self) -> float:
        return _speech_threshold(self.noise_floor)

    def feed(self, pcm_bytes: bytes) -> dict:
        if not pcm_bytes:
            return {
                "speech": False,
                "should_stop": False,
                "reason": "",
                "silence_s": self.silence_s,
                "elapsed_s": self.elapsed_s,
            }
        step_s = (len(pcm_bytes) // 2) / float(self.sample_rate)
        self.elapsed_s += step_s
        rms = _pcm_rms(pcm_bytes)
        is_speech = rms >= self.threshold

        if is_speech:
            self.silence_s = 0.0
            self.speech_run_s += step_s
            if self.speech_run_s >= 0.15:
                self.heard_speech = True
        else:
            self.silence_s += step_s
            if not self.heard_speech:
                self.speech_run_s = 0.0
            # Slowly adapt noise floor only during quiet frames.
            self.noise_floor = max(30.0, min(400.0, self.noise_floor * 0.96 + rms * 0.04))

        should_stop = False
        reason = ""
        if self.elapsed_s >= self.max_sec:
            should_stop = True
            reason = "max_duration"
        elif self.heard_speech and self.silence_s >= self.silence_sec:
            should_stop = True
            reason = "silence"
        elif not self.heard_speech and self.silence_s >= self.silence_sec + 1.5:
            should_stop = True
            reason = "silence"

        return {
            "speech": is_speech,
            "should_stop": should_stop,
            "reason": reason,
            "silence_s": self.silence_s,
            "elapsed_s": self.elapsed_s,
        }


class WakeCaptureManager:
    """Manages optional background wake-word listening & hands-free capture."""

    def __init__(
        self,
        device_fn: Callable[[], Optional[int]],
        phrase_fn: Callable[[], str],
        decode_fn: Callable[[bytes], dict],
        on_capture_complete: Callable[[bytes, str, str], None],
        silence_sec: float = 3.0,
        debug_log_fn: Optional[Callable[[dict], None]] = None,
    ):
        self._device_fn = device_fn
        self._phrase_fn = phrase_fn
        self._decode_fn = decode_fn
        self._on_capture_complete = on_capture_complete
        self._debug_log_fn = debug_log_fn

        self._lock = threading.RLock()
        self._enabled = False
        self._suspended = False
        self._silence_sec = float(max(2.0, min(10.0, silence_sec)))
        self._state = "off"  # off | listening | checking | capturing | suspended | error
        self._last_error: Optional[str] = None
        self._cancel_event = threading.Event()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._audio_q: queue.Queue[Optional[bytes]] = queue.Queue(maxsize=200)
        self._stream = None
        self._level = 0
        self._noise_floor = 65.0
        self._last_check_ts = 0.0
        self._capture_elapsed_s = 0.0
        self._capture_silence_s = 0.0
        self._last_capture_ts = 0.0
        self._last_capture_id: Optional[str] = None

    def _log(self, payload: dict):
        fn = self._debug_log_fn
        if fn is None:
            return
        try:
            row = dict(payload)
            row["ts"] = time.time()
            fn(row)
        except Exception:
            pass

    def note_saved_capture(self, record_id: Optional[str]):
        with self._lock:
            self._last_capture_ts = time.time()
            self._last_capture_id = record_id

    def status(self) -> dict:
        with self._lock:
            return {
                "enabled": self._enabled,
                "suspended": self._suspended,
                "state": self._state,
                "phrase": self._phrase_fn() or "Hey Nova",
                "silence_sec": self._silence_sec,
                "level": self._level,
                "noise_floor": round(self._noise_floor, 1),
                "last_check_ts": self._last_check_ts,
                "elapsed_s": round(self._capture_elapsed_s, 1),
                "silence_s": round(self._capture_silence_s, 1),
                "last_error": self._last_error,
                "last_capture_ts": self._last_capture_ts,
                "last_capture_id": self._last_capture_id,
            }

    def enable(self, silence_sec: Optional[float] = None) -> dict:
        with self._lock:
            if silence_sec is not None:
                self._silence_sec = float(max(2.0, min(10.0, silence_sec)))
            self._enabled = True
            self._last_error = None
            if not self._suspended:
                self._start_loop_locked()
        return self.status()

    def disable(self) -> dict:
        with self._lock:
            self._enabled = False
            self._cancel_event.set()
            self._stop_loop_locked()
            self._state = "off"
            self._level = 0
            self._capture_elapsed_s = 0.0
            self._capture_silence_s = 0.0
        return self.status()

    def suspend(self):
        """Immediately release the microphone for hotkey dictation."""
        with self._lock:
            self._suspended = True
            self._cancel_event.set()
            self._stop_loop_locked()
            if self._enabled:
                self._state = "suspended"
            self._level = 0
            self._capture_elapsed_s = 0.0
            self._capture_silence_s = 0.0

    def resume(self):
        """Re-open wake listener after hotkey dictation finishes (if still enabled)."""
        with self._lock:
            self._suspended = False
            if self._enabled:
                self._start_loop_locked()

    def cancel_active(self) -> bool:
        with self._lock:
            if self._state in ("checking", "capturing"):
                self._cancel_event.set()
                return True
            return False

    def _start_loop_locked(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._cancel_event.clear()
        self._drain_queue()
        self._state = "listening"
        self._thread = threading.Thread(target=self._run, name="nova-wake-listener", daemon=True)
        self._thread.start()

    def _stop_loop_locked(self):
        self._stop_event.set()
        self._close_stream()
        try:
            self._audio_q.put_nowait(None)
        except queue.Full:
            pass
        t = self._thread
        self._thread = None
        # Avoid deadlocking if called from the listener thread itself.
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2.0)
        self._drain_queue()

    def _drain_queue(self):
        while True:
            try:
                self._audio_q.get_nowait()
            except queue.Empty:
                break

    def _close_stream(self):
        s = self._stream
        self._stream = None
        if s is not None:
            try:
                s.close()
            except Exception:
                pass

    def _run(self):
        import sounddevice as sd

        def callback(indata, frames, time_info, status):
            chunk = bytes(indata)
            try:
                self._audio_q.put_nowait(chunk)
            except queue.Full:
                try:
                    self._audio_q.get_nowait()
                    self._audio_q.put_nowait(chunk)
                except Exception:
                    pass

        try:
            dev = self._device_fn()
            stream = sd.RawInputStream(
                device=dev,
                channels=1,
                samplerate=SAMPLE_RATE,
                dtype="int16",
                blocksize=BLOCK_SAMPLES,
                callback=callback,
            )
            with self._lock:
                if self._stop_event.is_set() or not self._enabled or self._suspended:
                    stream.close()
                    return
                self._stream = stream
            stream.start()
        except Exception as exc:
            with self._lock:
                self._last_error = f"mic_unavailable:{type(exc).__name__}"
                self._state = "error" if self._enabled else "off"
                self._stream = None
            return

        # Rolling 2.2s pre-buffer for wake-word detection.
        max_blocks = int(2.2 / BLOCK_SEC)
        ring: deque[bytes] = deque(maxlen=max_blocks)
        noise_floor = 65.0
        in_burst = False
        burst_speech_s = 0.0
        burst_pause_s = 0.0
        burst_total_s = 0.0

        try:
            while not self._stop_event.is_set():
                try:
                    chunk = self._audio_q.get(timeout=0.25)
                except queue.Empty:
                    continue
                if chunk is None or self._stop_event.is_set():
                    break

                rms = _pcm_rms(chunk)
                thresh = _speech_threshold(noise_floor)
                with self._lock:
                    self._level = int(min(100, rms / 25.0))
                    self._noise_floor = noise_floor

                ring.append(chunk)
                is_speech = rms >= thresh

                if not in_burst:
                    if is_speech:
                        in_burst = True
                        burst_speech_s = BLOCK_SEC
                        burst_pause_s = 0.0
                        burst_total_s = BLOCK_SEC
                    else:
                        noise_floor = max(30.0, min(400.0, noise_floor * 0.96 + rms * 0.04))
                    continue

                burst_total_s += BLOCK_SEC
                if is_speech:
                    burst_speech_s += BLOCK_SEC
                    burst_pause_s = 0.0
                else:
                    burst_pause_s += BLOCK_SEC

                trigger = (burst_speech_s >= 0.10 and burst_pause_s >= 0.25) or (burst_speech_s >= 1.50)
                if not trigger:
                    if burst_pause_s >= 0.50 and burst_speech_s < 0.10:
                        in_burst = False
                        burst_speech_s = burst_pause_s = burst_total_s = 0.0
                    continue

                # Candidate speech segment — verify wake phrase locally.
                candidate_blocks = list(ring)
                candidate_pcm = b"".join(candidate_blocks)
                in_burst = False
                burst_speech_s = burst_pause_s = burst_total_s = 0.0

                phrase = self._phrase_fn() or "Hey Nova"
                with self._lock:
                    self._state = "checking"
                    self._last_check_ts = time.time()
                decode_err = None
                try:
                    decoded = self._decode_fn(candidate_pcm)
                    transcript = decoded.get("text", "") if isinstance(decoded, dict) else ""
                    with self._lock:
                        self._last_error = None
                except ValueError as exc:
                    # Expected for quiet/short clips ('no signal' / 'invalid audio').
                    transcript = ""
                    decode_err = str(exc)
                except Exception as exc:
                    transcript = ""
                    decode_err = f"{type(exc).__name__}"
                    with self._lock:
                        self._last_error = f"wake_decode:{decode_err}"
                    self._log({"event": "decode_error", "err": decode_err, "rms": round(rms, 1), "thresh": round(thresh, 1)})

                matched, remainder = match_wake_phrase(transcript, phrase)
                self._log({
                    "event": "wake_matched" if matched else "trigger_check",
                    "rms": round(rms, 1),
                    "thresh": round(thresh, 1),
                    "floor": round(noise_floor, 1),
                    "matched": bool(matched),
                    "len": len(candidate_pcm),
                    "err": decode_err,
                })
                if not matched or self._stop_event.is_set() or not self._enabled or self._suspended:
                    with self._lock:
                        if self._enabled and not self._suspended and not self._stop_event.is_set():
                            self._state = "listening"
                    continue

                # Wake phrase matched — capture until silence_sec continuous silence (or cancel/stop).
                self._capture_session(candidate_pcm, remainder, phrase, noise_floor)
                self._log({"event": "capture_done", "matched": True, "floor": round(noise_floor, 1)})
                ring.clear()
                in_burst = False
                burst_speech_s = burst_pause_s = burst_total_s = 0.0
        finally:
            self._close_stream()
            with self._lock:
                self._level = 0
                self._capture_elapsed_s = 0.0
                self._capture_silence_s = 0.0
                if not self._enabled:
                    self._state = "off"
                elif self._suspended:
                    self._state = "suspended"
                elif self._state != "error":
                    self._state = "off"

    def _capture_session(self, pre_pcm: bytes, remainder: str, phrase: str, noise_floor: float):
        with self._lock:
            self._cancel_event.clear()
            self._state = "capturing"
            sil_sec = self._silence_sec
            self._capture_elapsed_s = 0.0
            self._capture_silence_s = 0.0

        detector = SilenceDetector(
            silence_sec=sil_sec,
            initial_heard_speech=bool(remainder.strip()),
            initial_noise_floor=noise_floor,
        )
        chunks = [pre_pcm]
        while not self._stop_event.is_set() and not self._cancel_event.is_set():
            try:
                chunk = self._audio_q.get(timeout=0.2)
            except queue.Empty:
                continue
            if chunk is None:
                break
            chunks.append(chunk)
            rms = _pcm_rms(chunk)
            st = detector.feed(chunk)
            with self._lock:
                self._level = int(min(100, rms / 40.0))
                self._capture_elapsed_s = st["elapsed_s"]
                self._capture_silence_s = st["silence_s"]
            if st["should_stop"]:
                break

        cancelled = self._cancel_event.is_set() or self._stop_event.is_set() or self._suspended
        with self._lock:
            self._capture_elapsed_s = 0.0
            self._capture_silence_s = 0.0
            self._state = "listening" if (self._enabled and not self._suspended and not self._stop_event.is_set()) else (
                "suspended" if self._suspended else "off"
            )

        if not cancelled and chunks:
            full_pcm = b"".join(chunks)
            try:
                self._on_capture_complete(full_pcm, "wake_word", phrase)
            except Exception as exc:
                with self._lock:
                    self._last_error = f"capture_save:{type(exc).__name__}"
