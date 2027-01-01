"""Personal dictionary. Corrections become terms TinyASR is asked to prefer."""
import difflib
import json
import re
import time
from pathlib import Path

TOKEN = re.compile(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*")
STOPS = {
    "a", "an", "the", "and", "or", "but", "if", "then", "so", "to", "of", "in", "on", "at",
    "for", "from", "with", "as", "by", "is", "am", "are", "was", "were", "be", "been", "being",
    "it", "its", "this", "that", "these", "those", "i", "you", "we", "he", "she", "they", "me",
    "my", "your", "our", "not", "no", "yes", "ok", "okay", "do", "did", "does", "have", "has",
    "had", "will", "would", "can", "could", "should", "just", "about", "into", "over", "after",
    "before", "up", "down", "out", "what", "when", "where", "who", "how", "there", "here",
}
MAX_TERMS = 200


def tokenize(text):
    return TOKEN.findall(text or "")


def _keep(term):
    if not term or term.isdigit():
        return False
    if term.casefold() in STOPS:
        return False
    if len(term) >= 3:
        return True
    return len(term) == 2 and (term.isupper() or any(ch.isdigit() for ch in term))


def corrections(original, edited):
    """Words the edit introduced. Text typed after the dictation is left out."""
    before = tokenize(original)
    after = tokenize(edited)
    matcher = difflib.SequenceMatcher(
        a=[item.casefold() for item in before],
        b=[item.casefold() for item in after],
        autojunk=False,
    )
    found = []
    seen = set()
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal" or tag == "delete":
            continue
        if tag == "insert" and i1 == len(before):
            continue
        chunk = after[j1:j2]
        if len(chunk) > 5:
            continue
        for term in chunk:
            if not _keep(term):
                continue
            key = term.casefold()
            if key in seen:
                continue
            seen.add(key)
            found.append(term)
    return found


class Dictionary:
    def __init__(self, path):
        self.path = Path(path)
        self.rows = []
        self._load()

    def _load(self):
        try:
            data = json.loads(self.path.read_text("utf-8"))
            rows = data.get("terms") if isinstance(data, dict) else None
            self.rows = [row for row in rows or [] if isinstance(row, dict) and row.get("text")]
        except (OSError, ValueError, TypeError):
            self.rows = []

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        payload = {"terms": self.rows[:MAX_TERMS]}
        tmp.write_text(json.dumps(payload, ensure_ascii=False), "utf-8")
        tmp.replace(self.path)

    def list(self):
        return [
            {"text": row["text"], "n": int(row.get("n") or 1), "source": row.get("source") or "edit"}
            for row in self.rows
        ]

    def context(self):
        """Raw text for TinyASR context biasing. Newest terms come first."""
        parts = []
        size = 0
        for row in self.rows:
            text = str(row.get("text") or "").strip()
            if not text:
                continue
            if size + len(text) + 1 > 3500:
                break
            parts.append(text)
            size += len(text) + 1
        return "\n".join(parts)

    def _put(self, term, source):
        key = term.casefold()
        for row in self.rows:
            if str(row.get("text") or "").casefold() == key:
                row["text"] = term
                row["n"] = int(row.get("n") or 1) + 1
                row["at"] = time.time()
                row["source"] = source
                self.rows.remove(row)
                self.rows.insert(0, row)
                return False
        self.rows.insert(0, {"text": term, "n": 1, "source": source, "at": time.time()})
        del self.rows[MAX_TERMS:]
        return True

    def add_manual(self, text):
        term = " ".join(str(text or "").split())
        if not term or len(term) > 80 or not any(ch.isalpha() for ch in term):
            return []
        if len(term.split()) > 6:
            return []
        added = term if self._put(term, "manual") else None
        self._save()
        return [term] if added else []

    def remove(self, text):
        key = " ".join(str(text or "").split()).casefold()
        self.rows = [row for row in self.rows if str(row.get("text") or "").casefold() != key]
        self._save()

    def learn(self, original, edited):
        added = []
        for term in corrections(original, edited):
            if self._put(term, "edit"):
                added.append(term)
        if added or corrections(original, edited):
            self._save()
        return added
