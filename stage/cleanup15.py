"""Deterministic, offline, meaning-preserving text cleanup for Nova Phase 1.5.

Zero external dependencies. Never translates, paraphrases, summarizes, or invents
commitments. Never runs an LLM. Safe fallback to Phase 1.4 whitespace normalization
on any error or empty output.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

CLEANUP_VERSION = "rules-1.5.0"
MODES = ("fast", "balanced", "quality")
STYLES = ("literal", "natural", "polished")
DEFAULT_MODE = "balanced"
DEFAULT_STYLE = "natural"


def normalize_raw(text: str) -> str:
    """Exact Phase 1.4 whitespace and line normalization."""
    return "\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in text.strip().splitlines())


def effective_profile_for(mode: str, style: str) -> tuple[str, bool]:
    """Explicit 3x3 precedence contract.

    Literal always wins (whitespace only across all modes).
    Fast always caps processing depth at basic formatting even if Polished.
    Returns (effective_profile, capped).
    """
    if style == "literal":
        return "whitespace_only", mode != "fast"
    if mode == "fast":
        return "basic_format", style != "natural"
    if mode == "balanced":
        return ("balanced_polished" if style == "polished" else "balanced_natural"), False
    return ("quality_polished" if style == "polished" else "quality_natural"), False


def _validate_choice(value: object, allowed: tuple[str, ...]) -> str:
    if type(value) is not str or value not in allowed:
        raise ValueError("invalid cleanup choice")
    return value


def validate_settings(raw: object) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise ValueError("invalid cleanup settings")
    mode = _validate_choice(raw.get("mode"), MODES)
    style = _validate_choice(raw.get("style"), STYLES)
    return {"mode": mode, "style": style}


class CleanupConfig:
    """Device-local persistence for Phase 1.5 cleanup preferences."""

    def __init__(self, profile: Path):
        self.path = Path(profile) / "cleanup15.json"
        self.mode = DEFAULT_MODE
        self.style = DEFAULT_STYLE
        self.warning: str | None = None
        self.load()

    def load(self) -> None:
        self.mode = DEFAULT_MODE
        self.style = DEFAULT_STYLE
        self.warning = None
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text("utf8"))
            clean_data = validate_settings(data)
            self.mode = clean_data["mode"]
            self.style = clean_data["style"]
        except (ValueError, TypeError, KeyError):
            self.style = "literal"
            self.warning = "invalid_config"
        except OSError:
            self.style = "literal"
            self.warning = "unreadable_config"

    def save(self, raw: object) -> dict:
        clean_data = validate_settings(raw)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf8") as f:
            f.write(json.dumps(clean_data))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)
        self.mode = clean_data["mode"]
        self.style = clean_data["style"]
        self.warning = None
        return self.status()

    def status(self) -> dict:
        eff, capped = effective_profile_for(self.mode, self.style)
        return {
            "mode": self.mode,
            "style": self.style,
            "effective_profile": eff,
            "capped": capped,
            "version": CLEANUP_VERSION,
            "warning": self.warning,
        }


@dataclass
class CleanupResult:
    text: str
    cleanup_version: str = CLEANUP_VERSION
    mode: str = DEFAULT_MODE
    style: str = DEFAULT_STYLE
    effective_profile: str = "balanced_natural"
    capped: bool = False
    rules: dict[str, int] = field(default_factory=dict)
    fallback_reason: str | None = None
    cleanup_ms: float = 0.0

    def metadata(self) -> dict:
        """Privacy-safe metadata: rule IDs and counts only, never transcript text."""
        return {
            "cleanup_version": self.cleanup_version,
            "mode": self.mode,
            "style": self.style,
            "effective_profile": self.effective_profile,
            "capped": self.capped,
            "rules": {str(k): int(v) for k, v in self.rules.items() if type(v) is int and v > 0},
            "fallback_reason": self.fallback_reason,
            "cleanup_ms": self.cleanup_ms,
        }


# ---------------------------------------------------------------------------
# Strict English/Filipino vocabularies for whitelisted self-corrections
# ---------------------------------------------------------------------------

_DAYS = (
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
)
_DAYS_RE = r"(?:" + "|".join(_DAYS) + r")"

_MONTHS = (
    "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december",
)
_MONTHS_RE = r"(?:" + "|".join(_MONTHS) + r")"

_UNITS_MAP = {
    "peso": "php", "pesos": "php", "php": "php", "₱": "php",
    "dollar": "usd", "dollars": "usd", "usd": "usd", "$": "usd",
    "euro": "eur", "euros": "eur", "eur": "eur", "€": "eur",
    "percent": "pct", "%": "pct",
    "box": "box", "boxes": "box",
    "item": "item", "items": "item",
    "hour": "hour", "hours": "hour",
    "minute": "minute", "minutes": "minute",
    "day": "day", "days": "day",
    "week": "week", "weeks": "week",
    "month": "month", "months": "month",
    "kg": "kg", "gram": "g", "grams": "g", "g": "g",
    "km": "km", "gb": "gb", "mb": "mb", "ms": "ms",
}

_CURRENCY_PREFIX_RE = r"(?:₱|\$|€|(?:PHP|USD|EUR)\s*)"
_UNIT_SUFFIX_RE = (
    r"(?:pesos?|PHP|dollars?|USD|euros?|EUR|percent|%|boxes|box|items?|hours?|"
    r"minutes?|days?|weeks?|months?|kg|grams?|km|GB|MB|ms)"
)

_NUM_ONES = (
    r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen)"
)
_NUM_TENS = r"(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)"
_NUM_SCALE = r"(?:hundred|thousand|million|billion)"
_SPOKEN_NUM_WORD = rf"(?:{_NUM_TENS}(?:[-\s]+(?:zero|one|two|three|four|five|six|seven|eight|nine))?|{_NUM_ONES})"
_SPOKEN_NUM_RE = rf"{_SPOKEN_NUM_WORD}(?:\s+{_NUM_SCALE}(?:\s+(?:and\s+)?{_SPOKEN_NUM_WORD})*)*"
_DIGIT_NUM_RE = r"(?:\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)"
_ANY_NUM_RE = rf"(?:{_DIGIT_NUM_RE}|{_SPOKEN_NUM_RE})"

_CUE_EN_RE = r"(?:actually|sorry|i\s+mean)"
_TIME_12H_RE = r"(?:[1-9]|1[0-2])(?::[0-5]\d)?\s*(?:a\.m\.|p\.m\.|am|pm)"
_TIME_24H_RE = r"(?:[01]\d|2[0-3]):[0-5]\d"

# Context guards: refuse correction if immediate surrounding context carries
# negation, uncertainty, condition, or disjunction.
_BEFORE_GUARD_RE = re.compile(
    r"(?:^|[\s,(;:])"
    r"(?:hindi|huwag|wag|wala|walang|di|not|don'?t|won'?t|never|no|"
    r"maybe|might|probably|possibly|perhaps|siguro|baka|yata|parang|"
    r"if|kung|unless|maliban|or|o|either|between|from|mula|kahit)\s+$",
    re.IGNORECASE,
)
_BEFORE_DISJUNCTION_RE = re.compile(
    r"\b(?:or|o|and|at|to|through|thru|hanggang|vs\.?|versus)\s+$",
    re.IGNORECASE,
)
_BEFORE_TIME_DISJUNCTION_RE = re.compile(
    r"\b(?:or|o|and|through|thru|hanggang|vs\.?|versus)\s+$",
    re.IGNORECASE,
)
_AFTER_GUARD_RE = re.compile(
    r"^(?:\s+(?:or|o|maybe|might|probably|possibly|siguro|baka|yata|"
    r"if|kung|unless|not|hindi|huwag|instead|pero|per|lang|only)\b|"
    r"\s*,\s*(?:not|hindi|or|pero|actually|sorry|i\s+mean)\b)",
    re.IGNORECASE,
)
_ANY_CUE_RE = re.compile(r"\b(?:actually|sorry|i\s+mean|scratch\s+that|rather|pala)\b", re.IGNORECASE)

# Precompiled whitelisted correction patterns (matched on immutable original lines)
_DAY_EN_PAT = re.compile(
    rf"\b(?P<left>{_DAYS_RE})\s*,\s*{_CUE_EN_RE}\s*,?\s+(?P<right>{_DAYS_RE})\b",
    re.IGNORECASE,
)
_DAY_TL_PAT = re.compile(
    rf"\b(?P<left>{_DAYS_RE})\s*,\s*ay\s+(?P<right>{_DAYS_RE})\s+pala\b",
    re.IGNORECASE,
)
_MONTH_EN_PAT = re.compile(
    rf"\b(?P<left>{_MONTHS_RE})\s*,\s*{_CUE_EN_RE}\s*,?\s+(?P<right>{_MONTHS_RE})\b",
    re.IGNORECASE,
)
_TIME_12_PAT = re.compile(
    rf"(?<!\w)(?P<left>{_TIME_12H_RE})\s*,\s*{_CUE_EN_RE}\s*,?\s+(?P<right>{_TIME_12H_RE})(?!\w)",
    re.IGNORECASE,
)
_TIME_24_PAT = re.compile(
    rf"(?<!\w)(?P<left>{_TIME_24H_RE})\s*,\s*{_CUE_EN_RE}\s*,?\s+(?P<right>{_TIME_24H_RE})(?!\w)",
    re.IGNORECASE,
)
# Shared trailing unit/currency: "fifteen thousand, sorry, fifty thousand pesos"
_AMOUNT_SHARED_PAT = re.compile(
    rf"(?<!\w)(?P<left>{_ANY_NUM_RE})\s*,\s*{_CUE_EN_RE}\s*,?\s+(?P<right>{_ANY_NUM_RE}\s*{_UNIT_SUFFIX_RE})(?!\w)",
    re.IGNORECASE,
)
# Explicit unit/currency on BOTH sides: canon units must match exactly!
_AMOUNT_PAIRED_PAT = re.compile(
    rf"(?<!\w)(?P<lp>{_CURRENCY_PREFIX_RE})?(?P<ln>{_ANY_NUM_RE})(?:\s*(?P<ls>{_UNIT_SUFFIX_RE}))?"
    rf"\s*,\s*{_CUE_EN_RE}\s*,?\s+"
    rf"(?P<rp>{_CURRENCY_PREFIX_RE})?(?P<rn>{_ANY_NUM_RE})(?:\s*(?P<rs>{_UNIT_SUFFIX_RE}))?(?!\w)",
    re.IGNORECASE,
)

# Standalone lowercase English hesitation sounds ONLY (or Title-case at line start).
# Uppercase acronyms (UM, UH, ERM), measurement units ("10 um"), and Filipino/ambiguous
# tokens (ay, pala, kasi, lang, pa, na, actually, like, ah, eh) are strictly preserved.
_HESITATION_RE = re.compile(
    r"(?:(?<=^)(?:Um+|Uh+|Erm|um+|uh+|erm)|(?<=[\s,.;:])(?:um+|uh+|erm))(?:(?=$)|(?=[\s,.;:!?]))"
)
_WINDOWS_PATH_RE = re.compile(r"(?:[A-Za-z]:\\|\\\\|\./|\.\./)[^\s,;\"')]+")

_QUESTION_STARTS = {
    "who", "what", "when", "where", "why", "how", "is", "are", "was", "were",
    "can", "could", "would", "should", "will", "do", "does", "did", "have", "has",
    "ano", "sino", "kailan", "saan", "bakit", "paano", "alin", "ilan", "may", "mayroon",
}
_QUESTION_END_RE = re.compile(r"\b(?:ba|di\s+ba|hindi\s+ba|right|okay|ok)\s*$", re.IGNORECASE)
_NO_CAP_ABBREV_RE = re.compile(
    r"(?:e\.g\.|i\.e\.|etc\.|vs\.|mr\.|mrs\.|ms\.|dr\.|a\.m\.|p\.m\.)$",
    re.IGNORECASE,
)
_URL_OR_PATH_RE = re.compile(r"(?:https?://|www\.|@|[/\\])", re.IGNORECASE)


def _bump(rules: dict[str, int], key: str, delta: int = 1) -> None:
    if delta > 0:
        rules[key] = rules.get(key, 0) + delta


def _canon_unit(prefix: str | None, suffix: str | None) -> str | None:
    p = (prefix or "").strip().lower()
    s = (suffix or "").strip().lower()
    if p and s:
        if _UNITS_MAP.get(p) != _UNITS_MAP.get(s):
            return None
        return _UNITS_MAP.get(p)
    tok = p or s
    return _UNITS_MAP.get(tok) if tok else None


def _is_plain_word_for_cap(token: str) -> bool:
    if not token or not token[0].isascii() or not token[0].islower():
        return False
    if _URL_OR_PATH_RE.search(token):
        return False
    # Preserve identifiers like iPhone, eBay, macOS, snake_case, foo.bar
    core = token.rstrip(".,;:!?)\"'")
    if any(c in core for c in "._/\\@:"):
        return False
    if any(c.isupper() for c in core[1:]):
        return False
    return core[0].isalpha()


def _cap_line_start(line: str, rules: dict[str, int]) -> str:
    m = re.match(r"^(\s*[\"'(]*)(\S+)", line)
    if not m:
        return line
    prefix, tok = m.group(1), m.group(2)
    if _is_plain_word_for_cap(tok):
        _bump(rules, "sentence_cap")
        return prefix + tok[0].upper() + tok[1:] + line[m.end(2):]
    return line


def _numeric_boundary_safe(line: str, start: int, end: int) -> bool:
    """Reject numeric spans that are part of signed values, fractions, ranges, ratios, or times."""
    if start > 0:
        prev = line[start - 1]
        if prev in "-+−/:.\\0123456789":
            return False
        before = line[:start]
        if re.search(r"(?:\d\s*[-/:+−]|\b\d{1,2}:\d{2})$", before):
            return False
        if re.search(r"(?:^|[\s,(;:])[-+−]$", before):
            return False
    if end < len(line):
        nxt = line[end]
        if nxt in "-+−/:\\0123456789":
            return False
        if nxt == "." and end + 1 < len(line) and (line[end + 1].isdigit() or line[end + 1] == "."):
            return False
    return True


def _context_safe(line: str, start: int, end: int, full_match: str, is_time: bool = False, is_amount: bool = False) -> bool:
    # Check surrounding text on immutable original line
    if (is_amount or is_time) and not _numeric_boundary_safe(line, start, end):
        return False
    before = line[:start]
    after = line[end:]
    if _BEFORE_GUARD_RE.search(before):
        return False
    disj_re = _BEFORE_TIME_DISJUNCTION_RE if is_time else _BEFORE_DISJUNCTION_RE
    if disj_re.search(before):
        return False
    if _AFTER_GUARD_RE.search(after):
        return False
    # Reject chained cues inside the matched span (expect exactly 1 cue marker)
    cues = _ANY_CUE_RE.findall(full_match)
    if len(cues) != 1:
        return False
    # Also ensure the token right before the match isn't part of a compound list/range
    if re.search(r"\b(?:from|between|mula)\b[^.!?;,\n]*\b(?:to|and|at|hanggang)\s*$", before, re.IGNORECASE):
        return False
    return True


def _apply_self_corrections(line: str, rules: dict[str, int]) -> str:
    """Apply strictly whitelisted self-corrections using immutable original offsets."""
    # Fast path: skip regex scans if no correction cue word appears on the line.
    if not _ANY_CUE_RE.search(line):
        return line

    candidates: list[tuple[int, int, str, str]] = []

    def add(start: int, end: int, replacement: str, rule_id: str, full_match: str) -> None:
        if _context_safe(
            line,
            start,
            end,
            full_match,
            is_time=(rule_id == "self_correction_time"),
            is_amount=(rule_id == "self_correction_amount"),
        ):
            candidates.append((start, end, replacement, rule_id))
        else:
            _bump(rules, "ambiguous_correction_kept")

    for pat, rule_id in (
        (_DAY_EN_PAT, "self_correction_day"),
        (_DAY_TL_PAT, "self_correction_day_tl"),
        (_MONTH_EN_PAT, "self_correction_month"),
        (_TIME_12_PAT, "self_correction_time"),
        (_TIME_24_PAT, "self_correction_time"),
    ):
        for m in pat.finditer(line):
            left, right = m.group("left"), m.group("right")
            # Preserve identical-value no-op
            if left.lower() == right.lower():
                _bump(rules, "ambiguous_correction_kept")
                continue
            add(m.start(), m.end(), right, rule_id, m.group(0))

    for m in _AMOUNT_PAIRED_PAT.finditer(line):
        lu = _canon_unit(m.group("lp"), m.group("ls"))
        ru = _canon_unit(m.group("rp"), m.group("rs"))
        has_any_unit = any(m.group(g) for g in ("lp", "ls", "rp", "rs"))
        if not has_any_unit:
            # Bare numbers without units/currency are too ambiguous to auto-resolve.
            continue
        if lu and ru and lu == ru:
            rp = m.group("rp") or ""
            rn = m.group("rn")
            rs = f" {m.group('rs')}" if m.group("rs") else ""
            # Preserve original spacing between prefix and number
            right_text = line[m.start("rp") if m.group("rp") else m.start("rn"):m.end()]
            if m.group("ln").lower() == rn.lower():
                _bump(rules, "ambiguous_correction_kept")
                continue
            add(m.start(), m.end(), right_text, "self_correction_amount", m.group(0))
        elif lu is None and ru is not None and not m.group("lp") and not m.group("ls"):
            # Shared trailing unit case: "fifteen thousand, sorry, fifty thousand pesos"
            if _AMOUNT_SHARED_PAT.fullmatch(m.group(0)):
                right_text = m.group("rn") + (" " + m.group("rs") if m.group("rs") else "")
                # Preserve exact original spacing for the right span
                right_text = line[m.start("rn"):m.end()]
                if m.group("ln").lower() == m.group("rn").lower():
                    _bump(rules, "ambiguous_correction_kept")
                    continue
                add(m.start(), m.end(), right_text, "self_correction_amount", m.group(0))
            else:
                _bump(rules, "ambiguous_correction_kept")
        else:
            # Mismatched units (e.g., pesos vs dollars) or partial unit -> preserve!
            _bump(rules, "ambiguous_correction_kept")

    if not candidates:
        return line

    # Reject any overlapping candidates rather than guessing precedence.
    candidates.sort(key=lambda c: (c[0], c[1]))
    kept: list[tuple[int, int, str, str]] = []
    overlap_idx: set[int] = set()
    for i in range(len(candidates)):
        for j in range(i + 1, len(candidates)):
            if candidates[j][0] < candidates[i][1]:
                # Exact duplicate span from two patterns: prefer the first match only if identical replacement
                if (candidates[i][0], candidates[i][1], candidates[i][2]) == (
                    candidates[j][0], candidates[j][1], candidates[j][2]
                ):
                    overlap_idx.add(j)
                else:
                    overlap_idx.add(i)
                    overlap_idx.add(j)
            else:
                break
    for i, c in enumerate(candidates):
        if i not in overlap_idx:
            kept.append(c)

    if not kept:
        _bump(rules, "ambiguous_correction_kept")
        return line

    # Reject chained corrections inside the same sentence (two edits separated only by cue/comma)
    if len(kept) > 1:
        for i in range(len(kept) - 1):
            between = line[kept[i][1]:kept[i + 1][0]]
            if not re.search(r"[.!?;\n]", between):
                _bump(rules, "ambiguous_correction_kept")
                return line

    out = line
    for start, end, replacement, rule_id in reversed(kept):
        out = out[:start] + replacement + out[end:]
        _bump(rules, rule_id)
    return out


def _line_has_actionable_correction(line: str) -> bool:
    probe: dict[str, int] = {}
    return _apply_self_corrections(line, probe) != line


def _remove_hesitations(line: str, rules: dict[str, int]) -> str:
    """Remove only standalone lowercase English hesitation sounds (um, uh, erm).

    Protects uppercase acronyms (UM, UH, ERM), measurement units ("10 um"), and
    refuses removals that would expose a newly actionable self-correction on a
    subsequent pass (preserving idempotency).
    """
    if not _HESITATION_RE.search(line):
        return line

    removed = 0
    def _lead(m: re.Match) -> str:
        nonlocal removed
        removed += 1
        return ""

    out = re.sub(r"^\s*(?:Um+|Uh+|Erm|um+|uh+|erm)\s*[,;:]?\s+", _lead, line)
    out, n2 = re.subn(r",\s*(?:um+|uh+|erm)\s*,", ",", out)
    removed += n2
    def _mid(m: re.Match) -> str:
        nonlocal removed
        before = out[:m.start()]
        if re.search(r"\d\s*$", before):
            return m.group(0)
        removed += 1
        return " "
    out = re.sub(r"(?:\s*,)?\s+(?:um+|uh+|erm)(?:\s*,)?(?=\s)", _mid, out)
    def _trail(m: re.Match) -> str:
        nonlocal removed
        before = out[:m.start()]
        if re.search(r"\d\s*$", before):
            return m.group(0)
        removed += 1
        return ""
    out = re.sub(r"(?:\s*,)?\s+(?:um+|uh+|erm)(?=[.!?]?$)", _trail, out)
    if not out.strip() or not removed:
        return line
    out = re.sub(r"[ \t]+", " ", out).strip()
    out = re.sub(r"\s+([,;:.!?])", r"\1", out)
    out = re.sub(r",{2,}", ",", out)
    if _line_has_actionable_correction(out):
        _bump(rules, "ambiguous_correction_kept")
        return line
    _bump(rules, "filler_hesitation_removed", removed)
    return out


def _punct_spacing(line: str, rules: dict[str, int]) -> str:
    orig = line
    # Remove spaces before common punctuation (preserving ellipses and leading indentation already stripped)
    out = re.sub(r"[ \t]+([,;:.!?)])", r"\1", line)
    out = re.sub(r"(\()[ \t]+", r"\1", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    if out != orig:
        _bump(rules, "punct_spacing")
    return out


def _fix_comma_space(line: str, rules: dict[str, int]) -> str:
    # Ensure a space after comma before ASCII letter (never touches 1,250 or URLs)
    if "," not in line or _URL_OR_PATH_RE.search(line) or _WINDOWS_PATH_RE.search(line):
        return line
    out, n = re.subn(r",([A-Za-z])", r", \1", line)
    if n:
        _bump(rules, "comma_spacing", n)
    return out


def _fix_mixed_terminal_punct(line: str, rules: dict[str, int]) -> str:
    orig = line
    # Protect paths and URLs from punctuation rewriting (e.g. C:\a\..\b).
    placeholders: dict[str, str] = {}
    def _stash(m: re.Match) -> str:
        key = f"\x00P{len(placeholders)}\x00"
        placeholders[key] = m.group(0)
        return key
    safe = _WINDOWS_PATH_RE.sub(_stash, line)
    safe = re.sub(r"https?://\S+", _stash, safe, flags=re.IGNORECASE)
    safe = re.sub(r"!{2,}", "!", safe)
    safe = re.sub(r"\?{2,}", "?", safe)
    safe = re.sub(r"(?<!\.)\.\.(?!\.)", ".", safe)
    safe = re.sub(r",\.", ".", safe)
    safe = re.sub(r"\.,", ".", safe)
    for key, val in placeholders.items():
        safe = safe.replace(key, val)
    if safe != orig:
        _bump(rules, "punct_cleanup")
    return safe


def _capitalize_after_sentence_end(line: str, rules: dict[str, int]) -> str:
    if not any(ch in line for ch in ".!?"):
        return line

    def repl(m: re.Match) -> str:
        before_end = line[max(0, m.start() - 12):m.start() + 1]
        if _NO_CAP_ABBREV_RE.search(before_end):
            return m.group(0)
        tok = m.group(2)
        if _is_plain_word_for_cap(tok):
            _bump(rules, "sentence_cap")
            return m.group(1) + tok[0].upper() + tok[1:]
        return m.group(0)

    return re.sub(r"([.!?]\s+)(\S+)", repl, line)


def _trim_orphan_edge_commas(line: str, rules: dict[str, int]) -> str:
    orig = line
    out = re.sub(r"^,\s*", "", line)
    out = re.sub(r",\s*$", "", out)
    if out != orig and out.strip():
        _bump(rules, "orphan_comma_trimmed")
        return out
    return orig


def _maybe_add_terminal_period(line: str, rules: dict[str, int]) -> str:
    if not line or line[-1] in ".!?:;…)\"'":
        return line
    if line.endswith(","):
        return line
    if _URL_OR_PATH_RE.search(line) or re.match(r"^(?:[-*•]|\d+[.)])\s", line):
        return line
    words = line.split()
    if len(words) < 3:
        return line
    first = re.sub(r"[^a-z]", "", words[0].lower())
    if first in _QUESTION_STARTS or _QUESTION_END_RE.search(line):
        return line
    _bump(rules, "terminal_period")
    return line + "."


def _clean_line(line: str, eff: str, rules: dict[str, int]) -> str:
    if not line:
        return line

    # 1. Basic formatting (all non-literal profiles)
    out = _punct_spacing(line, rules)
    if eff == "basic_format":
        return _cap_line_start(out, rules)

    # 2. Balanced & Quality: narrow whitelisted self-corrections on immutable offsets
    #    (run BEFORE filler/casing edits so token positions stay exact)
    out = _apply_self_corrections(out, rules)

    # 3. Unambiguous English hesitation sounds only (um/uh/erm)
    out = _remove_hesitations(out, rules)
    out = _punct_spacing(out, rules)

    # 4. Quality-only validated punctuation/sentence checks
    if eff in ("quality_natural", "quality_polished"):
        out = _fix_mixed_terminal_punct(out, rules)
        out = _fix_comma_space(out, rules)
        out = _capitalize_after_sentence_end(out, rules)

    # 5. Polished surface formatting (Balanced Polished & Quality Polished)
    if eff in ("balanced_polished", "quality_polished"):
        out = _trim_orphan_edge_commas(out, rules)
        out = _fix_comma_space(out, rules)
        out = _capitalize_after_sentence_end(out, rules)
        out = _maybe_add_terminal_period(out, rules)

    out = _cap_line_start(out, rules)
    return out


def clean(raw_text: str, mode: str = DEFAULT_MODE, style: str = DEFAULT_STYLE, warning: str | None = None) -> CleanupResult:
    """Clean raw ASR text deterministically using explicit mode/style precedence."""
    t0 = time.perf_counter()
    if not isinstance(raw_text, str):
        ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return CleanupResult(
            text="",
            mode=DEFAULT_MODE,
            style=DEFAULT_STYLE,
            effective_profile="fallback",
            capped=False,
            fallback_reason="invalid_input",
            cleanup_ms=ms,
        )

    eff_mode = mode if mode in MODES else DEFAULT_MODE
    eff_style = style if style in STYLES else ("literal" if warning else DEFAULT_STYLE)
    fallback_cfg = warning or ("invalid_config" if (mode not in MODES or style not in STYLES) else None)
    if warning:
        eff_style = "literal"
    eff, capped = effective_profile_for(eff_mode, eff_style)
    norm = normalize_raw(raw_text)

    if not norm:
        ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return CleanupResult(
            text="",
            mode=eff_mode,
            style=eff_style,
            effective_profile=eff,
            capped=capped,
            fallback_reason="empty_input",
            cleanup_ms=ms,
        )

    if eff == "whitespace_only":
        ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return CleanupResult(
            text=norm,
            mode=eff_mode,
            style=eff_style,
            effective_profile=eff,
            capped=capped,
            rules={},
            fallback_reason=fallback_cfg,
            cleanup_ms=ms,
        )

    rules: dict[str, int] = {}
    try:
        lines = norm.splitlines()
        cleaned_lines = [_clean_line(line, eff, rules) for line in lines]
        cleaned = "\n".join(cleaned_lines)
        if not isinstance(cleaned, str) or not cleaned.strip():
            ms = round((time.perf_counter() - t0) * 1000.0, 3)
            return CleanupResult(
                text=norm,
                mode=eff_mode,
                style=eff_style,
                effective_profile=eff,
                capped=capped,
                rules={},
                fallback_reason="empty_output",
                cleanup_ms=ms,
            )
        ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return CleanupResult(
            text=cleaned,
            mode=eff_mode,
            style=eff_style,
            effective_profile=eff,
            capped=capped,
            rules=rules,
            fallback_reason=fallback_cfg,
            cleanup_ms=ms,
        )
    except Exception:
        # Never leak raw exception messages or transcript fragments into fallback metadata.
        ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return CleanupResult(
            text=norm,
            mode=eff_mode,
            style=eff_style,
            effective_profile=eff,
            capped=capped,
            rules={},
            fallback_reason="rule_error",
            cleanup_ms=ms,
        )
