# Scribe

Version **1.0.0**. A local Windows dictation app. English uses TinyASR. Taglish uses Whisper large v3 turbo or Whisper large v3. Audio stays on this PC.

- **Repo:** https://github.com/placson07/scribe
- **Updates:** [Scribe releases](https://github.com/placson07/scribe/releases/latest)

## Quick start

1. Build the desktop app (see below) and start `stage\app\target\debug\nova-lab.exe`.
2. Hold is already on: talk while **Shift+Z** is down, and release to finish. To use double tap instead, choose **Double tap** and click **Save**. Double tap **Ctrl** starts a take. Press **Ctrl** once to finish. Save stays off until a setting changes.
3. Live words stay in the Scribe box. The finished sentence is what other apps receive.

## Features

- **Dictate:** English (TinyASR) or Taglish (Whisper large v3 turbo or Whisper large v3, on the NVIDIA GPU when Vulkan is available).
- **One shortcut at a time.** The other shortcut does nothing until you switch and save.
- **Ideas** and **Insights** are on the module menu as upcoming screens.
- **Save** stays off until a setting changes. After a successful save the screen says **Saved.** and the button turns off again.
- System tray. Closing the window keeps Scribe running.

## Build

English TinyASR ships in `stage\runtime\tinyasr` (the DLL and the English pack). Taglish does not. Choosing a Taglish model asks first. Whisper large v3 turbo is 845 MB (`whisper-large-v3-turbo-Q8_0.gguf`) and Whisper large v3 is 1.6 GB (`whisper-large-v3-Q8_0.gguf`). Both stay off this repo. If turbo is missing, Scribe asks once to download it from Hugging Face into the `models` folder next to `scribe.exe` (or `%LOCALAPPDATA%\Scribe\models` if that folder is read-only) and checks its SHA-256. Whisper large v3 never downloads; its option is shown only when the file is already on the PC.

Requires the local Rust toolchain, Windows SDK, the `transcribe.cpp` DLLs for Taglish, and the project Python environment. The portable zip embeds Python; its `python\python312._pth` must list `..\stage` so the worker can import its modules.

```powershell
Push-Location stage\app
cargo build -j 4
Pop-Location
```

## Privacy

Scribe does not upload audio or transcripts. The only built-in network action is the **Update** button, which opens the GitHub releases page in your browser. Profiles, recordings, logs, and model weights are not part of this repository. See [PRIVACY.md](PRIVACY.md).
