"""Whisper dictation for Taglish. Two models beside TinyASR: large v3 turbo and large v3.

Either can mix English and Tagalog in one sentence. The Filipino-only packs are not used.
"""
import array
import hashlib
import os
import threading
import time
import urllib.request
from contextlib import ExitStack
from pathlib import Path

MODELS = {
    "taglish": dict(
        id="whisper-large-v3-turbo",
        name="Whisper large v3 turbo",
        file="whisper-large-v3-turbo-Q8_0.gguf",
        digest="257aa7ec9121c22c167d5e2c49e3e76b4ba0e6e27ebc13074eba0a80f8190220",
        size="about 845 MB",
        bytes=886381728,
        url="https://huggingface.co/handy-computer/whisper-large-v3-turbo-gguf/resolve/18ada752005f5fddef499256f9a458d0b37a203a/whisper-large-v3-turbo-Q8_0.gguf",
    ),
    "large": dict(
        id="whisper-large-v3",
        name="Whisper large v3",
        file="whisper-large-v3-Q8_0.gguf",
        digest="2fa1a5f179f8a511a53e2108db270aa4af3ce08cd976af4180e2854666bb4ba3",
        size="about 1.6 GB",
    ),
}
DIGEST = MODELS["taglish"]["digest"]
NAME = MODELS["taglish"]["name"]
_NAMES = (MODELS["taglish"]["file"], MODELS["large"]["file"])
_CURRENT = "taglish"


def spec(model=None):
    key = model or _CURRENT
    if key not in MODELS:
        raise ValueError("unknown whisper model")
    return key, MODELS[key]


def _folders():
    """Where weights live: next to Scribe first, then this user's local folder, then Paul's copy."""
    app_models = Path(__file__).resolve().parent.parent / "models"
    local_models = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Scribe" / "models"
    pc_models = Path(r"C:\Users\Administrator\Documents\Codex\2026-12-19\wja\outputs\Nova\models")
    return app_models, local_models, pc_models


def weight_path(model=None) -> Path:
    """First copy found on this PC. Nothing is downloaded here."""
    _, spec_item = spec(model)
    app_models, local_models, pc_models = _folders()
    for folder in (app_models, local_models, pc_models):
        candidate = folder / spec_item["file"]
        if candidate.is_file():
            return candidate
    return app_models / spec_item["file"]


def download_dir() -> Path:
    """The models folder next to Scribe. Falls back to LocalAppData if that folder is read-only."""
    for folder in _folders()[:2]:
        try:
            folder.mkdir(parents=True, exist_ok=True)
            probe = folder / ".scribe-write-test"
            probe.write_bytes(b"")
            probe.unlink()
            return folder
        except OSError:
            continue
    raise OSError("no writable models folder")


def offer(model=None):
    """Ask before a Whisper model. Missing turbo weights are downloaded only after the user agrees."""
    key, spec_item = spec(model)
    present = weight_path(key).is_file()
    downloadable = bool(spec_item.get("url"))
    if present:
        message = "Use " + spec_item["name"] + "? It loads " + spec_item["name"] + ", " + spec_item["size"] + ", from this PC. It mixes English and Tagalog."
    elif downloadable:
        message = "Download " + spec_item["name"] + "? It is " + spec_item["size"] + ". Scribe saves it in its models folder and uses the internet this one time."
    else:
        message = spec_item["name"] + " is not included. " + spec_item["name"] + " is " + spec_item["size"] + " and is not on this PC. Scribe stays on English."
    return dict(present=present, name=spec_item["name"], message=message, model=key, download=downloadable and not present)


_download_lock = threading.Lock()
_download = dict(state="idle", model=None, received=0, total=0, error=None)


def download_state():
    with _download_lock:
        return dict(_download)


def download(model=None):
    """Start one background download. The caller polls download_state() for progress."""
    key, spec_item = spec(model)
    if not spec_item.get("url"):
        raise ValueError("no download for this model")
    if weight_path(key).is_file():
        return dict(state="done", model=key, received=spec_item["bytes"], total=spec_item["bytes"], error=None)
    with _download_lock:
        if _download["state"] in ("downloading", "verifying"):
            return dict(_download)
        _download.update(state="downloading", model=key, received=0, total=spec_item["bytes"], error=None)
    threading.Thread(target=_download_worker, args=(key,), daemon=True).start()
    return download_state()


def _download_worker(key):
    spec_item = MODELS[key]
    part = None
    try:
        folder = download_dir()
        target = folder / spec_item["file"]
        part = target.with_suffix(target.suffix + ".part")
        request = urllib.request.Request(spec_item["url"], headers={"User-Agent": "Scribe/1.0.0"})
        digest = hashlib.sha256()
        with urllib.request.urlopen(request, timeout=45) as response, part.open("wb") as out:
            total = int(response.headers.get("Content-Length") or 0) or spec_item["bytes"]
            with _download_lock:
                _download["total"] = total
            while True:
                block = response.read(1 << 20)
                if not block:
                    break
                out.write(block)
                digest.update(block)
                with _download_lock:
                    _download["received"] += len(block)
            out.flush()
            os.fsync(out.fileno())
        with _download_lock:
            _download["state"] = "verifying"
        if digest.hexdigest() != spec_item["digest"]:
            raise RuntimeError("integrity")
        os.replace(part, target)
        part = None
        with _download_lock:
            _download.update(state="done", received=_download["total"])
    except Exception as exc:
        try:
            if part is not None:
                part.unlink(missing_ok=True)
        except OSError:
            pass
        with _download_lock:
            _download.update(state="error", error=type(exc).__name__)


_stack = ExitStack()
_session = None
_backend = "cpu"
_threads = 8


def select(model):
    """Choose which Whisper model the next decode uses. Switching releases the old one."""
    global _CURRENT
    key, _ = spec(model)
    if key != _CURRENT:
        close()
        _CURRENT = key
    return key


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
    _, spec_item = spec()
    return dict(backend=_backend, threads=_threads, name=spec_item["name"], model=spec_item["id"])


def prepare():
    global _session, _backend, _threads
    if _session is not None:
        return
    _, spec_item = spec()
    with weight_path().open("rb") as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != spec_item["digest"]:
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
    _, spec_item = spec()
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
        model=spec_item["id"],
        engine=dict(model=spec_item["id"], backend=_backend, name=spec_item["name"], id=None, threads=_threads),
    )
