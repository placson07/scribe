# Scribe

Version **2.0.0** (branch `rust-v2`). A pure-Rust local Windows dictation app with zero Python runtime. English uses TinyASR (Rust DLL, bundled). Taglish uses Whisper large v3 turbo or local Whisper large v3 via `transcribe.dll` (Vulkan GPU when available, CPU fallback, downloaded on demand). No GPU is required. Audio stays on this PC.

- **Repo:** https://github.com/placson07/scribe
- **Updates:** [Scribe releases](https://github.com/placson07/scribe/releases/latest)

## Quick start

1. Start `scribe.exe` (portable zip or `stage\app\target\release\scribe.exe`).
2. Hold is on by default: talk while **Shift+Z** is down, and release to finish. To use double tap instead, switch to **Double tap** in **Settings -> Shortcut** and click **Save**. Double tap **Ctrl** starts a take; press **Ctrl** once to finish.
3. Live words stay in the Scribe box. The finished sentence is typed directly into whichever app has focus (without touching the clipboard or pressing Enter).

## Features

- **Pure-Rust single process:** Audio capture (`cpal`/WASAPI), global hotkeys (`WH_KEYBOARD_LL` + `RegisterHotKey`), native UIA password-field guard, Unicode `SendInput` delivery, text cleanup, dictionary learning, SQLite history, and HTTPS downloads all run inside `scribe.exe`.
- **Dictate:** English (TinyASR, included, runs on CPU) or Taglish (Whisper large v3 turbo, downloaded once on demand along with the ~17 MB GPU/CPU runtime). Taglish runs on a Vulkan GPU when available and falls back to CPU otherwise, so it still works on PCs without a GPU. Local Whisper large v3 is shown when `whisper-large-v3-Q8_0.gguf` is already in `models\`.
- **GPU recovery:** After a graphics driver update resets the GPU, Scribe reloads the Whisper engine and retries the same recording. If the GPU is still unavailable it finishes that take on CPU and retries the GPU later.
- **One shortcut at a time:** Hold or Double tap, never both.
- **Personal dictionary & deterministic cleanup:** Remembers corrections locally (`dictionary.json`), cleans hesitations/self-corrections offline.
- **System tray:** Closing the window keeps Scribe running.

## Build

Requires the local Rust toolchain (`rustc`/`cargo`) and Windows SDK. No Python needed.

```powershell
# Run unit & live DLL integration tests and build portable zip
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\build_portable.ps1
```

Or build only the desktop binary:

```powershell
Push-Location stage\app
cargo build --release
Pop-Location
```

## Privacy

Scribe does not upload audio or transcripts. Network calls happen only when you click **Update** (GitHub Releases check) or explicitly confirm a one-time Taglish runtime/model download in **Settings -> Speech**. Profiles, recordings, logs, `native/`, `models/`, and `dist/` stay out of git. See [PRIVACY.md](PRIVACY.md).
