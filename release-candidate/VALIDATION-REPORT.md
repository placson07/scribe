# Nova Cross-App Dictation — Validation Report

Date: 2026-12-27  
Workspace: `C:\Users\Administrator\Workspace\nova-cross-app-dev\` (isolated copy)  
Status: **REVIEW CANDIDATE — NOT INSTALLED. Live user retest NOT yet requested.**

## 1. Rollback Build Integrity (Nova 1.9.1 Preserved)

- Path: `C:\Users\Administrator\Documents\Codex\2026-12-19\et-s-continue-my-nova-project\outputs\Nova-1.9.1.exe`
- Expected SHA-256: `4D8B072FBB0FD2618A183849F56A75B7EB80138DBECC892EF661B5F7E142F156`
- Actual SHA-256:   `4D8B072FBB0FD2618A183849F56A75B7EB80138DBECC892EF661B5F7E142F156` (MATCH)
- Original `work\speech21.py` and imports were never modified.
- Chrome/Edge native messaging Registry keys created: **None** (`False` / `False`).
- Active model unchanged: `whisper-large-v3-turbo-Q8_0.gguf`.

## 2. Fixture Test Results (Synthetic Data Only — NOT Real Commercial Apps)

All run cleanly inside `C:\Users\Administrator\Workspace\nova-cross-app-dev\`:

- **Staged core & recovery tests:**
  - `broker_test.cjs` — PASS
  - `broker_ledger_test.cjs` — PASS
  - `app/ui/library.js` (`node --check`) — PASS
  - `win32_capture_test.py` — PASS (mocked Win32 UTF-16, focus change, NUL, deadline)
  - `utf16_test.py` — PASS
  - `notepad_delivery_test.py` — PASS (no auto-ack/duplicate, exception & restart recovery)
  - `recovery_test.py` — PASS
  - `focus_monitor_test.py` — PASS
  - `instance_gate_test.py` — PASS
  - `ordinary_cleanup_test.py` — PASS
  - `profile_paths_test.py` — PASS (rejects linked audio directory)
  - `compat/delivery_ledger_test.py` — PASS
  - Hardened checks: file-level symlink rejected before unlink (`recovery._safe_file_for_unlink`), regular file accepted, clipboard sequence preserved (`537 == 537`), deadline expiry before `begin()` blocks with 0 insert calls, `keys21.verified()` rejects current elevated process.
- **Offline Tauri build & staged UI tests:**
  - `cargo build --offline` (`stage/app`) — PASS (`nova-lab.exe` built offline, zero downloads)
  - `ui_smoke_test.py` — PASS (isolated startup, fresh storage & WebView profile)
  - `ui_relaunch_test.py` — PASS (reopens disposable profile and recovers reservations twice)
  - `ui_worker_integration_test.cjs` — PASS (resolved + discard on synthetic uncertain items)
  - `ui_recovery_test.cjs` — PASS
- **Authenticated bridge, Rust native host & broker (`tests/bridge_integration_test.py`):**
  - `cargo build --offline --release` (`bridge/native-host`) — PASS (zero external crates)
  - Desktop fail-closed policies (`notepad.exe`, `ms-teams.exe`, `olk.exe`, `outlook.exe`, unknown) — PASS
  - Named-pipe Logon-SID-only ACL, `FILE_FLAG_FIRST_PIPE_INSTANCE` collision rejection, wrong peer EXE rejection, mismatched extension ID exit (`22`), non-browser parent exit (`12`), overlapped RPC round-trip — PASS
  - Receiver fencing (`canceled-before-apply` releases without quarantine; `submitted-unverified` / timeout quarantines; wrong request ID cannot release quarantine; explicit user resolution releases; origin revocation blocks; clipboard `537 == 537`) — PASS
  - Full vertical slice (`BridgeBroker` + SQLite `Ledger` + `BridgePipeServer` + real compiled Rust `nova-native-host.exe` + simulated extension) — PASS
  - Worker re-enable idempotency check (preserves broker instance & updates origins) — PASS
  - Pipe-disconnect prompt exit with idle stdin — PASS (`31 ms`, `rc=0`)
- **Per-app policy DOM fixtures in disposable Edge (`tests/app_policies_fixture_test.cjs`):**
  - AI tool textarea + Unicode + emoji + no-auto-submit + duplicate fence — PASS
  - Auto-submit-on-input trap prevented and marked `uncertain` — PASS
  - Receiver-side `cancel-before-apply` fencing (zero DOM mutation) — PASS
  - Teams web contenteditable context-switch blocked — PASS
  - Gmail two-draft switch blocked — PASS
  - Google Chat contenteditable insert + header binding — PASS
  - Google Docs canvas fails closed (`unsupported-canvas`) — PASS
  - Sensitive fields (password, OTP, readonly) rejected — PASS
  - `extension/background.js`, `content.js`, `policies/registry.js` (`node --check`) — PASS

## 3. Actual-App Validation Results & Genuine Environment Blocks

- **Notepad elevation safeguard (live check):**
  - This Windows session runs at **High Mandatory Level** (`explorer.exe` PID `7340` also `elevated=True`).
  - Direct launch (`Start-Process notepad.exe`, PID `39888`) and `runas /trustlevel:0x20000 notepad.exe` (PIDs `13828`, `43004`) both produced elevated processes (`TokenElevation=True`).
  - `keys21.verified(pid)` returned `False` for all three (elevation safeguard working and intact).
  - Pre-existing Notepad PID `22948` was NOT touched or closed.
  - **Genuine block:** A positive live insertion test into a non-elevated fresh blank Notepad window requires a standard-user (Medium-integrity) Windows session.
- **Live desktop apps (read-only UIA probe `stage/desktop_adapters/uia_probe.exe` — zero clicks, zero typing, zero text read):**
  - `Notepad` (PID `22948`): `elevated=true`, `framework=Win32`, policy `blocked-elevated`.
  - `olk` (PID `360`, New Outlook): `elevated=true`, `class=Outlook Host`, policy `unsupported-fail-closed` (WebView2 host lacks atomic non-clipboard recipient+caret binding).
  - `ms-teams` (PID `13988`, Teams): `elevated=true`, `class=TeamsWebView`, policy `unsupported-fail-closed` (WebView2 host lacks atomic non-clipboard recipient+caret binding).
- **Real commercial web apps (ChatGPT, Claude, Gemini, Perplexity, Teams Web, Gmail, Outlook Web, Google Docs, Google Chat, Slack):**
  - **Not yet tested live.** Requires explicit user approval to install the unpacked MV3 extension and register the HKCU native messaging host, plus fresh recipient-free test surfaces.

## 4. Approved Local Audio Regression (Aggregate Metrics Only)

Source: `C:\Users\Administrator\Documents\Nova voice set.zip` (clips 0..9, zero transcript text logged).  
Engine: `NVIDIA GeForce RTX 4060 Laptop GPU` (`backend: gpu`), model `whisper-large-v3-turbo-Q8_0.gguf`.

- Clip 0: 0 edits / 18 words (331 ms)
- Clip 1: 1 edit / 9 words (533 ms)
- Clip 2: 1 edit / 16 words (244 ms)
- Clip 3: 0 edits / 12 words (515 ms)
- Clip 4: 2 edits / 10 words (747 ms)
- Clip 5: 1 edit / 12 words (233 ms)
- Clip 6: 0 edits / 12 words (578 ms)
- Clip 7: 1 edit / 12 words (246 ms)
- Clip 8: 0 edits / 12 words (309 ms)
- Clip 9: 0 edits / 0 words (301 ms)
- **Total: 6 edits / 113 words (4037 ms)** — matches historical baseline (6 edits / 113 words).

## 5. Independent Audit — Astra 6.3 Medium (`codex exec`, read-only)

Reviewed all 12 core bridge, worker, recovery, policy, and extension files (42,013 tokens). Reported 8 integration defects; **all 8 confirmed and fixed**, then rebuilt and retested:

1. **HIGH — Duplicate content-script listeners on repeated capture** (`extension/content.js`): Added document-scoped idempotency guard (`__novaDictationContentInstalled_v1`).
2. **HIGH — Quarantine release not bound to exact quarantined request ID** (`stage/bridge_broker.py`): Added `_quarantined_request_id` and enforced exact match before checking terminal ledger state (verified by new assertion in `tests/bridge_integration_test.py`).
3. **HIGH — Re-enabling bridge replaced broker & lost quarantine** (`stage/speech21.py`): Updated existing `bridge_broker` via `set_allowed_origins()` (verified by worker test).
4. **HIGH — Mismatched default profile discovery** (`bridge/native-host/src/main.rs`): Aligned fallback path to `NOVA_BRIDGE_PROFILE_DIR` → `%LOCALAPPDATA%\NovaCrossAppBridge\profile` → `<root>\stage\profiles\stage_user`.
5. **MEDIUM — Native host stalled on pipe disconnect with idle stdin** (`bridge/native-host/src/main.rs`): Moved stdin loop to helper thread so main loop exits promptly on pipe close (verified: `31 ms`, `rc=0`).
6. **MEDIUM — Failed `bridge:enable` left misleading `bridge_server` global** (`stage/speech21.py`): Start candidate instance and assign only after success.
7. **MEDIUM — Unrelated browser tab/navigation events canceled valid targets** (`extension/background.js`): Scoped `onActivated`, `onRemoved`, `onFocusChanged`, `onCommitted`, and `onHistoryStateUpdated` listeners to the captured tab/window/frame.
8. **MEDIUM — Unknown elevation emitted invalid JSON** (`stage/desktop_adapters/uia_probe.cs`): Emit JSON `null` instead of bare `unknown` (verified valid JSON parse via `ConvertFrom-Json`).

*Audit boundary noted by Astra:* static read-only review; SQLite ledger internals and live commercial browser apps require separate runtime testing once approved.

## 7. Approved HKCU Native Host Registration & Real-Browser E2E (2026-12-27)

Approved by Paul in-session (`"i approve both"`):

- **Deterministic Extension ID:** `ngbheddadbhgjhkpgfaaedonoklpggeh` (embedded public SPKI `key` in `extension/manifest.json`; private key discarded immediately).
- **Per-Origin Popup UI:** Added `extension/popup.html` and `extension/popup.js` (shows Bridge Connected/Disconnected, current origin, policy ID, and Allow/Revoke Origin button; zero `<all_urls>`, zero clipboard permissions).
- **Registered HKCU Native Messaging Host Keys:**
  - `HKCU\Software\Google\Chrome\NativeMessagingHosts\com.nova.dictation.bridge` → `%LOCALAPPDATA%\NovaCrossAppBridge\com.nova.dictation.bridge.chrome.json`
  - `HKCU\Software\Microsoft\Edge\NativeMessagingHosts\com.nova.dictation.bridge` → `%LOCALAPPDATA%\NovaCrossAppBridge\com.nova.dictation.bridge.edge.json`
  - Both written UTF-8 without BOM, pointing to `bridge\native-host\target\release\nova-native-host.exe` with pinned `allowed_origins: ["chrome-extension://ngbheddadbhgjhkpgfaaedonoklpggeh/"]`.
- **Critical Real-World Windows Fix Discovered & Fixed:**
  - Chromium/Edge on Windows launches stdio native messaging hosts through an intermediate `cmd.exe` shim. Updated `bridge/native-host/src/main.rs` (`find_browser_ancestor`) to walk up to 3 hops allowing ONLY `cmd.exe` between the host and `chrome.exe`/`msedge.exe`, then rebuilt offline.
- **Production-Mode Edge E2E (`tests/real_native_messaging_e2e_test.py`, NO `NOVA_BRIDGE_TEST_MODE`, NO `NOVA_BRIDGE_PROFILE_DIR`):**
  - PASS: Edge loaded extension with exact ID `ngbheddadbhgjhkpgfaaedonoklpggeh`.
  - PASS: Edge spawned `nova-native-host.exe` via HKCU Registry; verified `browser_exe: "msedge.exe"`, parent PID, default profile discovery (`%LOCALAPPDATA%\NovaCrossAppBridge\profile`), server PID/EXE pin, and 256-bit token handshake.
  - PASS: Live RPC round-trip through real extension service worker (`capture` failed closed; unknown `cancel` returned `canceled-before-apply`).
  - PASS: Clipboard sequence preserved (`537 == 537`); `bridge.session.json` removed cleanly on server close.
  - *Note:* In the popup probe, the extension service worker did not auto-reconnect when opened on a fresh tab without Nova running first; click **Reconnect** in the popup after starting Nova's bridge server.
- **Live Unauthenticated Public AI Surface Checks (disposable Edge, zero accounts, zero Enter/Send):**
  - `https://chatgpt.com/` (`textarea`, no CAPTCHA): **PASS** — `capture` returned `ai_chatgpt`, `commit` returned `submitted-unverified`, value updated to synthetic unsent text, URL stayed `/`, zero submission.
  - `https://www.perplexity.ai/` (`contenteditable`, Lexical/rich-text DIV, no CAPTCHA): **HONESTLY FLAGGED** — `capture` returned `ai_perplexity`, `commit` returned **`uncertain`** with `textAfter: ""` (framework reconciled/reverted the direct DOM text-node insert). Correctly classified as `uncertain` so Nova preserves the text and never auto-retries. Needs a dedicated rich-editor strategy or held-draft fallback before claiming Perplexity compatibility.
- **Signed-In Work Apps Still Untested Live:** Gmail, Outlook Web, Teams Web, Google Chat, Slack, Claude, Gemini, and Google Docs remain untested on live user accounts. Desktop Teams (`ms-teams.exe`), Outlook (`olk.exe` / `OUTLOOK.EXE`), and Google Docs canvas remain `unsupported-fail-closed` (held draft recovery).
- **Non-Elevated Notepad:** Still blocked in this High-integrity Windows session; `keys21.verified()` remains intact.
## 8. Live `speech21.py` Worker + Visible Edge + HKCU Host E2E (2026-12-27)

- **Aligned `bridge.session.json` discovery:** Added `session_dir` to `bridge/pipe_server.py` and wired `stage/speech21.py` (`bridge:enable`) to publish `bridge.session.json` under `%LOCALAPPDATA%\NovaCrossAppBridge\profile` (matching `nova-native-host.exe` default discovery with zero env overrides).
- **Fixed extension popup status check:** `extension/background.js` now validates `sender.id === chrome.runtime.id` and `sender.url.startsWith('chrome-extension://<id>/')` so `popup.html` works both as a toolbar popup and when opened as a tab.
- **Full live run (`tests/live_worker_edge_e2e.py`, strict production mode, zero test flags):**
  - `WORKER_ENABLE`: `enabled: true`, `sessionDir: C:\Users\Administrator\AppData\Local\NovaCrossAppBridge\profile`.
  - `WORKER_STATUS`: `connected: true` via real visible Microsoft Edge → HKCU Registry → `nova-native-host.exe` → Logon-SID named pipe.
  - `POPUP_BRIDGE_STATUS`: **`Connected`** (verified inside the extension's own `popup.html`).
  - `CAPTURE_BEFORE_GRANT`: fail-closed (`blocked`), clipboard preserved (`537 == 537`).
  - `CHATGPT_SURFACE`: blank unauthenticated textarea, `captcha: false`, zero Enter/Send.
  - `WORKER_DISABLE`: `enabled: false`; `bridge.session.json` removed cleanly.
- **What still needs Paul's one-time hand:** Chromium does not allow automated tools to silently install unpacked extensions into a user's **main** browser profile or click the OS-level **Allow Origin** permission dialog. Load `C:\Users\Administrator\Workspace\nova-cross-app-dev\extension\` in your main Edge/Chrome once, then click **Allow Origin** on any blank test tab you approve.
## 9. Live User-Verified Main-Chrome Test — `chatgpt.com` (2026-12-27)

- **Browser & Extension:** Paul's main Chrome (`Default` profile), unpacked extension ID `ngbheddadbhgjhkpgfaaedonoklpggeh`, `https://chatgpt.com/*` explicitly granted via the Nova popup UI.
- **Full Production Path Verified Live:** `stage/speech21.py` → `BridgeBroker` + SQLite `Ledger` → `BridgePipeServer` (Logon-SID named pipe) → HKCU `nova-native-host.exe` → Chrome extension → `https://chatgpt.com`.
- **Popup Fixes Validated Live:**
  - Added `activeTab` to `extension/manifest.json` (and documented in `PERMISSIONS-AND-ORIGINS.md`).
  - Added fallback allowlist dropdown in `extension/popup.html` / `popup.js` so **Allow Origin** works even before Chrome reloads `activeTab`.
- **Measured Result:**
  - `capture`: `captured` (`app_policy: ai_chatgpt`, **`8 ms`**).
  - `deliver`: dispatched once → `submitted-unverified` (ledger state `uncertain`, zero auto-retry, **`17 ms`**).
  - Focus safeguard verified live before clicking the input (`inactive_or_composing` returned in `14 ms` when Chrome was unfocused).
  - Clipboard preserved: **`true`** (`652 == 652`).
  - Visual confirmation by Paul: `"Nova synthetic live test - unsent"` appeared **unsent** inside the Ask ChatGPT box.
- **Cleanup:** Temporary test bridge daemon stopped cleanly; `bridge.session.json` removed.
## 10. Multi-Browser Concurrent Pipe Upgrade (2026-12-27)

- **Root Cause Found Live:** With both Chrome and Edge running the unpacked extension, the original single-slot `BridgePipeServer` let background `msedge.exe` hold the pipe so live Chrome captures queried Edge instead.
- **Fix Applied:**
  - `bridge/pipe_server.py`: Upgraded to `MAX_PIPE_INSTANCES = 4` concurrent authenticated sessions. First pipe instance still enforces `FILE_FLAG_FIRST_PIPE_INSTANCE` (anti-squatting), every session still enforces the Logon-SID-only protected DACL, `PIPE_REJECT_REMOTE_CLIENTS`, peer EXE/SID pin, and 256-bit token check. Added foreground-window routing (`GetForegroundWindow` → `browser_exe`).
  - `stage/bridge_broker.py`: Routed `validate`, `commit`, and `cancel` strictly by `connection_id`.
  - `stage/speech21.py`: Reported `browsers` array in `bridge:status` and bound `BridgeTarget.connection_id` to the exact connection that answered `capture`.
- **Verified Automatically:**
  - `tests/bridge_integration_test.py` (`test_multi_client_concurrent_hosts`): **PASS** — two simultaneous compiled Rust `nova-native-host.exe` processes connected, isolated RPCs routed strictly with zero cross-talk, unknown `connection_id` rejected (`connection_not_found`).
  - `tests/app_policies_fixture_test.cjs`: **PASS** (all 8 cases).
  - `tests/live_worker_edge_e2e.py`: **PASS** (`browsers: ["msedge.exe"]`, `POPUP_BRIDGE_STATUS=Connected`, clipboard `660 == 660`).
## 11. Live User-Verified Main-Edge Test — `mail.google.com` (2026-12-27)

- **Browser & Extension:** Paul's main Edge (`Default` profile), unpacked extension ID `ngbheddadbhgjhkpgfaaedonoklpggeh`, `https://mail.google.com/*` explicitly granted via the Nova popup UI.
- **Multi-Browser Routing Verified Live:** With both Chrome and Edge running the extension, foreground-window routing selected the active Edge window cleanly.
- **Measured Result (blank draft, subject set, zero recipients):**
  - `capture`: `captured` (`app_policy: gmail`, **`7 ms`**).
  - `deliver`: dispatched once → `submitted-unverified` (ledger state `uncertain`, zero auto-retry, **`17 ms`**).
  - Clipboard preserved: **`true`** (`693 == 693`).
  - Visual confirmation by Paul: `"Nova synthetic live test - unsent"` appeared **unsent** inside the Gmail compose body.
- **Cleanup:** Temporary test bridge daemon stopped cleanly; `bridge.session.json` removed.
## 12. Real Voice Hotkey & Staged UI Bridge Integration (2026-12-27)

- **Wired End-to-End Inside Isolated Stage:**
  - `stage/speech21.py`: Added `DEFAULT_BRIDGE_ORIGINS` + `PINNED_EXTENSION_ID`, `_try_capture_bridge_target()` on hotkey `press` (when foreground window is a connected browser and broker is not quarantined), `_cancel_bridge_target()` on `cancel`/`lost`/`reset`/`discard`, `external` acceptance for bridge targets, `outside` delivery through `BridgeBroker` with a fresh 5 s commit deadline, and automatic `release_quarantine_after_resolution()` on explicit `db:delivery-confirm` and `db:delivery-discard`.
  - `stage/app/ui/library.js`: Auto-enables `bridge:enable` on normal app boot (skipped inside test harness modes).
  - `stage/app/ui/desktop.js`: Updated delivery label to `Other apps · Notepad & allowed browser tabs`.
  - Rebuilt `stage/app/target/debug/nova-lab.exe` offline (`cargo build --offline`, `11.92 s`, SHA-256 `46557DA6FD1F76C7697CC92512BAA737933D3B30473287DF99F7DABBD76BBE05`).
- **Verified Automatically (all PASS):**
  - `tests/hotkey_bridge_integration_test.py`: hotkey capture → `outside` delivery (`uncertain` / `submitted-unverified`) → broker quarantined → second capture blocked → explicit `db:delivery-confirm` releases quarantine → next capture succeeds; clipboard preserved (`693 == 693`).
  - `tests/bridge_integration_test.py` (including multi-client concurrent Rust native hosts): PASS.
  - `stage/ui_smoke_test.py`, `stage/ui_relaunch_test.py`, `stage/ui_worker_integration_test.cjs`, `stage/ui_recovery_test.cjs`: PASS.
  - `tests/app_policies_fixture_test.cjs`: PASS (all 8 cases).
- **Still Unverified:** Live voice-spoken hotkey dictation through the rebuilt staged `nova-lab.exe`, remaining web origins (`claude.ai`, `gemini.google.com`, Outlook Web, Teams Web, Google Chat), Perplexity rich-editor revert fix, and positive non-elevated Notepad test (requires a Medium-integrity Windows session).
## 13. Automated `nova-lab.exe` E2E & Round-2 Astra 6.3 Medium Audit (2026-12-27)

- **Live Running `nova-lab.exe` Verified (PID `23620`):**
  - Confirmed Paul's running staged `nova-lab.exe` automatically published `%LOCALAPPDATA%\NovaCrossAppBridge\profile\bridge.session.json` on boot.
  - Disposable visible Edge connected straight to the running `nova-lab.exe` worker via HKCU `nova-native-host.exe` (`EXT_ID_OK=ngbheddadbhgjhkpgfaaedonoklpggeh`, `POPUP_BRIDGE_STATUS=Connected`, `lastError: null`).
- **Round-2 Independent Astra 6.3 Medium Audit (`codex exec`, read-only, 36,828 tokens):**
  Reported **7 real defects** in the multi-browser + hotkey wiring; **all 7 confirmed and fixed**:
  1. **HIGH — `outside` bridge delivery overwrote global audio handle `out`** (`stage/speech21.py`): Renamed result variable to `delivery_result`. *(Huge catch — prevented `Conflict` after the first browser dictation.)*
  2. **HIGH — Interrupted / failed recordings retained stale `bridge_target`** (`stage/speech21.py`): Added `_cancel_bridge_target()` in `reconcile_interrupt()` and recording-start failure handler, and bound `bridge_target_record` to the recording ID.
  3. **HIGH — Disable + re-enable wiped broker quarantine** (`stage/speech21.py`): Persisted `bridge_quarantine_state` across `disable`/`enable` and cleared it only on explicit `delivery-confirm`/`delivery-discard`/`resolve-quarantine`.
  4. **MEDIUM — Capture race across foreground switch or disconnect** (`stage/speech21.py`): Pick and pin the single `connection_id` before sending `capture`, and verify the same session is still live before building `BridgeTarget`.
  5. **MEDIUM — `revoke-origin` canceled via foreground routing instead of captured connection** (`stage/speech21.py`): Replaced with `_cancel_bridge_target()`.
  6. **MEDIUM — Extension did not auto-reconnect after Nova restart** (`extension/background.js`): Added bounded exponential backoff reconnect (`1.5 s` → `30 s`).
  7. **MEDIUM — Focus loss during `handleCommit` async query could cause false `uncertain`** (`extension/background.js`): Snapshotted `session` before `chrome.tabs.query()` and re-verified identity, cancellation, and fence afterward (returning `canceled-before-apply` if invalidated).
- **Empirically Verified After Fixes:**
  - Round-2 targeted verification script: **PASS** (global `out` preserved, quarantine survives `disable`/`enable`, `delivery-confirm` clears persisted quarantine, `revoke-origin` cancels on captured `connection_id`, interrupt cancels stale target).
  - `bridge_integration_test.py` (incl. multi-client concurrent hosts): **PASS** (`clipboard 700 == 700`).
  - `app_policies_fixture_test.cjs` (all 8 cases): **PASS**.
  - `ui_worker_integration_test.cjs` & `ui_recovery_test.cjs`: **PASS**.
  - `extension/background.js`, `content.js`, `popup.js` (`node --check`): **PASS**.
## 14. Wispr-Flow-Style Universal OS Unicode Mode (Zero Extensions) — 2026-12-28

Per Paul's explicit choice (`Universal Wispr-Flow mode`), implemented extension-free OS Unicode `SendInput` (`KEYEVENTF_UNICODE`, zero clipboard use, zero Enter/newlines):

- **New Components:**
  - `stage/universal_delivery.py`: immutable `UniversalTarget` (`hwnd`, `pid`, `exe_name`, `class_name`, `focus_hwnd`), token elevation safeguard, blocked shell/credential classes & EXEs, Unicode `Cc`/`Zl`/`Zp` no-Enter sanitizer, modifier release check before every chunk, surrogate-pair-safe 16-unit UTF-16 `KEYEVENTF_UNICODE` chunks, and conservative `uncertain` / `queued_unverified` ledger retention (never falsely drops unverified text).
  - `stage/desktop_adapters/focus_guard.cs` → `focus_guard.exe`: read-only UIA focused-element password/PIN/OTP/card guard (zero clicks, zero typing, zero text reads).
  - `stage/speech21.py`: captures `universal_target` ONLY when `not keys.tracking and not stream` (prevents toggle-stop recapture), binds `universal_target_record` strictly to the recording ID, and clears on `cancel`/`lost`/`reset`/`discard`/`reconcile_interrupt`.
  - `stage/app/ui/library.js` & `desktop.js`: removed `bridge:enable` auto-start so `nova-lab.exe` runs 100% standalone with **zero browser extensions** and **zero native host**.
- **Independent Astra 6.3 Medium Audit (read-only, 31,343 tokens) — All 6 Findings Fixed:**
  1. **HIGH** Toggle stop recapturing destination (`speech21.py`): guarded capture with `not keys.tracking and not stream` + required `bound_record`.
  2. **HIGH** Same-window focus changes undetected (`universal_delivery.py`): added `GUITHREADINFO.hwndFocus` check before every chunk and after completion.
  3. **HIGH** `SendInput` acceptance treated as confirmed delivery (`universal_delivery.py`): now retains `uncertain` / `queued_unverified` in SQLite so pending recovery is never lost.
  4. **MEDIUM** Modifier pressed after initial wait (`universal_delivery.py`): rechecks modifiers before every chunk.
  5. **MEDIUM** Unicode C1 / `U+0085` / `U+2028` / `U+2029` surviving sanitizer (`universal_delivery.py`): normalized `Zl`/`Zp`/`\u0085`/`\r`/`\n` to spaces and stripped all `Cc`.
  6. **LOW** Stale `refreshKeepsRouting` assertion (`stage/app/ui/desktop.js`): updated to match `'Universal dictation'`.
- **Empirical Verification (ALL PASS, ZERO EXTENSIONS):**
  - `tests/universal_delivery_test.py` unit guards (no-Enter incl. C1/`Zl`/`Zp`, NUL, surrogate-safe chunks, mid-write focus change → `uncertain`, modifier mid-write → `uncertain`, short `SendInput` → `uncertain`, elevation block, `queued_unverified` retention): **PASS**.
  - **Live extension-free Edge `https://chatgpt.com/` (`textarea`):** `'Nova universal test 👋 unsent'` landed cleanly (emoji + Unicode intact, path stayed `/`, zero Enter/Send, `state=uncertain reason=queued_unverified`).
  - **Live extension-free Edge `https://www.perplexity.ai/` (rich `contenteditable`):** `'Nova universal perplexity unsent'` landed cleanly (solved the earlier DOM-extension revert!), path stayed `/`, zero Enter/Send.
  - **Desktop Win32 Unicode + emoji + newline-stripped (`tk.Entry`):** `'Nova desktop Unicode 👋 unsent line2'` landed cleanly with zero Enter.
  - Clipboard preserved across all live runs: **`700 == 700`**.
- **Cleanup Option Note:** HKCU native messaging host registrations from the earlier extension phase are still harmlessly present until you choose to remove them with `release-candidate/rollback-review.ps1`.
- **Rollback Integrity Re-Verified:** `Nova-1.9.1.exe` SHA-256 remains `4D8B072FBB0FD2618A183849F56A75B7EB80138DBECC892EF661B5F7E142F156`.

- **Remaining Unverified (Honest List):**
  - Reload the updated `extension/background.js` once in Chrome/Edge (`↻`) and restart your currently open `nova-lab.exe` (PID `23620`) so both pick up the 7 round-2 fixes.
  - Physical microphone spoken hotkey run, remaining live web origins (`claude.ai`, `gemini.google.com`, Outlook Web, Teams Web, Google Chat), Perplexity rich-editor revert fix, and non-elevated Notepad test (needs a Medium-integrity Windows session).







