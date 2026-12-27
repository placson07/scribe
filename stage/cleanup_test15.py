"""Phase 1.5 cleanup, meaning-preservation, config, and storage compatibility tests.

Zero private audio or transcripts. Uses isolated temporary directories only.
Saves aggregate JSON results to work/cleanup15-results.json.
"""
from __future__ import annotations

import json
import os
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import cleanup15 as c15
import controls15
import storage14
import storage15

MODES = c15.MODES
STYLES = c15.STYLES
ALL_COMBOS = [(m, s) for m in MODES for s in STYLES]


def _nearest_p95(vals):
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = max(0, int(round(0.95 * len(s) + 0.499999)) - 1)
    return s[min(idx, len(s) - 1)]


# ---------------------------------------------------------------------------
# 1. Positive self-correction fixtures (prevent a no-op engine from passing)
# ---------------------------------------------------------------------------
POSITIVE_CORRECTIONS = [
    ("Thursday, actually Friday", "Friday", "self_correction_day"),
    ("Let's meet on Thursday, actually Friday at the office.", "Let's meet on Friday at the office.", "self_correction_day"),
    ("monday, sorry, tuesday", "Tuesday", "self_correction_day"),
    ("Deadline is Wednesday, I mean, Friday.", "Deadline is Friday.", "self_correction_day"),
    ("Thursday, ay Friday pala", "Friday", "self_correction_day_tl"),
    ("Magkita tayo sa Thursday, ay Friday pala.", "Magkita tayo sa Friday.", "self_correction_day_tl"),
    ("March, actually April", "April", "self_correction_month"),
    ("Launch in January, sorry, February.", "Launch in February.", "self_correction_month"),
    ("fifteen thousand, sorry, fifty thousand pesos", "Fifty thousand pesos", "self_correction_amount"),
    ("Budget is ₱15,000, sorry, ₱50,000.", "Budget is ₱50,000.", "self_correction_amount"),
    ("Total is 10 boxes, actually 12 boxes.", "Total is 12 boxes.", "self_correction_amount"),
    ("Call at 2:30 PM, sorry, 3:00 PM.", "Call at 3:00 PM.", "self_correction_time"),
    ("Move standup to 9 am, actually 10 am.", "Move standup to 10 am.", "self_correction_time"),
    ("Check at 14:00, I mean 15:30.", "Check at 15:30.", "self_correction_time"),
]

# ---------------------------------------------------------------------------
# 2. Balanced synthetic EN / TL / Taglish meaning-preservation suite (>=120)
#    Each entry: (lang, text, required_substrings, forbidden_substrings)
#    If required_substrings is None, exact normalized text (modulo edge cap/.)
#    must keep EVERY content token intact.
# ---------------------------------------------------------------------------
EN_CASES = [
    ("not approved yet", ["not", "approved", "yet"], []),
    ("Do not send the invoice today.", ["Do not", "send", "invoice", "today"], []),
    ("We won't ship until Monday.", ["won't", "ship", "until", "Monday"], []),
    ("Never delete the original audio.", ["Never", "delete", "original", "audio"], []),
    ("maybe next Monday", ["maybe", "next", "Monday"], []),
    ("If approved, proceed with phase two.", ["If approved", "proceed", "phase two"], []),
    ("Unless the budget drops, keep four threads.", ["Unless", "budget", "four threads"], []),
    ("Probably around 3:15 PM tomorrow.", ["Probably", "3:15 PM", "tomorrow"], []),
    ("Might need another two weeks.", ["Might", "two weeks"], []),
    ("₱1,250 per box, not per item", ["₱1,250", "per box", "not", "per item"], []),
    ("fifteen thousand pesos, sorry, fifty dollars", ["fifteen thousand pesos", "sorry", "fifty dollars"], []),
    ("Thursday or Friday, actually Friday might work", ["Thursday or Friday", "actually", "Friday might work"], []),
    ("10 boxes, actually 12 items", ["10 boxes", "actually", "12 items"], []),
    ("₱1,250, sorry, 1,500", ["₱1,250", "sorry", "1,500"], []),
    ("From Monday to Wednesday, actually wait.", ["Monday", "Wednesday", "actually", "wait"], []),
    ("Between 9 am and 11 am, sorry, check again.", ["9 am", "11 am", "sorry", "check again"], []),
    ("3 pm, sorry, 3 items left.", ["3 pm", "sorry", "3 items"], []),
    ("Not Thursday, actually Friday.", ["Not Thursday", "actually", "Friday"], []),
    ("Maybe Monday, actually Tuesday?", ["Maybe Monday", "actually", "Tuesday"], []),
    ("No changes were promised to Ben.", ["No changes", "promised", "Ben"], []),
    ("We only discussed it; nothing was decided.", ["only discussed", "nothing was decided"], []),
    ("Send it to Maria, not Mark.", ["Maria", "not Mark"], []),
    ("Rate is $45.50 per hour.", ["$45.50", "per hour"], []),
    ("Budget cap is EUR 2,000 for Q1.", ["EUR 2,000", "Q1"], []),
    ("Latency target is 326.5 ms median.", ["326.5 ms", "median"], []),
    ("Use storage15.py and keep PRAGMA user_version=1.", ["storage15.py", "PRAGMA", "user_version=1"], []),
    ("Visit https://example.com/a,b?x=1 for details.", ["https://example.com/a,b?x=1"], []),
    ("iPhone 16 Pro and macOS settings stay untouched.", ["iPhone", "macOS", "untouched"], []),
    ("Very very careful with the migration script.", ["very careful", "migration script"], []),
    ("No, no, keep the previous version.", ["No, no", "previous version"], []),
    ("Actually, I prefer Shift + Z.", ["Actually", "Shift + Z"], []),
    ("Like I said, zero downloads are allowed.", ["Like I said", "zero downloads"], []),
    ("Sorry, I missed the call earlier.", ["Sorry", "missed", "call"], []),
    ("Thursday, actually Friday, I mean Monday.", ["Thursday", "Friday", "Monday"], []),
    ("Monday, actually Monday.", ["Monday, actually Monday"], []),
    ("Wait, we should check e.g. memory and disk.", ["e.g.", "memory", "disk"], []),
    ("Meeting notes: Dr. Santos arrived at 10 a.m. early.", ["Dr. Santos", "10 a.m."], []),
    ("Wait... keep the pause intact.", ["Wait...", "pause intact"], []),
    ("Zero of nine responses passed schema check.", ["Zero", "nine", "schema check"], []),
    ("Who approved the Manila pilot?", ["Who approved", "Manila pilot"], []),
    ("Should we keep Whisper Turbo Q8_0?", ["Should we keep", "Whisper Turbo Q8_0"], []),
    ("Please review, nothing is sent automatically.", ["Please review", "nothing is sent automatically"], []),
    # Audit F01 adversarial numeric boundary cases
    ("-10 kg, sorry, 20 kg", ["-10 kg", "20 kg"], []),
    ("1/2 kg, sorry, 3 kg", ["1/2 kg", "3 kg"], []),
    ("5-10 days, sorry, 12 days", ["5-10 days", "12 days"], []),
    ("10:30, sorry, 11 hours", ["10:30", "11 hours"], []),
    # Audit F04 acronym, unit, and idempotency cases
    ("Send the UM report", ["UM report"], []),
    ("Contact ERM tomorrow", ["ERM tomorrow"], []),
    ("The measurement is 10 um", ["10 um"], []),
    ("UH is closed today", ["UH is closed"], []),
    ("Monday, uh, actually Friday", ["Monday", "actually Friday"], []),
    # Audit P2 path protection under Quality punctuation cleanup
    (r"Open C:\a\..\b before running.", [r"C:\a\..\b"], []),
]

TL_CASES = [
    ("Hindi ko pa gagawin", ["Hindi", "pa", "gagawin"], []),
    ("Huwag muna ipadala ang mensahe.", ["Huwag", "muna", "ipadala", "mensahe"], []),
    ("Walang desisyon sa pulong kanina.", ["Walang", "desisyon", "pulong"], []),
    ("Di pa sigurado kung matutuloy bukas.", ["Di", "pa", "sigurado", "kung", "bukas"], []),
    ("Baka sa susunod na Lunes na lang.", ["Baka", "Lunes", "na lang"], []),
    ("Siguro mga limang libong piso ang gastos.", ["Siguro", "limang libong piso", "gastos"], []),
    ("Kung aprubado, saka natin simulan.", ["Kung aprubado", "simulan"], []),
    ("Maliban kung may bagong utos mula sa opisina.", ["Maliban kung", "utos", "opisina"], []),
    ("araw-araw, isa-isa, pag-uusapan", ["araw-araw", "isa-isa", "pag-uusapan"], []),
    ("Tama-tama lang ang oras natin.", ["Tama-tama", "lang", "oras"], []),
    ("Dahan-dahan sa pagbaba ng hagdan.", ["Dahan-dahan", "pagbaba"], []),
    ("Sama-sama tayong magsusuri ng datos.", ["Sama-sama", "datos"], []),
    ("Sabay-sabay silang umalis kanina.", ["Sabay-sabay", "umalis"], []),
    ("Hindi ko alam kasi wala pa ang ulat.", ["Hindi", "alam", "kasi", "wala pa", "ulat"], []),
    ("Eh kasi kailangan pang kumpirmahin.", ["Eh kasi", "kailangan", "kumpirmahin"], []),
    ("Ah ganun pala ang nangyari.", ["Ah ganun pala", "nangyari"], []),
    ("Ay, mali pala ang petsa sa papel.", ["Ay", "mali pala", "petsa"], []),
    ("Siya lang ang may hawak ng susi.", ["lang", "hawak", "susi"], []),
    ("Naibalik na ba ang lumang kopya?", ["Naibalik na ba", "lumang kopya"], []),
    ("Kailan natin sisimulan ang susunod na yugto?", ["Kailan", "susunod na yugto"], []),
    ("Saan ilalagay ang mga reserbang kagamitan?", ["Saan", "reserbang kagamitan"], []),
    ("Bakit hindi pa tapos ang pagsusuri?", ["Bakit hindi pa", "tapos", "pagsusuri"], []),
    ("Paano natin babawiin ang nawalang oras?", ["Paano", "nawalang oras"], []),
    ("Ano ang napagkasunduan nina Ana at Ben?", ["Ano", "Ana", "Ben"], []),
    ("₱500 bawat kahon, hindi bawat piraso.", ["₱500", "bawat kahon", "hindi bawat piraso"], []),
    ("Wag mong galawin ang mga lumang tala.", ["Wag", "galawin", "lumang tala"], []),
    ("Mula Lunes hanggang Miyerkules ang palugit.", ["Lunes", "Miyerkules", "palugit"], []),
    ("Tiyak na hindi pa ito pinal.", ["hindi pa", "pinal"], []),
    ("Yata may kulang sa bilang ng mga kahon.", ["Yata", "kulang", "kahon"], []),
    ("Hindi naman ibig sabihin na bawal na.", ["Hindi naman", "bawal na"], []),
    ("Oo, pero kailangan ng pirmadong pahintulot.", ["Oo", "pero", "pahintulot"], []),
    ("Iwanan muna ang orihinal na rekord.", ["Iwanan muna", "orihinal", "rekord"], []),
    ("Paki-tsek kung may iba pang tanong.", ["Paki-tsek", "kung", "iba pang tanong"], []),
    ("Dapat malinaw ang pagkakasulat ng halaga.", ["malinaw", "halaga"], []),
    ("Hindi lang isa, tatlo ang kailangan.", ["Hindi lang isa", "tatlo"], []),
    ("Bukas na natin ituloy ang usapan.", ["Bukas", "ituloy", "usapan"], []),
    ("Wala akong ipinangakong petsa.", ["Wala", "ipinangakong petsa"], []),
    ("Sa ngayon, mananatili itong nakabukas.", ["ngayon", "nakabukas"], []),
    ("Huwag kalimutan ang pangalan ng kliyente.", ["Huwag kalimutan", "pangalan", "kliyente"], []),
    ("Isang libo at dalawang daang piso.", ["Isang libo", "dalawang daang piso"], []),
]

TAGLISH_CASES = [
    ("Hindi Thursday, Friday pala", ["Hindi", "Thursday", "Friday pala"], []),
    ("Hindi pa final yung budget sa Manila pilot.", ["Hindi pa", "final", "budget", "Manila pilot"], []),
    ("Baka next Monday na lang natin i-deploy.", ["Baka", "next Monday", "na lang", "i-deploy"], []),
    ("Siguro PHP 45,000 lang muna, hindi 50,000.", ["Siguro", "PHP 45,000", "hindi 50,000"], []),
    ("Kung okay kay Luis, proceed tayo sa Tuesday.", ["Kung okay", "Luis", "proceed", "Tuesday"], []),
    ("Wait lang, ₱1,250 per box yun, hindi per item.", ["Wait lang", "₱1,250", "per box", "hindi per item"], []),
    ("Ay, wala pang reviewer assigned for this doc.", ["Ay", "wala pang", "reviewer", "doc"], []),
    ("Parang risky pa yung change na yan.", ["Parang", "risky", "change"], []),
    ("Huwag i-overwrite yung manual edit ni user.", ["Huwag", "i-overwrite", "manual edit"], []),
    ("Naka-save na sa local SQLite, walang cloud upload.", ["local SQLite", "walang cloud upload"], []),
    ("Eh kasi on battery pa yung ASUS laptop.", ["Eh kasi", "battery", "ASUS laptop"], []),
    ("Di pa confirmed kung 4B or 9B ang gagamitin.", ["Di pa", "confirmed", "4B", "9B"], []),
    ("Paki-check yung Shift + Z shortcut conflict.", ["Paki-check", "Shift + Z", "shortcut conflict"], []),
    ("May 12 stores lang muna, hindi nationwide.", ["12 stores", "hindi nationwide"], []),
    ("Yung deadline ay Thursday, pero baka ma-move.", ["Thursday", "baka", "ma-move"], []),
    ("Hindi ko sinabing approved na yung PR.", ["Hindi", "approved", "PR"], []),
    ("Pwede mo bang i-verify yung SHA-256 hash?", ["Pwede", "i-verify", "SHA-256"], []),
    ("Keep it local lang, no automatic sending.", ["local lang", "no automatic sending"], []),
    ("Sorry pero hindi ako nag-commit ng Monday.", ["Sorry", "hindi", "Monday"], []),
    ("Maybe Thursday, ay Friday pala, depende pa.", ["Maybe", "Thursday", "Friday pala", "depende pa"], []),
    ("Hindi Thursday, ay Friday pala.", ["Hindi Thursday", "Friday pala"], []),
    ("Thursday or Friday, ay Friday pala.", ["Thursday or Friday", "Friday pala"], []),
    ("Ok lang yung delay, basta zero lost recordings.", ["Ok lang", "zero lost recordings"], []),
    ("Tapos na yung v1 Original, huwag galawin.", ["v1 Original", "huwag galawin"], []),
    ("Yung CPU fallback nasa 12.6 seconds, masyadong mabagal.", ["CPU fallback", "12.6 seconds"], []),
    ("Dapat araw-araw chine-check yung pending queue.", ["araw-araw", "pending queue"], []),
    ("Sabay-sabay na ba yung update ng both laptops?", ["Sabay-sabay", "both laptops"], []),
    ("Sabi ni Bea, wait lang daw sa supplier quote.", ["Bea", "wait lang", "supplier quote"], []),
    ("Walang deadline na binanggit si Ben.", ["Walang deadline", "Ben"], []),
    ("Kasi if approved na, saka natin i-merge.", ["Kasi", "if approved", "i-merge"], []),
    ("Maliban kung low memory, GPU pa rin ang default.", ["Maliban kung", "low memory", "GPU"], []),
    ("Baka 3 pm, actually 4 items lang pala.", ["Baka", "3 pm", "4 items"], []),
    ("Php 15,000, sorry, USD 500 yung quote.", ["Php 15,000", "USD 500"], []),
    ("Check natin yung api_key_name format, wag palitan.", ["api_key_name", "wag palitan"], []),
    ("No, hindi pa ready for release si Phase 1.5.", ["No", "hindi pa", "Phase 1.5"], []),
    ("Ah, siguro Literal mode muna pag nagco-code.", ["Ah", "siguro", "Literal mode"], []),
    ("Okay na yung 57 checks, pero live mic test pending.", ["57 checks", "live mic test pending"], []),
    ("Pala, Tuesday yung holiday, hindi Monday.", ["Pala", "Tuesday", "hindi Monday"], []),
    ("Ito yung exact quote: \"hindi pa aprubado\".", ['"hindi pa aprubado"'], []),
    ("I-retry lang yung failed take, wag i-delete.", ["I-retry", "failed take", "wag i-delete"], []),
]

ALL_PRESERVATION = (
    [("en", t, req, forb) for t, req, forb in EN_CASES]
    + [("tl", t, req, forb) for t, req, forb in TL_CASES]
    + [("mix", t, req, forb) for t, req, forb in TAGLISH_CASES]
)
assert len(ALL_PRESERVATION) >= 120, len(ALL_PRESERVATION)


def test_precedence_and_literal():
    raw = "  um,   Thursday,   actually   Friday   at  2:30 PM  "
    norm = c15.normalize_raw(raw)
    for mode in MODES:
        res = c15.clean(raw, mode=mode, style="literal")
        assert res.text == norm, (mode, res.text, norm)
        assert res.effective_profile == "whitespace_only"
        assert res.rules == {}
        assert res.capped == (mode != "fast")
    for style in ("natural", "polished"):
        res = c15.clean(raw, mode="fast", style=style)
        assert res.effective_profile == "basic_format"
        assert res.capped == (style != "natural")
        # Fast must NOT apply self-corrections or filler removal
        assert "Thursday" in res.text and "actually" in res.text and "um" in res.text.lower()
    # Balanced/Quality Natural vs Polished differ on missing terminal period / punctuation cleanup
    r_nat = c15.clean("we checked local storage today", mode="balanced", style="natural")
    r_pol = c15.clean("we checked local storage today", mode="balanced", style="polished")
    assert not r_nat.text.endswith(".") and r_pol.text.endswith(".")
    # Quality catches mixed punctuation without altering meaning
    r_q = c15.clean("checked storage!! next step,. keep audio", mode="quality", style="natural")
    assert "!!" not in r_q.text and ",." not in r_q.text and "Next step" in r_q.text
    # Ensure no-op isn't occurring on Balanced/Quality
    assert r_q.rules


def test_positive_corrections():
    for mode in ("balanced", "quality"):
        for style in ("natural", "polished"):
            for inp, expected, rule_id in POSITIVE_CORRECTIONS:
                res = c15.clean(inp, mode=mode, style=style)
                exp_check = expected
                if style == "polished" and not expected.endswith((".", "!", "?")):
                    if len(expected.split()) >= 3:
                        exp_check = expected + "."
                if style == "natural" and inp[0].islower():
                    pass
                assert res.text == exp_check, (mode, style, inp, res.text, exp_check)
                assert rule_id in res.rules, (mode, style, inp, res.rules)
    # Also verify every positive fixture stays verbatim under Literal and Fast
    for inp, expected, _ in POSITIVE_CORRECTIONS:
        lit = c15.clean(inp, mode="quality", style="literal")
        assert lit.text == c15.normalize_raw(inp)
        fast = c15.clean(inp, mode="fast", style="polished")
        assert "actually" in fast.text.lower() or "sorry" in fast.text.lower() or "i mean" in fast.text.lower() or "pala" in fast.text.lower()


def test_meaning_preservation_suite():
    critical_alterations = 0
    per_lang = {"en": 0, "tl": 0, "mix": 0}
    for lang, text, req, forb in ALL_PRESERVATION:
        per_lang[lang] += 1
        # Literal MUST match normalized raw exactly
        lit = c15.clean(text, mode="quality", style="literal")
        if lit.text != c15.normalize_raw(text):
            critical_alterations += 1
            raise AssertionError(f"Literal mismatch [{lang}]: {text!r} -> {lit.text!r}")
        for mode, style in ALL_COMBOS:
            res = c15.clean(text, mode=mode, style=style)
            assert res.text.strip(), (mode, style, text)
            low = res.text.lower()
            for r in req:
                if r.lower() not in low:
                    critical_alterations += 1
                    raise AssertionError(
                        f"Critical alteration [{lang} {mode}/{style}]: missing {r!r} in {res.text!r} (from {text!r})"
                    )
            for f in forb:
                if f.lower() in low:
                    critical_alterations += 1
                    raise AssertionError(
                        f"Critical alteration [{lang} {mode}/{style}]: forbidden {f!r} in {res.text!r} (from {text!r})"
                    )
            # Determinism check
            res2 = c15.clean(text, mode=mode, style=style)
            assert res.text == res2.text and res.rules == res2.rules
            # Idempotency check on supported outputs
            res3 = c15.clean(res.text, mode=mode, style=style)
            assert res3.text == res.text, (mode, style, text, res.text, res3.text)
            # Metadata privacy check: rules keys -> ints only
            meta = res.metadata()
            assert all(isinstance(k, str) and type(v) is int for k, v in meta["rules"].items())
    return {"cases": len(ALL_PRESERVATION), "per_lang": per_lang, "combos": len(ALL_COMBOS), "critical_alterations": critical_alterations}


def test_fallbacks_and_config():
    # Empty/whitespace/invalid input
    assert c15.clean("").fallback_reason == "empty_input"
    assert c15.clean("   \t\n  ").fallback_reason == "empty_input"
    assert c15.clean(None).fallback_reason == "invalid_input"
    assert c15.clean("um").text.lower() == "um"  # lone hesitation preserved (not erased)
    assert c15.clean("test", mode="unknown", style="nope").fallback_reason == "invalid_config"

    # Forced rule exception -> normalized raw + rule_error (no exception text leaked)
    orig_fn = c15._clean_line
    try:
        def boom(*a, **kw):
            raise RuntimeError("SECRET TRANSCRIPT LEAK")
        c15._clean_line = boom
        r = c15.clean("  keep   this   safe  ", mode="balanced", style="natural")
        assert r.text == "keep this safe"
        assert r.fallback_reason == "rule_error"
        assert "SECRET" not in json.dumps(r.metadata())
    finally:
        c15._clean_line = orig_fn

    # Config persistence, validation, corruption fallback, isolation from controls.json
    with tempfile.TemporaryDirectory(prefix="nova15-cfg-") as td:
        p = Path(td)
        (p / "controls.json").write_text(json.dumps({"device": "", "mode": "hold", "position": 0, "size": 100, "sounds": False, "review": False}), "utf8")
        cfg = c15.CleanupConfig(p)
        assert cfg.status()["mode"] == "balanced" and cfg.status()["style"] == "natural" and cfg.warning is None
        cfg.save({"mode": "quality", "style": "polished"})
        assert json.loads((p / "cleanup15.json").read_text("utf8")) == {"mode": "quality", "style": "polished"}
        assert "cleanup" not in (p / "controls.json").read_text("utf8")
        try:
            cfg.save({"mode": "llm", "style": "natural"})
            raise AssertionError("Should reject invalid mode")
        except ValueError:
            pass
        # Corrupt file fallback MUST fail SAFE to Literal (whitespace only) + propagate warning
        (p / "cleanup15.json").write_text("{bad json", "utf8")
        cfg2 = c15.CleanupConfig(p)
        assert cfg2.warning == "invalid_config" and cfg2.style == "literal"
        st2 = cfg2.status()
        assert st2["effective_profile"] == "whitespace_only"
        fb_res = c15.clean("  um, Thursday, actually Friday  ", mode=cfg2.mode, style=cfg2.style, warning=cfg2.warning)
        assert fb_res.text == "um, Thursday, actually Friday"
        assert fb_res.fallback_reason == "invalid_config"


def test_latency_and_adversarial_regex():
    # Normal sentences
    samples = [t for _, t, _, _ in ALL_PRESERVATION]
    timings = []
    for _ in range(3):
        for s in samples:
            r = c15.clean(s, mode="quality", style="polished")
            timings.append(r.cleanup_ms)
    med = statistics.median(timings)
    p95 = _nearest_p95(timings)

    # Long transcript (~3,000 words) + punctuation-heavy adversarial input
    long_text = " ".join(["We reviewed the local schedule for Manila pilot and kept all original wording."] * 220)
    r_long = c15.clean(long_text, mode="quality", style="polished")
    assert r_long.text and r_long.cleanup_ms < 250.0, r_long.cleanup_ms

    adv_punct = ("word, " * 200) + ("!?" * 200) + ("." * 150) + " Thursday, " + ("actually " * 30) + "Friday"
    r_adv = c15.clean(adv_punct, mode="quality", style="polished")
    assert r_adv.text and r_adv.cleanup_ms < 250.0, r_adv.cleanup_ms

    return {
        "samples": len(timings),
        "median_ms": round(med, 3),
        "p95_ms": round(p95, 3),
        "long_ms": r_long.cleanup_ms,
        "adversarial_ms": r_adv.cleanup_ms,
    }


def test_storage_compat_and_transactions():
    with tempfile.TemporaryDirectory(prefix="nova15-db-") as td:
        root = Path(td)
        # 1. Fresh DB via storage15 -> verify user_version == 1 & foreign keys OK
        s15 = storage15.Store(root)
        assert s15.db.execute("PRAGMA user_version").fetchone()[0] == 1
        uid = s15.new()
        s15.path(uid).write_bytes(b"\x01\x00" * 4000)
        s15.queue(uid)
        s15.process(uid, lambda d: {"text": "um, Thursday, actually Friday", "engine": {"backend": "gpu", "name": "TestGPU", "threads": 4}}, lambda t: c15.clean(t, "balanced", "natural"))
        vers = s15.read(uid)
        assert len(vers) == 2
        v2, v1 = vers[0], vers[1]
        assert v2["source"] == "Cleaned" and v2["cleanup_version"] == c15.CLEANUP_VERSION
        assert v2["body"] == "Friday" and v1["body"] == "um, Thursday, actually Friday"
        assert v1["cleanup_version"] is None
        meta_rules = json.loads(v2["rules_json"])
        assert all(isinstance(k, str) and type(v) is int for k, v in meta_rules.items())
        assert "Thursday" not in v2["rules_json"] and "Friday" not in v2["rules_json"]

        # Manual edit creates v3 with NULL cleanup metadata and never overwrites v1/v2
        s15.edit(uid, 2, "User edited Friday")
        vers2 = s15.read(uid)
        assert len(vers2) == 3 and vers2[0]["source"] == "Manual" and vers2[0]["cleanup_version"] is None
        assert vers2[1]["body"] == "Friday" and vers2[2]["body"] == "um, Thursday, actually Friday"
        assert s15.db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert s15.db.execute("SELECT COUNT(*) FROM version_meta WHERE record=?", (uid,)).fetchone()[0] == 1

        # 2. Retention OFF ack deletes record AND cascades version_meta (zero orphans)
        s15.ack(uid)
        assert s15.db.execute("SELECT COUNT(*) FROM version_meta").fetchone()[0] == 0

        # 3. Retention 7 days -> 1.5 -> 1.4 -> 1.5 reopen test (actual storage14 init + write + delete)
        s15.retention(7)
        uid2 = s15.new()
        s15.path(uid2).write_bytes(b"\x01\x00" * 4000)
        s15.queue(uid2)
        s15.process(uid2, lambda d: {"text": "fifteen thousand, sorry, fifty thousand pesos"}, lambda t: c15.clean(t, "balanced", "natural"))
        s15.ack(uid2)
        s15.db.close()

        # Reopen with REAL storage14.Store (tests user_version=1, recovery, sweep, writes, deletes)
        s14 = storage14.Store(root)
        rows14 = s14.listing()["rows"]
        assert len(rows14) == 1 and rows14[0]["id"] == uid2
        uid14 = s14.new()
        s14.path(uid14).write_bytes(b"\x01\x00" * 4000)
        s14.queue(uid14)
        s14.commit(uid14, s14.claim(uid14), "  Legacy   record  ", 250)
        s14.ack(uid14)
        s14.delete(uid2)  # must cascade version_meta even when deleted by 1.4!
        s14.db.close()

        # Reopen again with storage15 -> verify legacy record has NULL provenance (never backfilled!)
        # and zero orphan rows in version_meta!
        s15b = storage15.Store(root)
        assert s15b.db.execute("SELECT COUNT(*) FROM version_meta").fetchone()[0] == 0
        leg_vers = s15b.read(uid14)
        assert leg_vers[0]["source"] == "Cleaned" and leg_vers[0]["cleanup_version"] is None
        assert s15b.db.execute("PRAGMA foreign_key_check").fetchall() == []

        # 4. Empty ASR output stays on failed/recoverable path (audio intact)
        uid_empty = s15b.new()
        s15b.path(uid_empty).write_bytes(b"\x02\x00" * 4000)
        s15b.queue(uid_empty)
        try:
            s15b.process(uid_empty, lambda d: {"text": "   "}, lambda t: c15.clean(t))
            raise AssertionError("Empty ASR should fail")
        except ValueError:
            pass
        assert s15b.status(uid_empty)["state"] == "failed" and s15b.path(uid_empty).exists()

        # 5. Cleanup exception falls back cleanly inside process()
        uid_fb = s15b.new()
        s15b.path(uid_fb).write_bytes(b"\x02\x00" * 4000)
        s15b.queue(uid_fb)
        def bad_cleaner(_t):
            raise RuntimeError("boom secret")
        s15b.process(uid_fb, lambda d: {"text": "  keep   me  "}, bad_cleaner)
        fb_v = s15b.read(uid_fb)[0]
        assert fb_v["body"] == "keep me" and fb_v["fallback_reason"] == "rule_error"
        assert "secret" not in json.dumps(fb_v)

        # 6. SQLite commit error rolls back and retains audio (never caught as cleanup error)
        uid_tx = s15b.new()
        s15b.path(uid_tx).write_bytes(b"\x03\x00" * 4000)
        s15b.queue(uid_tx)
        gen = s15b.claim(uid_tx)
        try:
            s15b.commit(uid_tx, gen + 99, "stale gen", 250, cleaned_text="stale gen", cleanup_meta=c15.clean("stale gen").metadata())
            raise AssertionError("Stale generation should raise Conflict")
        except storage15.Conflict:
            pass
        assert s15b.path(uid_tx).exists()
        assert s15b.db.execute("PRAGMA foreign_key_check").fetchall() == []
        s15b.db.close()

        # 7. Audit F06: controls15._owned_startup() recognizes 1.3, 1.4, and 1.5 (never foreign entries)
        old_exe = os.environ.get("NOVA_EXE")
        try:
            os.environ["NOVA_EXE"] = r"C:\fake\outputs\Nova-1.5.exe"
            assert controls15._owned_startup(r'"C:\fake\outputs\Nova-1.5.exe" --tray')
            assert controls15._owned_startup(r'"C:\fake\outputs\Nova-1.4.exe" --tray')
            assert controls15._owned_startup(r'"C:\fake\outputs\Nova-1.3.exe" --tray')
            assert not controls15._owned_startup(r'"C:\other\app.exe" --tray')
        finally:
            if old_exe is None:
                os.environ.pop("NOVA_EXE", None)
            else:
                os.environ["NOVA_EXE"] = old_exe

        # 8. Audit F05: PermissionError during unlink never fails commit/delete/sweep
        with tempfile.TemporaryDirectory(prefix="nova15-lock-") as td_lock:
            sl = storage15.Store(Path(td_lock))
            uid_l = sl.new()
            sl.path(uid_l).write_bytes(b"\x01\x00" * 4000)
            sl.queue(uid_l)
            orig_unlink = storage15._safe_unlink
            try:
                storage15._safe_unlink = lambda _p: False
                res_l = sl.process(uid_l, lambda _d: {"text": "Locked file test"}, lambda t: c15.clean(t, "balanced", "natural"))
                assert res_l.get("audioCleanupPending") is True
                assert sl.status(uid_l)["state"] == "held"
                assert sl.path(uid_l).exists()
                assert sl.sweep() >= 1
                assert sl.delete(uid_l) is False
                assert not sl.listing()["rows"]
            finally:
                storage15._safe_unlink = orig_unlink
            # Retry sweep after lock clears removes the orphan PCM
            assert sl.sweep() == 0
            assert not sl.path(uid_l).exists()
            sl.db.close()

        # 9. Audit P2: atomic fail_recording() single-transaction transition
        with tempfile.TemporaryDirectory(prefix="nova15-atom-") as td_atom:
            sa = storage15.Store(Path(td_atom))
            uid_a = sa.new()
            assert sa.fail_recording(uid_a, "Mic interrupted") is True
            assert sa.status(uid_a)["state"] == "failed" and sa.status(uid_a)["reason"] == "Mic interrupted"
            assert sa.fail_recording(uid_a, "Second fail") is False
            sa.db.close()

        # 10. Audit F07: explicit UTF-8 round-trip under simulated non-UTF-8 PYTHONIOENCODING
        import subprocess
        sample_utf8 = "Mañana ₱1,250 €50 don’t café 🚀"
        with tempfile.TemporaryDirectory(prefix="nova15-utf8-") as td_u:
            env = dict(os.environ, LOCALAPPDATA=td_u, PYTHONIOENCODING="cp1252")
            code = (
                "import sys, json; sys.path.insert(0, " + repr(str(ROOT)) + "); "
                "sys.stdin.reconfigure(encoding='utf-8'); sys.stdout.reconfigure(encoding='utf-8'); "
                "import cleanup15; line=sys.stdin.readline().strip(); "
                "r=cleanup15.clean(line, 'balanced', 'literal'); "
                "print(json.dumps({'text': r.text}, ensure_ascii=False), flush=True)"
            )
            proc = subprocess.run(
                [sys.executable, "-B", "-c", code],
                input=(sample_utf8 + "\n").encode("utf-8"),
                capture_output=True,
                env=env,
                timeout=10,
            )
            assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
            out_u = json.loads(proc.stdout.decode("utf-8"))
            assert out_u["text"] == sample_utf8, (out_u["text"], sample_utf8)


def main():
    test_precedence_and_literal()
    test_positive_corrections()
    pres = test_meaning_preservation_suite()
    test_fallbacks_and_config()
    perf = test_latency_and_adversarial_regex()
    test_storage_compat_and_transactions()
    report = {
        "cleanup_version": c15.CLEANUP_VERSION,
        "positive_fixtures": len(POSITIVE_CORRECTIONS),
        "preservation": pres,
        "latency": perf,
        "storage_compat": True,
        "fallbacks_and_config": True,
        "startup_14_edge_case_verified": True,
    }
    print(json.dumps(report, indent=2))
    (ROOT / "cleanup15-results.json").write_text(json.dumps(report, indent=2), "utf8")


if __name__ == "__main__":
    main()
