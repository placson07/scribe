"""Additive Phase 2 idea/note capture storage & deterministic EN/TL/Taglish classifier.

Preserves PRAGMA user_version=1 and uses records(kind='capture') so captures are
immune to dictation's days=0 history-off sweep. Zero LLM calls, zero downloads.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from typing import Optional

VALID_INTENTS = frozenset({"inbox", "idea", "task", "reminder", "note"})
VALID_STATUSES = frozenset({"open", "done", "archived"})

_UNCERTAINTY_PATTERNS = (
    r"\bmaybe\b",
    r"\bmight\b",
    r"\bprobably\b",
    r"\bperhaps\b",
    r"\bnot\s+sure\b",
    r"\bunsure\b",
    r"\bpossibly\b",
    r"\bbaka\b",
    r"\bsiguro\b",
    r"\bparang\b",
    r"\bif\b",
    r"\bkung\b",
)

_NEGATION_PATTERNS = (
    r"\bdon['’]?t\b",
    r"\bdo\s+not\b",
    r"\bdidn['’]?t\b",
    r"\bwon['’]?t\b",
    r"\bnot\b",
    r"\bnever\b",
    r"\bcancel\b",
    r"\bhuwag\b",
    r"\bwag\b",
    r"\bhindi\b",
    r"\bdi\b",
)

_REMINDER_PATTERNS = (
    r"\bremind\s+me\b",
    r"\breminder\b",
    r"\bpaalala\b",
    r"\bdon['’]?t\s+forget\b",
    r"\bwag\s+kalimutan\b",
    r"\bhuwag\s+kalimutan\b",
)

_TASK_PATTERNS = (
    r"\btodo\b",
    r"\bto\s+do\b",
    r"\bneed\s+to\b",
    r"\bfollow\s+up\b",
    r"\bsend\b",
    r"\bcheck\b",
    r"\bschedule\b",
    r"\bkailangan\b",
)

_IDEA_PATTERNS = (
    r"\bidea\b",
    r"\bwhat\s+if\b",
    r"\bconcept\b",
    r"\bpaano\s+kung\b",
    r"\bbrainstorm\b",
)

_DEADLINE_RE = re.compile(
    r"\b("
    r"today|tomorrow|bukas|tonight|eod|end\s+of\s+day|"
    r"(?:next\s+)?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+\d{1,2}|"
    r"\d{1,2}(?::\d{2})?\s*(?:am|pm)"
    r")\b",
    re.IGNORECASE,
)

_TAG_KEYWORDS = (
    "oipa",
    "cms",
    "origami",
    "maxicare",
    "nova",
    "meeting",
    "email",
    "jira",
    "dsr",
    "urgent",
)

_FOLLOWUP_RE = re.compile(
    r"\b((?:follow\s+up|check\s+with|ask|ping)\b[^.!?\n]{0,80})",
    re.IGNORECASE,
)


def _matches_any(text: str, patterns: tuple[str, ...]) -> bool:
    return any(re.search(p, text, re.IGNORECASE) for p in patterns)


def _build_title(text: str) -> str:
    clean = " ".join((text or "").strip().split())
    if not clean:
        return "Untitled capture"
    first = re.split(r"(?<=[.!?])\s+|\n", clean, maxsplit=1)[0].strip()
    if len(first) > 72:
        cut = first[:69].rsplit(" ", 1)[0].strip()
        first = (cut if cut else first[:69]).rstrip(",;:") + "..."
    return first or "Untitled capture"


def extract_capture_metadata(text: str) -> dict:
    """Rule-based metadata extractor preserving EN/Tagalog/Taglish, uncertainty & negation."""
    raw = (text or "").strip()
    lower = raw.lower()
    words = re.findall(r"\w+(?:['’]\w+)?", raw)

    # Treat "don't forget" / "wag kalimutan" as reminder triggers, not task-canceling negation.
    neg_scrubbed = re.sub(r"\b(?:don['’]?t\s+forget|(?:hu)?wag\s+kalimutan)\b", " ", lower)
    has_uncertainty = _matches_any(lower, _UNCERTAINTY_PATTERNS)
    has_negation = _matches_any(neg_scrubbed, _NEGATION_PATTERNS)

    is_reminder = _matches_any(lower, _REMINDER_PATTERNS)
    is_task = _matches_any(lower, _TASK_PATTERNS)
    is_idea = _matches_any(lower, _IDEA_PATTERNS)

    needs_review = False
    if is_reminder:
        if has_uncertainty or has_negation:
            intent = "inbox"
            needs_review = True
        else:
            intent = "reminder"
    elif is_task:
        if has_uncertainty or has_negation:
            intent = "inbox"
            needs_review = True
        else:
            intent = "task"
    elif is_idea:
        intent = "idea"
    elif len(words) < 3:
        intent = "inbox"
        needs_review = True
    else:
        intent = "note"

    deadlines: list[str] = []
    seen_dl = set()
    for m in _DEADLINE_RE.finditer(raw):
        val = " ".join(m.group(1).split())
        key = val.lower()
        if key not in seen_dl:
            seen_dl.add(key)
            deadlines.append(val)

    tags = [kw for kw in _TAG_KEYWORDS if re.search(rf"\b{re.escape(kw)}\b", lower)]

    followups: list[str] = []
    seen_fu = set()
    for m in _FOLLOWUP_RE.finditer(raw):
        clause = " ".join(m.group(1).strip(" ,.;:").split())
        if clause and clause.lower() not in seen_fu:
            seen_fu.add(clause.lower())
            followups.append(clause)

    return {
        "title": _build_title(raw),
        "intent": intent,
        "tags": tags,
        "deadlines": deadlines,
        "followups": followups,
        "has_uncertainty": bool(has_uncertainty),
        "has_negation": bool(has_negation),
        "needs_review": bool(needs_review),
    }


def new_capture_record(store, model: str = "Whisper Turbo Q8_0 / transcribe.cpp 0.6.0") -> str:
    """Create a records(kind='capture') row immune to dictation's days=0 sweep."""
    uid = uuid.uuid4().hex
    with store.db:
        store.db.execute(
            "INSERT INTO records(id,kind,created,model) VALUES(?,'capture',?,?)",
            (uid, store.clock(), model),
        )
        store.db.execute("INSERT INTO jobs(id,state) VALUES(?,'recording')", (uid,))
    return uid


class CaptureStore:
    def __init__(self, db, clock=time.time):
        self.db = db
        self.clock = clock
        with self.db:
            self.db.execute(
                """
                CREATE TABLE IF NOT EXISTS captures(
                    record_id TEXT PRIMARY KEY REFERENCES records(id) ON DELETE CASCADE,
                    source TEXT NOT NULL,
                    title TEXT NOT NULL,
                    intent TEXT NOT NULL CHECK(intent IN ('inbox','idea','task','reminder','note')),
                    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','done','archived')),
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    deadlines_json TEXT NOT NULL DEFAULT '[]',
                    followups_json TEXT NOT NULL DEFAULT '[]',
                    has_uncertainty INTEGER NOT NULL DEFAULT 0,
                    has_negation INTEGER NOT NULL DEFAULT 0,
                    needs_review INTEGER NOT NULL DEFAULT 0,
                    created REAL NOT NULL,
                    updated REAL NOT NULL
                )
                """
            )
            self.db.execute("CREATE INDEX IF NOT EXISTS captures_status_idx ON captures(status, intent)")

    def _row_to_dict(self, row, include_versions: bool = False, store=None) -> dict:
        d = {
            "id": row["record_id"],
            "source": row["source"],
            "title": row["title"],
            "intent": row["intent"],
            "status": row["status"],
            "tags": json.loads(row["tags_json"] or "[]"),
            "deadlines": json.loads(row["deadlines_json"] or "[]"),
            "followups": json.loads(row["followups_json"] or "[]"),
            "has_uncertainty": bool(row["has_uncertainty"]),
            "has_negation": bool(row["has_negation"]),
            "needs_review": bool(row["needs_review"]),
            "created": row["created"],
            "updated": row["updated"],
            "preview": row["preview"] if "preview" in row.keys() else "",
        }
        if include_versions and store is not None:
            d["versions"] = store.read(row["record_id"])
        return d

    def save_capture(self, store, record_id: str, source: str, cleaned_text: str) -> dict:
        meta = extract_capture_metadata(cleaned_text)
        now = self.clock()
        with self.db:
            self.db.execute(
                """
                INSERT INTO captures(
                    record_id, source, title, intent, status,
                    tags_json, deadlines_json, followups_json,
                    has_uncertainty, has_negation, needs_review, created, updated
                ) VALUES(?,?,?,?,'open',?,?,?,?,?,?,?,?)
                ON CONFLICT(record_id) DO UPDATE SET
                    source=excluded.source,
                    title=excluded.title,
                    intent=excluded.intent,
                    tags_json=excluded.tags_json,
                    deadlines_json=excluded.deadlines_json,
                    followups_json=excluded.followups_json,
                    has_uncertainty=excluded.has_uncertainty,
                    has_negation=excluded.has_negation,
                    needs_review=excluded.needs_review,
                    updated=excluded.updated
                """,
                (
                    record_id,
                    str(source or "manual")[:32],
                    meta["title"],
                    meta["intent"],
                    json.dumps(meta["tags"]),
                    json.dumps(meta["deadlines"]),
                    json.dumps(meta["followups"]),
                    int(meta["has_uncertainty"]),
                    int(meta["has_negation"]),
                    int(meta["needs_review"]),
                    now,
                    now,
                ),
            )
            self.db.execute("UPDATE jobs SET state='done', error=NULL WHERE id=?", (record_id,))
            self.db.execute("UPDATE records SET finished=? WHERE id=? AND finished IS NULL", (now, record_id))
        return self.get_capture(store, record_id)

    def save_text_capture(self, store, text: str, source: str = "manual", raw_text: Optional[str] = None) -> dict:
        clean = (text or "").strip()
        if not clean:
            raise ValueError("Capture text is empty")
        orig = (raw_text if raw_text is not None else clean).strip() or clean
        uid = new_capture_record(store, model="manual" if source == "manual" else "Whisper Turbo Q8_0 / transcribe.cpp 0.6.0")
        store.queue(uid)
        gen = store.claim(uid)
        store.commit(uid, gen, orig, 0, cleaned_text=clean)
        return self.save_capture(store, uid, source, clean)

    def list_captures(self, status: Optional[str] = None, intent: Optional[str] = None, q: str = "") -> list[dict]:
        clauses = ["1=1"]
        params: list = []
        if status and status != "all":
            if status not in VALID_STATUSES:
                raise ValueError("Invalid status")
            clauses.append("c.status=?")
            params.append(status)
        if intent and intent != "all":
            if intent not in VALID_INTENTS:
                raise ValueError("Invalid intent")
            clauses.append("c.intent=?")
            params.append(intent)
        if q and q.strip():
            like = f"%{q.strip().lower()}%"
            clauses.append("(LOWER(c.title) LIKE ? OR LOWER(COALESCE(v.body,'')) LIKE ? OR LOWER(c.tags_json) LIKE ?)")
            params.extend([like, like, like])
        sql = f"""
            SELECT c.*, COALESCE(v.body,'') AS preview
            FROM captures c
            JOIN records r ON r.id=c.record_id
            LEFT JOIN versions v ON v.record=r.id AND v.revision=r.rev
            WHERE {' AND '.join(clauses)}
            ORDER BY c.created DESC
            LIMIT 200
        """
        rows = self.db.execute(sql, params).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def get_capture(self, store, record_id: str) -> Optional[dict]:
        row = self.db.execute(
            """
            SELECT c.*, COALESCE(v.body,'') AS preview
            FROM captures c
            JOIN records r ON r.id=c.record_id
            LEFT JOIN versions v ON v.record=r.id AND v.revision=r.rev
            WHERE c.record_id=?
            """,
            (record_id,),
        ).fetchone()
        if not row:
            return None
        return self._row_to_dict(row, include_versions=True, store=store)

    def update_capture(
        self,
        store,
        record_id: str,
        title: Optional[str] = None,
        intent: Optional[str] = None,
        status: Optional[str] = None,
        text: Optional[str] = None,
    ) -> Optional[dict]:
        cur = self.db.execute("SELECT * FROM captures WHERE record_id=?", (record_id,)).fetchone()
        if not cur:
            return None
        if text is not None and text.strip():
            row_rev = self.db.execute("SELECT rev FROM records WHERE id=?", (record_id,)).fetchone()
            if row_rev:
                store.edit(record_id, int(row_rev[0]), text.strip())
        new_title = (title.strip()[:72] if isinstance(title, str) and title.strip() else cur["title"])
        new_intent = cur["intent"]
        needs_review = cur["needs_review"]
        if intent is not None:
            if intent not in VALID_INTENTS:
                raise ValueError("Invalid intent")
            new_intent = intent
            if intent != "inbox":
                needs_review = 0
        new_status = cur["status"]
        if status is not None:
            if status not in VALID_STATUSES:
                raise ValueError("Invalid status")
            new_status = status
        with self.db:
            self.db.execute(
                "UPDATE captures SET title=?, intent=?, status=?, needs_review=?, updated=? WHERE record_id=?",
                (new_title, new_intent, new_status, needs_review, self.clock(), record_id),
            )
        return self.get_capture(store, record_id)

    def delete_capture(self, store, record_id: str) -> bool:
        with self.db:
            cur = self.db.execute("DELETE FROM records WHERE id=? AND kind='capture'", (record_id,))
        return cur.rowcount > 0

    def counts(self) -> dict:
        rows = self.db.execute(
            "SELECT intent, COUNT(*) FROM captures WHERE status='open' GROUP BY intent"
        ).fetchall()
        by_intent = {r[0]: int(r[1]) for r in rows}
        total = int(self.db.execute("SELECT COUNT(*) FROM captures").fetchone()[0])
        review = int(self.db.execute("SELECT COUNT(*) FROM captures WHERE status='open' AND needs_review=1").fetchone()[0])
        return {"total": total, "open": sum(by_intent.values()), "needs_review": review, "by_intent": by_intent}
