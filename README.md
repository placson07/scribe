# Nova Windows

Local-first Windows voice dictation and hands-free note capture powered by Whisper Turbo Q8_0 (GPU Vulkan with automatic CPU fallback). Zero cloud uploads, zero browser extensions, zero clipboard modification.

## Features

- **Universal cross-app dictation** (`stage/universal_delivery.py`):
  - Native Win32/RichEdit controls (including Windows 11 Notepad `RichEditD2DPT`): atomic `EM_REPLACESEL` insertion (exact match, preserves `Ctrl+Z` undo, blocks password/readonly/disabled styles).
  - Browsers, Electron, and WebView2 apps (Antigravity, Gmail, ChatGPT, Perplexity, etc.): surrogate-safe Unicode `SendInput` (`KEYEVENTF_UNICODE`) with per-chunk focus and modifier-release guards.
  - Read-only UIA password/credential guard (`stage/desktop_adapters/focus_guard.cs`).
  - Zero Enter/newline auto-send; zero clipboard use.
- **Optional hands-free `"Hey Nova"` note capture** (`stage/wake_capture.py`, `stage/capture_store.py`):
  - Off by default; microphone stays closed until enabled.
  - Lightweight RMS/VAD gate wakes Whisper Turbo only after speech bursts, stops after 3 seconds of continuous silence (`2–6 s` configurable, `120 s` cap, `Esc` cancels), and pauses immediately during hotkey dictation.
  - Save-first SQLite storage (`records.kind='capture'`, survives dictation `days=0` history-off sweep) with deterministic English/Tagalog/Taglish intent classification and review routing for uncertain or negated items.
- **Tauri desktop shell & worker** (`stage/app/`, `stage/speech21.py`):
  - System tray, floating non-activating Listening/Saved overlay, isolated inference subprocess, offline-safe rule-based cleanup (`stage/cleanup15.py`), and versioned SQLite history/recovery.

## Build (Offline)

Requires existing local Rust toolchain, Windows SDK, `transcribe.cpp` native DLLs, Whisper Turbo Q8_0 weights, and Python environment.

```powershell
# Recompile UIA focus guard
$wpf = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\WPF"
& "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:exe /optimize+ `
  "/r:$wpf\UIAutomationClient.dll" "/r:$wpf\UIAutomationTypes.dll" "/r:$wpf\WindowsBase.dll" `
  /out:stage\desktop_adapters\focus_guard.exe stage\desktop_adapters\focus_guard.cs

# Build Tauri desktop app offline
Push-Location stage\app
cargo build --offline -j 4
Pop-Location
```

## Tests

```powershell
python tests\phase2_capture_test.py
python tests\universal_delivery_test.py
python stage\engine_test18.py
node stage\ui_recovery_test.cjs
node stage\ui_worker_integration_test.cjs
```

## Privacy

This repository contains source code, tests, and documentation only. User profiles, SQLite databases, audio recordings, model weights, executables, logs, and local preferences are excluded via `.gitignore`.
