"""Fail-closed desktop application adapter policy registry.

Every desktop target that cannot prove atomic non-clipboard recipient + caret binding
without focus-change races explicitly returns `unsupported` so Nova preserves the
transcript in its held draft for safe manual recovery.
"""
from __future__ import annotations

DESKTOP_POLICIES = {
    "notepad.exe": {
        "mode": "win32_direct",
        "requires_non_elevated": True,
        "uses_clipboard": False,
        "auto_send": False,
    },
    "ms-teams.exe": {
        "mode": "unsupported_fail_closed",
        "reason": "teams_desktop_webview2_lacks_atomic_recipient_binding",
        "fallback": "nova_held_draft",
        "auto_send": False,
    },
    "olk.exe": {
        "mode": "unsupported_fail_closed",
        "reason": "new_outlook_webview2_lacks_atomic_recipient_binding",
        "fallback": "nova_held_draft",
        "auto_send": False,
    },
    "outlook.exe": {
        "mode": "unsupported_fail_closed",
        "reason": "classic_outlook_no_verified_atomic_recipient_caret_binding",
        "fallback": "nova_held_draft",
        "auto_send": False,
    },
}


def resolve_desktop_policy(exe_name: str, elevated: bool | None) -> dict:
    key = (exe_name or "").strip().lower()
    if key not in DESKTOP_POLICIES:
        return {
            "exe": key,
            "supported": False,
            "mode": "unsupported_fail_closed",
            "reason": "unknown_desktop_app",
            "fallback": "nova_held_draft",
        }
    pol = DESKTOP_POLICIES[key]
    if pol["mode"] == "win32_direct":
        if elevated is not False:
            return {
                "exe": key,
                "supported": False,
                "mode": "blocked_elevated",
                "reason": "elevation_safeguard_blocks_elevated_or_unknown_token",
                "fallback": "nova_held_draft",
            }
        return {"exe": key, "supported": True, **pol}
    return {"exe": key, "supported": False, **pol}
