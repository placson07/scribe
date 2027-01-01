"""Taglish dictation. One model beside TinyASR: Whisper large v3 turbo.

It can mix English and Tagalog in one sentence. The Filipino-only packs are not used.
"""
import array
import hashlib
import time
from contextlib import ExitStack
from pathlib import Path

DIGEST = "257aa7ec9121c22c167d5e2c49e3e76b4ba0e6e27ebc13074eba0a80f8190220"
NAME = "Whisper large v3 turbo"
_NAMES = ("whisper-large-v3-turbo-Q8_0.gguf",)


def weight_path() -> Path:
    """Portable folder first, then the copy already on this PC. Never downloaded."""
    bundled = Path(__file__).resolve().parent.parent / "models" / _NAMES[0]
    if bundled.is_file():
        return bundled
    return Path(r"C:\Users\Administrator\Documents\Codex\2026-12-19\wja\outputs\Nova\models") / _NAMES[0]


def offer():
    """Ask before Taglish. The weights are not part of the install and are not downloaded."""
    present = weight_path().is_file()
    if present:
        message = "Use Taglish? It loads Whisper large v3 turbo, about 845 MB, from this PC. It mixes English and Tagalog."
    else:
        message = "Taglish is not included. Whisper large v3 turbo is 845 MB and is not on this PC. Scribe stays on English."
    return dict(present=present, name=NAME, message=message)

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
    model = _stack.enter_context(tc.Model(str(weight_path()), backend=backend, device=device))
    return _stack.enter_context(model.session(n_threads=threads))


def info():
    return dict(backend=_backend, threads=_threads, name=NAME)


def prepare():
    global _session, _backend, _threads
    if _session is not None:
        return
    with weight_path().open("rb") as handle:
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
        model="whisper-large-v3-turbo",
        engine=dict(model="whisper-large-v3-turbo", backend=_backend, name=NAME, id=None, threads=_threads),
    )
