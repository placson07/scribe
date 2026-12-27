# Nova Local Dictation Bridge — Permissions, Origins & Safeguards

**Status: REVIEW CANDIDATE ONLY. Nothing has been installed into Chrome, Edge, or the Windows Registry.**

## 1. MV3 Extension Permissions (`extension/manifest.json`)

Required permissions (minimum needed for isolated-world routing and frame checks):
- `activeTab` — reads the active tab's origin only when you click the Nova icon, so the popup can offer **Allow Origin** without requesting broad `"tabs"` access.
- `nativeMessaging` — communicates solely with the local native host `com.nova.dictation.bridge`.
- `scripting` — injects `content.js` into the active, authorized frame on demand (no persistent all-sites injection).
- `webNavigation` — verifies `frameId`, `documentId`, and same-origin URL invariants before capture and commit.

No `<all_urls>` permission is requested. No `clipboardRead` or `clipboardWrite` permission is requested.

## 2. Optional Per-Origin Permissions (`optional_host_permissions`)

The user grants or revokes each origin individually:
- AI Tools: `https://chatgpt.com/*`, `https://claude.ai/*`, `https://gemini.google.com/*`, `https://www.perplexity.ai/*`
- Microsoft Teams Web: `https://teams.microsoft.com/*`, `https://teams.cloud.microsoft/*`
- Email Web: `https://mail.google.com/*`, `https://outlook.office.com/*`, `https://outlook.live.com/*`, `https://outlook.cloud.microsoft/*`
- Google Docs: `https://docs.google.com/*` (policy fails closed as `unsupported-canvas` to preserve clipboard)
- Chats Web: `https://chat.google.com/*`, `https://app.slack.com/*`

## 3. Native Messaging Host Registry Keys (NOT YET CREATED)

After explicit approval and extension ID assignment:
- Chrome: `HKCU\Software\Google\Chrome\NativeMessagingHosts\com.nova.dictation.bridge` (Default value: path to `com.nova.dictation.bridge.chrome.json`)
- Edge: `HKCU\Software\Microsoft\Edge\NativeMessagingHosts\com.nova.dictation.bridge` (Default value: path to `com.nova.dictation.bridge.edge.json`)

No HKLM (machine-wide) keys or admin-level browser policies are required.

## 4. Named Pipe & Process Security

- Pipe path: `\\.\pipe\nova-bridge-<sha256(profile_dir)[:16]>`
- Flags: `FILE_FLAG_FIRST_PIPE_INSTANCE`, `PIPE_REJECT_REMOTE_CLIENTS`, `FILE_FLAG_OVERLAPPED`
- Protected DACL (`D:P(A;;GA;;;<current-logon-sid>)`): NO Everyone, NO Users, NO inherited ACEs.
- Peer checks on connect: `GetNamedPipeClientProcessId` → pinned `nova-native-host.exe` image path + User SID match + Logon SID match.
- Client checks before sending token: `SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION`, `GetNamedPipeServerProcessId` + optional `server_exe` pin, parent process must be `chrome.exe` or `msedge.exe`, argv[1] extension ID match.
- Auth token: 256-bit random per-session token stored atomically in `<profile>\bridge.session.json` and deleted on clean shutdown.

## 5. Non-Negotiable Safety Invariants

- **Elevation safeguard intact:** `keys21.verified(pid)` rejects elevated or unknown-token Notepad processes.
- **Clipboard preserved:** zero clipboard reads/writes in Notepad or browser bridge adapters.
- **No auto-send:** never sends Enter or triggers form submission. Unexpected `submit` events on `input` are prevented and flagged `uncertain`.
- **No auto-retry on uncertain delivery:** any `submitted-unverified`, `possibly-applied`, `uncertain`, timeout, or disconnect remains held in SQLite until explicit user confirmation or local discard.
- **Rollback intact:** `Nova-1.9.1.exe` and its original `work\speech21.py` imports are completely untouched.
