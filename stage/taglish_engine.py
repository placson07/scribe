"""Taglish dictation. One model beside TinyASR: Whisper large-v3.

It can mix English and Tagalog in one sentence. The Filipino-only packs are not used.
"""
import array
import hashlib
import time
from contextlib import ExitStack
from pathlib import Path

PATH = Path(r"C:\Users\Administrator\Documents\Codex\2026-12-19\wja\outputs\Nova\models\whisper-large-v3-Q8_0.gguf")
DIGEST = "2fa1a5f179f8a511a53e2108db270aa4af3ce08cd976af4180e2854666bb4ba3"
# Turbo is the smaller Taglish candidate. It is not downloaded or switched in automatically.
TURBO_NOTE = "Whisper large v3 turbo is 845 MB and still mixes English and Tagalog. Large v3 is 1.6 GB."


def offer():
    """Tell the user Taglish is optional. Do not download the weights."""
    present = PATH.is_file()
    if present:
        message = "Use Taglish? It loads Whisper large v3, about 1.6 GB, from this PC. " + TURBO_NOTE
    else:
        message = "Taglish is not included. Whisper large v3 is 1.6 GB and is not on this PC. " + TURBO_NOTE + " Scribe stays on English."
    return dict(present=present, name="Whisper large v3", message=message)

_stack = ExitStack()
_session = None
_backend = "cpu"
_threads = 8


def close():
    global _session, _stack, _backend, _threads
    _session = None
    _backend = "cpu"
    _threads = 8
    try:
        _stack.close()
    except Exception:
        pass
    _stack = ExitStack()


def _gpu():
    import transcribe_cpp as tc
    cards = [d for d in tc.backends() if d.kind == "vulkan" and d.device_type == "gpu"]
    nvidia = [d for d in cards if "nvidia" in (d.description or "").lower()]
    return (nvidia or cards or [None])[0]


def _open(backend, device, threads):
    import transcribe_cpp as tc
    model = _stack.enter_context(tc.Model(str(PATH), backend=backend, device=device))
    return _stack.enter_context(model.session(n_threads=threads))


def info():
    return dict(backend=_backend, threads=_threads, name='Whisper large v3')


def prepare():
    global _session, _backend, _threads
    if _session is not None:
        return
    with PATH.open("rb") as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != DIGEST:
            raise RuntimeError("integrity")
    gpu = _gpu()
    if gpu is not None:
        try:
            _session = _open("vulkan", gpu, 4)
            _backend, _threads = "vulkan", 4
            return
        except Exception:
            close()
    try:
        _session = _open("cpu", None, 8)
        _backend, _threads = "cpu", 8
    except Exception:
        close()
        raise


def decode(data):
    if len(data) < 6400 or len(data) % 2:
        raise ValueError("invalid audio")
    pcm = array.array("h")
    pcm.frombytes(data)
    if max(map(abs, pcm)) < 120:
        raise ValueError("no signal")
    prepare()
    import transcribe_cpp as tc
    samples = array.array("f", (sample / 32768.0 for sample in pcm))
    started = time.perf_counter()
    # language=None lets one utterance mix English and Tagalog.
    # One greedy pass: temperature fallback would decode the same clip again.
    text = _session.run(
        samples,
        language=None,
        timestamps="none",
        family=tc.WhisperRunOptions(temperature=0.0, temperature_inc=0.0, condition_on_prev_tokens=False),
    ).text
    if not str(text).strip():
        raise RuntimeError("no_text")
    return dict(
        text=str(text).strip(),
        inference=round((time.perf_counter() - started) * 1000),
        seconds=round(len(data) / 32000, 2),
        model="whisper-large-v3",
        engine=dict(model="whisper-large-v3", backend=_backend, name="Whisper large v3", id=None, threads=_threads),
    )
