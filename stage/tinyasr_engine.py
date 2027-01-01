"""English TinyASR for Nova dictation.

Loads the Windows cdylib from the placson07/tinyasr fork and recognizes
16 kHz mono PCM in English only (en-ru-uk pack, language code "en").
"""
import array
import ctypes
import gzip
import json
import os
import time
from pathlib import Path

from engine14 import EngineError

PACK = "en-ru-uk"
LANG = "en"
# Shipped with Scribe. The Workspace fork is only a fallback on this PC.
BUNDLED = Path(__file__).resolve().parent / "runtime" / "tinyasr"
FORK = Path(r"C:\Users\Administrator\Workspace\tinyasr")
ROOT = BUNDLED if (BUNDLED / "tinyasr.dll").is_file() else FORK / "target" / "release"
DLL_PATH = ROOT / "tinyasr.dll" if ROOT == BUNDLED else FORK / "target" / "release" / "tinyasr.dll"
_MODEL_ROOT = BUNDLED if (BUNDLED / f"{PACK}.tzf.gz").is_file() else FORK / "models"
ASR_GZ = _MODEL_ROOT / f"{PACK}.tzf.gz"
VAD_GZ = _MODEL_ROOT / "silero_vad.onnx.gz"
CACHE = BUNDLED / "unpacked"


def _gunzip(src, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size >= src.stat().st_size:
        return dest
    tmp = dest.with_suffix(dest.suffix + ".partial")
    with gzip.open(src, "rb") as raw, tmp.open("wb") as out:
        while True:
            block = raw.read(1 << 20)
            if not block:
                break
            out.write(block)
    os.replace(tmp, dest)
    return dest


def _finished_sentence(text):
    """Push-to-talk already ended. TinyASR writes "..." when it thinks the sentence was cut off."""
    cleaned = text.rstrip()
    if cleaned.endswith("..."):
        return cleaned[:-3].rstrip() + "."
    if cleaned.endswith("…"):
        return cleaned[:-1].rstrip() + "."
    return cleaned


def _words_text(words):
    text = ""
    for word in words:
        piece = word.get("text") or ""
        if text and not word.get("join"):
            text += " "
        text += piece
    return text.strip()


class TinyAsr:
    def __init__(self):
        self.mode = "cpu"
        self.threads = max(1, min(4, (os.cpu_count() or 4)))
        self.error = None
        self.reason = "Not prepared yet"
        self._dll = None
        self._models = None
        self._asr_path = None
        self._vad_path = None
        self._live = None
        self._committed = []
        self._partial = []
        self._live_started = 0.0
        self._bias = ""

    def info(self):
        return dict(
            mode=self.mode,
            threads=self.threads,
            pack=PACK,
            lang=LANG,
            error=self.error,
            reason=self.reason,
            ready=self._models is not None,
        )

    def set_mode(self, mode):
        if mode not in ("auto", "cpu", "battery", "gpu"):
            raise ValueError()
        # TinyASR is CPU SIMD only. A GPU preference stays on CPU.
        self.mode = "cpu" if mode == "gpu" else mode
        self.threads = 2 if self.mode == "battery" else max(1, min(4, (os.cpu_count() or 4)))
        if self._models:
            self._dll.tinyasr_set_threads(self._models, self.threads)
        if mode == "gpu":
            self.reason = "TinyASR English runs on CPU. GPU preference kept on CPU."
        elif self.mode == "battery":
            self.reason = "TinyASR English on CPU, battery thread cap."
        else:
            self.reason = "TinyASR English on CPU. Language en, pack en-ru-uk."
        self.error = None

    def prepare(self):
        if self._models:
            return self.info()
        if not DLL_PATH.is_file():
            self.error = "unavailable"
            self.reason = "Speech engine unavailable: tinyasr.dll is not built"
            raise EngineError("unavailable")
        if not ASR_GZ.is_file() or not VAD_GZ.is_file():
            self.error = "unavailable"
            self.reason = "Speech engine unavailable: English model files are missing"
            raise EngineError("unavailable")
        try:
            self._asr_path = _gunzip(ASR_GZ, CACHE / f"{PACK}.tzf")
            self._vad_path = _gunzip(VAD_GZ, CACHE / "silero_vad.onnx")
            if hasattr(os, "add_dll_directory"):
                self._dll_dir = os.add_dll_directory(str(DLL_PATH.parent))
            dll = ctypes.CDLL(str(DLL_PATH))
        except (OSError, gzip.BadGzipFile) as exc:
            self.error = "runtime_failure"
            self.reason = "Speech engine unavailable: " + type(exc).__name__
            raise EngineError("runtime_failure") from exc
        self._bind(dll)
        err = ctypes.create_string_buffer(512)
        models = dll.tinyasr_load_file(
            str(self._asr_path).encode("utf-8"),
            str(self._vad_path).encode("utf-8"),
            err,
            len(err),
        )
        if not models:
            self.error = "runtime_failure"
            self.reason = "Speech engine unavailable: " + (err.value.decode("utf-8", "replace") or "load failed")
            raise EngineError("runtime_failure")
        dll.tinyasr_set_threads(models, self.threads)
        self._dll = dll
        self._models = models
        self.error = None
        if self.mode != "battery":
            self.reason = "TinyASR English on CPU. Language en, pack en-ru-uk."
        return self.info()

    def _bind(self, dll):
        dll.tinyasr_load_file.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t]
        dll.tinyasr_load_file.restype = ctypes.c_void_p
        dll.tinyasr_set_threads.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        dll.tinyasr_set_threads.restype = None
        dll.tinyasr_file_new.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_size_t]
        dll.tinyasr_file_new.restype = ctypes.c_void_p
        dll.tinyasr_file_push.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_float), ctypes.c_size_t]
        dll.tinyasr_file_push.restype = None
        dll.tinyasr_file_finish.argtypes = [ctypes.c_void_p]
        dll.tinyasr_file_finish.restype = None
        dll.tinyasr_file_next.argtypes = [ctypes.c_void_p]
        dll.tinyasr_file_next.restype = ctypes.c_void_p
        dll.tinyasr_file_free.argtypes = [ctypes.c_void_p]
        dll.tinyasr_file_free.restype = None
        dll.tinyasr_session_new.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int,
            ctypes.c_char_p, ctypes.c_size_t,
        ]
        dll.tinyasr_session_new.restype = ctypes.c_void_p
        dll.tinyasr_session_push.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_float), ctypes.c_size_t]
        dll.tinyasr_session_push.restype = ctypes.c_void_p
        dll.tinyasr_session_finish.argtypes = [ctypes.c_void_p]
        dll.tinyasr_session_finish.restype = ctypes.c_void_p
        dll.tinyasr_session_free.argtypes = [ctypes.c_void_p]
        dll.tinyasr_session_free.restype = None
        dll.tinyasr_session_set_context.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_float,
        ]
        dll.tinyasr_session_set_context.restype = None
        dll.tinyasr_file_set_context.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_float,
        ]
        dll.tinyasr_file_set_context.restype = None
        dll.tinyasr_free.argtypes = [ctypes.c_void_p]
        dll.tinyasr_free.restype = None

    def live_active(self):
        return self._live is not None

    def live_text(self):
        return _words_text(self._committed + self._partial)

    def _apply_live(self, raw):
        if not raw:
            return
        payload = ctypes.cast(raw, ctypes.c_char_p).value
        if not payload:
            return
        for event in json.loads(payload.decode("utf-8")):
            kind = event.get("type")
            if kind == "commit":
                self._committed.extend(event.get("words") or [])
            elif kind == "replace":
                self._committed = list(event.get("words") or [])
                self._partial = []
            elif kind == "partial":
                self._partial = list(event.get("open") or []) + list(event.get("tail") or [])

    def set_bias(self, text):
        """Dictionary text. TinyASR gives these words priority on the next words it hears."""
        self._bias = text or ""
        self._apply_bias_live()

    def _apply_bias_live(self):
        if not self._dll or not self._live:
            return
        title = self._bias.encode("utf-8") if self._bias else None
        self._dll.tinyasr_session_set_context(self._live, title, None, None, 0)

    def _apply_bias_file(self, handle):
        if not self._dll or not handle or not self._bias:
            return
        self._dll.tinyasr_file_set_context(handle, self._bias.encode("utf-8"), None, None, 0)

    def begin_live(self):
        """Start a streaming session. Live words stay greedy. The final pass uses beam 4, the library default."""
        self.prepare()
        self.end_live()
        err = ctypes.create_string_buffer(512)
        handle = self._dll.tinyasr_session_new(self._models, LANG.encode("ascii"), None, 4, 0, err, len(err))
        if not handle:
            self.error = "runtime_failure"
            self.reason = "Speech engine unavailable: " + (err.value.decode("utf-8", "replace") or "session")
            raise EngineError("runtime_failure")
        self._live = handle
        self._committed = []
        self._partial = []
        self._live_started = time.perf_counter()
        self._apply_bias_live()
        return self.live_text()

    def push_live(self, pcm_bytes):
        if not self._live or not pcm_bytes:
            return self.live_text()
        if len(pcm_bytes) % 2:
            pcm_bytes = pcm_bytes[:-1]
        pcm = array.array("h")
        pcm.frombytes(pcm_bytes)
        if not pcm:
            return self.live_text()
        samples = array.array("f", (sample / 32768.0 for sample in pcm))
        pointer = (ctypes.c_float * len(samples)).from_buffer(samples)
        self._apply_live(self._dll.tinyasr_session_push(self._live, pointer, len(samples)))
        return self.live_text()

    def finish_live(self):
        if not self._live:
            return None
        self._apply_live(self._dll.tinyasr_session_finish(self._live))
        text = _finished_sentence(self.live_text())
        elapsed = round((time.perf_counter() - self._live_started) * 1000)
        self.end_live()
        if not text:
            return None
        return dict(
            text=text,
            inference=elapsed,
            seconds=0,
            model="tinyasr",
            engine=dict(
                model="tinyasr",
                backend="cpu",
                name="TinyASR English",
                id=None,
                threads=self.threads,
                pack=PACK,
            ),
            engine_reason=self.reason,
        )

    def end_live(self):
        if self._dll and self._live:
            self._dll.tinyasr_session_free(self._live)
        self._live = None
        self._partial = []

    def close(self):
        self.end_live()
        if self._dll and self._models:
            self._dll.tinyasr_free(self._models)
        self._models = None

    def decode(self, data, prepared=False):
        if len(data) < 6400 or len(data) % 2:
            raise ValueError("invalid audio")
        pcm = array.array("h")
        pcm.frombytes(data)
        if max(map(abs, pcm)) < 120:
            raise ValueError("no signal")
        if not prepared:
            self.prepare()
        elif not self._models:
            raise EngineError("unavailable")
        samples = array.array("f", (sample / 32768.0 for sample in pcm))
        err = ctypes.create_string_buffer(512)
        started = time.perf_counter()
        handle = self._dll.tinyasr_file_new(self._models, LANG.encode("ascii"), 8, err, len(err))
        if not handle:
            self.error = "runtime_failure"
            self.reason = "Speech processing failed: " + (err.value.decode("utf-8", "replace") or "session")
            raise EngineError("runtime_failure")
        try:
            self._apply_bias_file(handle)
            pointer = (ctypes.c_float * len(samples)).from_buffer(samples)
            self._dll.tinyasr_file_push(handle, pointer, len(samples))
            self._dll.tinyasr_file_finish(handle)
            pieces = []
            while True:
                raw = self._dll.tinyasr_file_next(handle)
                if not raw:
                    break
                chunk = ctypes.cast(raw, ctypes.c_char_p).value
                words = json.loads(chunk.decode("utf-8"))
                piece = _words_text(words)
                if piece:
                    pieces.append(piece)
        finally:
            self._dll.tinyasr_file_free(handle)
        text = _finished_sentence(" ".join(pieces).strip())
        elapsed = round((time.perf_counter() - started) * 1000)
        if not text:
            raise EngineError("no_text")
        return dict(
            text=text,
            inference=elapsed,
            seconds=round(len(data) / 32000, 2),
            model="tinyasr",
            engine=dict(
                model="tinyasr",
                backend="cpu",
                name="TinyASR English",
                id=None,
                threads=self.threads,
                pack=PACK,
            ),
            engine_reason=self.reason,
        )
