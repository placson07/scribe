"""Production browser-bridge delivery broker integrated with Nova's SQLite ledger.

Key safety guarantees:
- Serializes attempts; refuses duplicate tickets or duplicate open records.
- Binds target metadata: connection_id, extension_id, origin, app_policy, tab_id,
  frame_id, document_id, editor_fingerprint, recipient_hash, record_id, revision, deadline.
- Enforces receiver fencing:
  - A `cancel` RPC is issued on focus loss, origin revocation, Esc, or deadline.
  - Only if the receiver proves `canceled-before-apply` (no DOM mutation occurred)
    does the broker cancel the ledger intent as `blocked` and release quarantine.
  - Any `possibly-applied`, `submitted-unverified`, `uncertain`, timeout, or disconnect
    holds the record in `uncertain` state until explicit user resolution. Never auto-retries.
"""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass
from typing import Callable, Optional
from urllib.parse import urlparse


@dataclass(frozen=True)
class BridgeTarget:
    connection_id: str
    extension_id: str
    origin: str
    app_policy: str
    tab_id: int
    frame_id: int
    document_id: str
    editor_fingerprint: str
    recipient_hash: str
    window_id: int
    generation: int
    ticket: str
    deadline: float

    def valid(self, allowed_origins: set[str], now: float) -> bool:
        if not all(
            isinstance(v, str) and 0 < len(v) <= 256
            for v in (
                self.connection_id,
                self.extension_id,
                self.origin,
                self.app_policy,
                self.document_id,
                self.editor_fingerprint,
                self.recipient_hash,
                self.ticket,
            )
        ):
            return False
        if not all(
            isinstance(v, int) and not isinstance(v, bool) and v >= 0
            for v in (self.tab_id, self.frame_id, self.window_id, self.generation)
        ):
            return False
        if self.origin not in allowed_origins:
            return False
        parsed = urlparse(self.origin)
        if parsed.scheme not in ("https", "http") or parsed.netloc == "":
            return False
        # Allow http only for loopback fixture testing
        if parsed.scheme == "http" and parsed.hostname not in ("127.0.0.1", "localhost"):
            return False
        if not (now < self.deadline <= now + 300):
            return False
        return True

    def wire_dict(self) -> dict:
        return {
            "origin": self.origin,
            "app_policy": self.app_policy,
            "tab_id": self.tab_id,
            "frame_id": self.frame_id,
            "document_id": self.document_id,
            "editor_fingerprint": self.editor_fingerprint,
            "recipient_hash": self.recipient_hash,
            "window_id": self.window_id,
            "generation": self.generation,
            "ticket": self.ticket,
            "deadline": int(self.deadline * 1000),
        }


class BridgeBroker:
    def __init__(
        self,
        ledger,
        store,
        transport,
        allowed_origins: Optional[set[str]] = None,
        clock: Callable[[], float] = time.time,
    ):
        self.ledger = ledger
        self.store = store
        self.transport = transport
        self.allowed_origins = set(allowed_origins or ())
        self.clock = clock
        self._lock = threading.RLock()
        self._quarantined_connection: Optional[str] = None
        self._quarantined_ticket: Optional[str] = None
        self._quarantined_request_id: Optional[str] = None
        self._used_tickets: set[str] = set()
        self._active_ticket: Optional[str] = None

    def set_allowed_origins(self, origins: set[str]) -> None:
        with self._lock:
            self.allowed_origins = set(origins)

    def revoke_origin(self, origin: str) -> None:
        with self._lock:
            self.allowed_origins.discard(origin)

    @property
    def is_quarantined(self) -> bool:
        with self._lock:
            return self._quarantined_connection is not None

    def _alive(self, target: BridgeTarget) -> bool:
        if target.origin not in self.allowed_origins:
            return False
        if self.clock() >= target.deadline:
            return False
        return True

    def _rpc_target(self, target: BridgeTarget, op: str, payload: dict, timeout: float) -> dict:
        try:
            return self.transport.rpc(op, payload, timeout=timeout, connection_id=target.connection_id)
        except TypeError:
            return self.transport.rpc(op, payload, timeout=timeout)

    def cancel_active(self, ticket: str, connection_id: Optional[str] = None) -> str:
        with self._lock:
            if not ticket:
                return "unknown"
            try:
                if connection_id:
                    reply = self.transport.rpc("cancel", {"ticket": ticket}, timeout=1.0, connection_id=connection_id)
                else:
                    reply = self.transport.rpc("cancel", {"ticket": ticket}, timeout=1.0)
            except TypeError:
                reply = self.transport.rpc("cancel", {"ticket": ticket}, timeout=1.0)
            except Exception:
                return "unknown"
            state = reply.get("result")
            if state == "canceled-before-apply":
                if self._quarantined_ticket == ticket:
                    self._quarantined_connection = None
                    self._quarantined_ticket = None
                    self._quarantined_request_id = None
                return "canceled-before-apply"
            if state in ("possibly-applied", "submitted-unverified", "uncertain"):
                return "uncertain"
            return "unknown"

    def deliver(self, target: BridgeTarget, record_id: str, expected_text: str) -> dict:
        """Reserve, revalidate, dispatch once, and fence outcome with the ledger."""
        now = self.clock()
        with self._lock:
            if self._quarantined_connection is not None:
                return {"state": "blocked", "reason": "connection_quarantined"}
            if self._active_ticket is not None:
                return {"state": "blocked", "reason": "attempt_in_progress"}
            if not target.valid(self.allowed_origins, now):
                return {"state": "blocked", "reason": "invalid_or_disallowed_target"}
            if target.ticket in self._used_tickets:
                return {"state": "blocked", "reason": "duplicate_ticket"}
            if not expected_text or "\x00" in expected_text:
                return {"state": "blocked", "reason": "invalid_text"}
            row = self.store.db.execute("SELECT rev FROM records WHERE id=?", (record_id,)).fetchone()
            if row is None:
                return {"state": "blocked", "reason": "missing_record"}
            revision = row[0]
            request_id = uuid.uuid4().hex
            if not self.ledger.claim(request_id, target.ticket, record_id, revision, target.deadline):
                return {"state": "blocked", "reason": "ledger_claim_rejected"}
            self._used_tickets.add(target.ticket)
            self._active_ticket = target.ticket

        claimed = True
        begun = False
        dispatched = False
        try:
            # 1. Pre-begin validation on the receiver (no text released yet)
            if not self._alive(target):
                self.ledger.cancel_reserved(request_id)
                return {"state": "blocked", "reason": "origin_or_deadline"}
            val = self._rpc_target(target, "validate", {"target": target.wire_dict()}, timeout=1.0)
            if val.get("result") != "ok" or not self._alive(target):
                self.ledger.cancel_reserved(request_id)
                return {"state": "blocked", "reason": val.get("reason", "validate_failed")}

            # 2. Transition ledger to sending and fetch immutable version body
            payload = self.ledger.begin(request_id)
            if not isinstance(payload, str):
                self.ledger.cancel_reserved(request_id)
                return {"state": "blocked", "reason": "begin_rejected"}
            begun = True
            if payload != expected_text or not self._alive(target):
                canceled = self.ledger.cancel_before_dispatch(request_id)
                return {"state": "blocked" if canceled else "uncertain", "reason": "pre_dispatch_abort"}

            # 3. Final validate immediately before dispatch
            val2 = self._rpc_target(target, "validate", {"target": target.wire_dict()}, timeout=0.8)
            if val2.get("result") != "ok" or not self._alive(target):
                canceled = self.ledger.cancel_before_dispatch(request_id)
                return {"state": "blocked" if canceled else "uncertain", "reason": val2.get("reason", "revalidate_failed")}

            # 4. Dispatch commit to receiver. Treat as possibly applied unless receiver proves canceled-before-apply.
            dispatched = True
            remaining = max(0.2, min(2.0, target.deadline - self.clock()))
            reply = self._rpc_target(
                target,
                "commit",
                {"target": target.wire_dict(), "text": payload},
                timeout=remaining,
            )
            outcome = reply.get("result")

            if outcome == "canceled-before-apply":
                # Receiver provably fenced the ticket BEFORE mutating the DOM.
                canceled = self.ledger.cancel_before_dispatch(request_id)
                return {"state": "blocked" if canceled else "uncertain", "reason": reply.get("reason", "canceled-before-apply")}

            # Any other outcome (submitted-unverified, possibly-applied, uncertain, timeout, disconnect)
            # stays uncertain in the ledger and quarantines the connection until explicit resolution.
            self.ledger.finish(request_id, "uncertain")
            with self._lock:
                self._quarantined_connection = target.connection_id
                self._quarantined_ticket = target.ticket
                self._quarantined_request_id = request_id
            return {"state": "uncertain", "reason": outcome or reply.get("error", "unknown"), "request_id": request_id}

        except Exception as exc:
            if dispatched:
                try:
                    self.ledger.finish(request_id, "uncertain")
                except Exception:
                    pass
                with self._lock:
                    self._quarantined_connection = target.connection_id
                    self._quarantined_ticket = target.ticket
                    self._quarantined_request_id = request_id
                return {"state": "uncertain", "reason": f"exception:{type(exc).__name__}", "request_id": request_id}
            if begun:
                try:
                    ok = self.ledger.cancel_before_dispatch(request_id)
                    return {"state": "blocked" if ok else "uncertain", "reason": "exception_before_dispatch"}
                except Exception:
                    return {"state": "uncertain", "reason": "cancel_failed"}
            if claimed:
                try:
                    self.ledger.cancel_reserved(request_id)
                except Exception:
                    pass
            return {"state": "blocked", "reason": f"pre_send_error:{type(exc).__name__}"}
        finally:
            with self._lock:
                if self._active_ticket == target.ticket:
                    self._active_ticket = None

    def release_quarantine_after_resolution(self, request_id: str) -> bool:
        """Release broker quarantine ONLY when the exact quarantined request is resolved."""
        with self._lock:
            if not self._quarantined_request_id or request_id != self._quarantined_request_id:
                return False
            st = self.ledger.status(request_id)
            if st in ("confirmed", "discarded-uncertain", "blocked"):
                self._quarantined_connection = None
                self._quarantined_ticket = None
                self._quarantined_request_id = None
                return True
            return False
