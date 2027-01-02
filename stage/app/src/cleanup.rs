use crate::paths::atomic_write_bytes;
use regex::Regex;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{BTreeMap, HashMap};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;
use std::time::Instant;

pub const CLEANUP_VERSION: &str = "rules-1.5.0";
pub const MODES: &[&str] = &["fast", "balanced", "quality"];
pub const STYLES: &[&str] = &["literal", "natural", "polished"];
pub const DEFAULT_MODE: &str = "balanced";
pub const DEFAULT_STYLE: &str = "natural";

const DAYS_PAT: &str = "(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)";
const MONTHS_PAT: &str =
    "(?:january|february|march|april|may|june|july|august|september|october|november|december)";
const CUE_EN_PAT: &str = r"(?:actually|sorry|i\s+mean)";
const TIME_12H_PAT: &str = r"(?:[1-9]|1[0-2])(?::[0-5]\d)?\s*(?:a\.m\.|p\.m\.|am|pm)";
const TIME_24H_PAT: &str = r"(?:[01]\d|2[0-3]):[0-5]\d";
const CURRENCY_PREFIX_PAT: &str = r"(?:₱|\$|€|(?:PHP|USD|EUR)\s*)";
const UNIT_SUFFIX_PAT: &str = r"(?:pesos?|PHP|dollars?|USD|euros?|EUR|percent|%|boxes|box|items?|hours?|minutes?|days?|weeks?|months?|kg|grams?|km|GB|MB|ms)";
const NUM_ONES: &str = r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen)";
const NUM_TENS: &str = r"(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)";
const NUM_SCALE: &str = r"(?:hundred|thousand|million|billion)";

const QUESTION_STARTS: &[&str] = &[
    "who", "what", "when", "where", "why", "how", "is", "are", "was", "were", "can", "could",
    "would", "should", "will", "do", "does", "did", "have", "has", "ano", "sino", "kailan", "saan",
    "bakit", "paano", "alin", "ilan", "may", "mayroon",
];

fn is_word_char(c: char) -> bool {
    c.is_alphanumeric() || c == '_'
}

fn prev_char(s: &str, idx: usize) -> Option<char> {
    s[..idx].chars().next_back()
}

fn next_char(s: &str, idx: usize) -> Option<char> {
    s[idx..].chars().next()
}

fn unit_canon(raw: &str) -> Option<&'static str> {
    match raw.trim().to_lowercase().as_str() {
        "peso" | "pesos" | "php" | "₱" => Some("php"),
        "dollar" | "dollars" | "usd" | "$" => Some("usd"),
        "euro" | "euros" | "eur" | "€" => Some("eur"),
        "percent" | "%" => Some("pct"),
        "box" | "boxes" => Some("box"),
        "item" | "items" => Some("item"),
        "hour" | "hours" => Some("hour"),
        "minute" | "minutes" => Some("minute"),
        "day" | "days" => Some("day"),
        "week" | "weeks" => Some("week"),
        "month" | "months" => Some("month"),
        "kg" => Some("kg"),
        "gram" | "grams" | "g" => Some("g"),
        "km" => Some("km"),
        "gb" => Some("gb"),
        "mb" => Some("mb"),
        "ms" => Some("ms"),
        _ => None,
    }
}

fn canon_unit_pair(prefix: Option<&str>, suffix: Option<&str>) -> Option<&'static str> {
    let p = prefix.map(str::trim).unwrap_or("");
    let s = suffix.map(str::trim).unwrap_or("");
    if !p.is_empty() && !s.is_empty() {
        let up = unit_canon(p)?;
        let us = unit_canon(s)?;
        return if up == us { Some(up) } else { None };
    }
    let tok = if !p.is_empty() { p } else { s };
    if tok.is_empty() {
        None
    } else {
        unit_canon(tok)
    }
}

struct Patterns {
    ws: Regex,
    before_guard: Regex,
    before_disj: Regex,
    before_time_disj: Regex,
    after_guard: Regex,
    any_cue: Regex,
    from_range: Regex,
    day_en: Regex,
    day_tl: Regex,
    month_en: Regex,
    time_12: Regex,
    time_24: Regex,
    amount_shared: Regex,
    amount_paired: Regex,
    num_before_ops: Regex,
    num_before_sign: Regex,
    hesitation_probe: Regex,
    hesitation_lead: Regex,
    hesitation_comma: Regex,
    hesitation_mid: Regex,
    hesitation_trail: Regex,
    win_path: Regex,
    url_re: Regex,
    url_or_path: Regex,
    question_end: Regex,
    no_cap_abbrev: Regex,
    line_start_word: Regex,
    punct_before_space: Regex,
    open_paren_space: Regex,
    multi_ws: Regex,
    comma_no_space: Regex,
    multi_bang: Regex,
    multi_q: Regex,
    after_sent_end: Regex,
    list_prefix: Regex,
    digits_end: Regex,
    sent_delim: Regex,
}

fn pats() -> &'static Patterns {
    static P: OnceLock<Patterns> = OnceLock::new();
    P.get_or_init(|| {
        let spoken_num_word = format!(
            r"(?:{NUM_TENS}(?:[-\s]+(?:zero|one|two|three|four|five|six|seven|eight|nine))?|{NUM_ONES})"
        );
        let spoken_num = format!(
            r"{spoken_num_word}(?:\s+{NUM_SCALE}(?:\s+(?:and\s+)?{spoken_num_word})*)*"
        );
        let digit_num = r"(?:\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)";
        let any_num = format!(r"(?:{digit_num}|{spoken_num})");

        Patterns {
            ws: Regex::new(r"[ \t]+").unwrap(),
            before_guard: Regex::new(
                r"(?i)(?:^|[\s,(;:])(?:hindi|huwag|wag|wala|walang|di|not|don'?t|won'?t|never|no|maybe|might|probably|possibly|perhaps|siguro|baka|yata|parang|if|kung|unless|maliban|or|o|either|between|from|mula|kahit)\s+$",
            )
            .unwrap(),
            before_disj: Regex::new(r"(?i)\b(?:or|o|and|at|to|through|thru|hanggang|vs\.?|versus)\s+$").unwrap(),
            before_time_disj: Regex::new(r"(?i)\b(?:or|o|and|through|thru|hanggang|vs\.?|versus)\s+$").unwrap(),
            after_guard: Regex::new(
                r"(?i)^(?:\s+(?:or|o|maybe|might|probably|possibly|siguro|baka|yata|if|kung|unless|not|hindi|huwag|instead|pero|per|lang|only)\b|\s*,\s*(?:not|hindi|or|pero|actually|sorry|i\s+mean)\b)",
            )
            .unwrap(),
            any_cue: Regex::new(r"(?i)\b(?:actually|sorry|i\s+mean|scratch\s+that|rather|pala)\b").unwrap(),
            from_range: Regex::new(r"(?i)\b(?:from|between|mula)\b[^.!?;,\n]*\b(?:to|and|at|hanggang)\s*$").unwrap(),
            day_en: Regex::new(&format!(r"(?i)\b(?P<left>{DAYS_PAT})\s*,\s*{CUE_EN_PAT}\s*,?\s+(?P<right>{DAYS_PAT})\b")).unwrap(),
            day_tl: Regex::new(&format!(r"(?i)\b(?P<left>{DAYS_PAT})\s*,\s*ay\s+(?P<right>{DAYS_PAT})\s+pala\b")).unwrap(),
            month_en: Regex::new(&format!(r"(?i)\b(?P<left>{MONTHS_PAT})\s*,\s*{CUE_EN_PAT}\s*,?\s+(?P<right>{MONTHS_PAT})\b")).unwrap(),
            time_12: Regex::new(&format!(r"(?i)(?P<left>{TIME_12H_PAT})\s*,\s*{CUE_EN_PAT}\s*,?\s+(?P<right>{TIME_12H_PAT})")).unwrap(),
            time_24: Regex::new(&format!(r"(?i)(?P<left>{TIME_24H_PAT})\s*,\s*{CUE_EN_PAT}\s*,?\s+(?P<right>{TIME_24H_PAT})")).unwrap(),
            amount_shared: Regex::new(&format!(
                r"(?i)^(?P<left>{any_num})\s*,\s*{CUE_EN_PAT}\s*,?\s+(?P<right>{any_num}\s*{UNIT_SUFFIX_PAT})$"
            ))
            .unwrap(),
            amount_paired: Regex::new(&format!(
                r"(?i)(?P<lp>{CURRENCY_PREFIX_PAT})?(?P<ln>{any_num})(?:\s*(?P<ls>{UNIT_SUFFIX_PAT}))?\s*,\s*{CUE_EN_PAT}\s*,?\s+(?P<rp>{CURRENCY_PREFIX_PAT})?(?P<rn>{any_num})(?:\s*(?P<rs>{UNIT_SUFFIX_PAT}))?"
            ))
            .unwrap(),
            num_before_ops: Regex::new(r"(?:\d\s*[-/:+−]|\b\d{1,2}:\d{2})$").unwrap(),
            num_before_sign: Regex::new(r"(?:^|[\s,(;:])[-+−]$").unwrap(),
            hesitation_probe: Regex::new(r"(?:Um+|Uh+|Erm|um+|uh+|erm)").unwrap(),
            hesitation_lead: Regex::new(r"^\s*(?:Um+|Uh+|Erm|um+|uh+|erm)\s*[,;:]?\s+").unwrap(),
            hesitation_comma: Regex::new(r",\s*(?:um+|uh+|erm)\s*,").unwrap(),
            hesitation_mid: Regex::new(r"(?:\s*,)?\s+(?:um+|uh+|erm)(?:\s*,)?\s").unwrap(),
            hesitation_trail: Regex::new(r"(?:\s*,)?\s+(?:um+|uh+|erm)[.!?]?$").unwrap(),
            win_path: Regex::new(r#"(?:[A-Za-z]:\\|\\\\|\./|\.\./)[^\s,;\"')]+"#).unwrap(),
            url_re: Regex::new(r"(?i)https?://\S+").unwrap(),
            url_or_path: Regex::new(r"(?i)(?:https?://|www\.|@|[/\\])").unwrap(),
            question_end: Regex::new(r"(?i)\b(?:ba|di\s+ba|hindi\s+ba|right|okay|ok)\s*$").unwrap(),
            no_cap_abbrev: Regex::new(r"(?i)(?:e\.g\.|i\.e\.|etc\.|vs\.|mr\.|mrs\.|ms\.|dr\.|a\.m\.|p\.m\.)$").unwrap(),
            line_start_word: Regex::new(r#"^(\s*[\"'(]*)(\S+)"#).unwrap(),
            punct_before_space: Regex::new(r"[ \t]+([,;:.!?)])").unwrap(),
            open_paren_space: Regex::new(r"(\()[ \t]+").unwrap(),
            multi_ws: Regex::new(r"[ \t]{2,}").unwrap(),
            comma_no_space: Regex::new(r",([A-Za-z])").unwrap(),
            multi_bang: Regex::new(r"!{2,}").unwrap(),
            multi_q: Regex::new(r"\?{2,}").unwrap(),
            after_sent_end: Regex::new(r"([.!?]\s+)(\S+)").unwrap(),
            list_prefix: Regex::new(r"^(?:[-*•]|\d+[.)])\s").unwrap(),
            digits_end: Regex::new(r"\d\s*$").unwrap(),
            sent_delim: Regex::new(r"[.!?;\n]").unwrap(),
        }
    })
}

pub fn normalize_raw(text: &str) -> String {
    let ws = &pats().ws;
    text.trim()
        .lines()
        .map(|line| ws.replace_all(line, " ").trim().to_string())
        .collect::<Vec<_>>()
        .join("\n")
}

pub fn effective_profile_for(mode: &str, style: &str) -> (&'static str, bool) {
    if style == "literal" {
        return ("whitespace_only", mode != "fast");
    }
    if mode == "fast" {
        return ("basic_format", style != "natural");
    }
    if mode == "balanced" {
        return (
            if style == "polished" {
                "balanced_polished"
            } else {
                "balanced_natural"
            },
            false,
        );
    }
    (
        if style == "polished" {
            "quality_polished"
        } else {
            "quality_natural"
        },
        false,
    )
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CleanupSettings {
    pub mode: String,
    pub style: String,
}

pub struct CleanupConfig {
    path: PathBuf,
    pub mode: String,
    pub style: String,
    pub warning: Option<String>,
}

fn validate_settings(raw: &Value) -> Result<(String, String), String> {
    let obj = raw
        .as_object()
        .ok_or_else(|| "invalid cleanup settings".to_string())?;
    let mode = obj
        .get("mode")
        .and_then(Value::as_str)
        .filter(|s| MODES.contains(s))
        .ok_or_else(|| "invalid cleanup choice".to_string())?;
    let style = obj
        .get("style")
        .and_then(Value::as_str)
        .filter(|s| STYLES.contains(s))
        .ok_or_else(|| "invalid cleanup choice".to_string())?;
    Ok((mode.to_string(), style.to_string()))
}

impl CleanupConfig {
    pub fn open(profile: &Path) -> Self {
        let path = profile.join("cleanup15.json");
        let mut cfg = Self {
            path,
            mode: DEFAULT_MODE.to_string(),
            style: DEFAULT_STYLE.to_string(),
            warning: None,
        };
        cfg.load();
        cfg
    }

    pub fn load(&mut self) {
        self.mode = DEFAULT_MODE.to_string();
        self.style = DEFAULT_STYLE.to_string();
        self.warning = None;
        if !self.path.exists() {
            return;
        }
        match fs::read_to_string(&self.path) {
            Ok(raw) => match serde_json::from_str::<Value>(&raw).ok().and_then(|v| validate_settings(&v).ok()) {
                Some((m, s)) => {
                    self.mode = m;
                    self.style = s;
                }
                None => {
                    self.style = "literal".to_string();
                    self.warning = Some("invalid_config".to_string());
                }
            },
            Err(_) => {
                self.style = "literal".to_string();
                self.warning = Some("unreadable_config".to_string());
            }
        }
    }

    pub fn save(&mut self, raw: &Value) -> Result<Value, String> {
        let (mode, style) = validate_settings(raw)?;
        let payload = serde_json::to_vec(&CleanupSettings {
            mode: mode.clone(),
            style: style.clone(),
        })
        .map_err(|e| e.to_string())?;
        atomic_write_bytes(&self.path, &payload)?;
        self.mode = mode;
        self.style = style;
        self.warning = None;
        Ok(self.status())
    }

    pub fn status(&self) -> Value {
        let (eff, capped) = effective_profile_for(&self.mode, &self.style);
        json!({
            "mode": self.mode,
            "style": self.style,
            "effective_profile": eff,
            "capped": capped,
            "version": CLEANUP_VERSION,
            "warning": self.warning,
        })
    }
}

#[derive(Debug, Clone)]
pub struct CleanupResult {
    pub text: String,
    pub cleanup_version: String,
    pub mode: Option<String>,
    pub style: Option<String>,
    pub effective_profile: String,
    pub capped: bool,
    pub rules: BTreeMap<String, i64>,
    pub fallback_reason: Option<String>,
    pub cleanup_ms: f64,
}

impl CleanupResult {
    pub fn metadata(&self) -> Value {
        let rules: BTreeMap<String, i64> = self
            .rules
            .iter()
            .filter(|(_, &v)| v > 0)
            .map(|(k, &v)| (k.clone(), v))
            .collect();
        json!({
            "cleanup_version": self.cleanup_version,
            "mode": self.mode,
            "style": self.style,
            "effective_profile": self.effective_profile,
            "capped": self.capped,
            "rules": rules,
            "fallback_reason": self.fallback_reason,
            "cleanup_ms": self.cleanup_ms,
        })
    }
}

fn bump(rules: &mut BTreeMap<String, i64>, key: &str, delta: i64) {
    if delta > 0 {
        *rules.entry(key.to_string()).or_insert(0) += delta;
    }
}

fn is_plain_word_for_cap(token: &str) -> bool {
    let Some(first) = token.chars().next() else {
        return false;
    };
    if !first.is_ascii_lowercase() {
        return false;
    }
    if pats().url_or_path.is_match(token) {
        return false;
    }
    let core = token.trim_end_matches(['.', ',', ';', ':', '!', '?', ')', '"', '\'']);
    if core.chars().any(|c| matches!(c, '.' | '_' | '/' | '\\' | '@' | ':')) {
        return false;
    }
    if core.chars().skip(1).any(|c| c.is_uppercase()) {
        return false;
    }
    first.is_alphabetic()
}

fn cap_line_start(line: &str, rules: &mut BTreeMap<String, i64>) -> String {
    let Some(caps) = pats().line_start_word.captures(line) else {
        return line.to_string();
    };
    let prefix = caps.get(1).unwrap();
    let tok = caps.get(2).unwrap();
    let tok_s = tok.as_str();
    if is_plain_word_for_cap(tok_s) {
        bump(rules, "sentence_cap", 1);
        let mut chars = tok_s.chars();
        let first = chars.next().unwrap().to_uppercase().to_string();
        let rest = chars.as_str();
        return format!("{}{}{}{}", prefix.as_str(), first, rest, &line[tok.end()..]);
    }
    line.to_string()
}

fn numeric_boundary_safe(line: &str, start: usize, end: usize) -> bool {
    let p = pats();
    if let Some(prev) = prev_char(line, start) {
        if matches!(prev, '-' | '+' | '−' | '/' | ':' | '.' | '\\') || prev.is_ascii_digit() {
            return false;
        }
        let before = &line[..start];
        if p.num_before_ops.is_match(before) || p.num_before_sign.is_match(before) {
            return false;
        }
    }
    if let Some(nxt) = next_char(line, end) {
        if matches!(nxt, '-' | '+' | '−' | '/' | ':' | '\\') || nxt.is_ascii_digit() {
            return false;
        }
        if nxt == '.' {
            if let Some(after_dot) = line[end + 1..].chars().next() {
                if after_dot.is_ascii_digit() || after_dot == '.' {
                    return false;
                }
            }
        }
    }
    true
}

fn context_safe(
    line: &str,
    start: usize,
    end: usize,
    full_match: &str,
    is_time: bool,
    is_amount: bool,
) -> bool {
    let p = pats();
    if (is_amount || is_time) && !numeric_boundary_safe(line, start, end) {
        return false;
    }
    let before = &line[..start];
    let after = &line[end..];
    if p.before_guard.is_match(before) {
        return false;
    }
    let disj = if is_time {
        &p.before_time_disj
    } else {
        &p.before_disj
    };
    if disj.is_match(before) {
        return false;
    }
    if p.after_guard.is_match(after) {
        return false;
    }
    if p.any_cue.find_iter(full_match).count() != 1 {
        return false;
    }
    if p.from_range.is_match(before) {
        return false;
    }
    true
}

fn apply_self_corrections(line: &str, rules: &mut BTreeMap<String, i64>) -> String {
    let p = pats();
    if !p.any_cue.is_match(line) {
        return line.to_string();
    }

    let mut candidates: Vec<(usize, usize, String, &'static str)> = Vec::new();
    let try_add = |candidates: &mut Vec<(usize, usize, String, &'static str)>,
                   rules: &mut BTreeMap<String, i64>,
                   start: usize,
                   end: usize,
                   repl: String,
                   rule_id: &'static str,
                   full: &str| {
        if context_safe(
            line,
            start,
            end,
            full,
            rule_id == "self_correction_time",
            rule_id == "self_correction_amount",
        ) {
            candidates.push((start, end, repl, rule_id));
        } else {
            bump(rules, "ambiguous_correction_kept", 1);
        }
    };

    for (re, rule_id, check_word_bounds) in [
        (&p.day_en, "self_correction_day", false),
        (&p.day_tl, "self_correction_day_tl", false),
        (&p.month_en, "self_correction_month", false),
        (&p.time_12, "self_correction_time", true),
        (&p.time_24, "self_correction_time", true),
    ] {
        for caps in re.captures_iter(line) {
            let m = caps.get(0).unwrap();
            if check_word_bounds {
                if prev_char(line, m.start()).is_some_and(is_word_char)
                    || next_char(line, m.end()).is_some_and(is_word_char)
                {
                    continue;
                }
            }
            let left = caps.name("left").unwrap().as_str();
            let right = caps.name("right").unwrap().as_str();
            if left.eq_ignore_ascii_case(right) {
                bump(rules, "ambiguous_correction_kept", 1);
                continue;
            }
            try_add(
                &mut candidates,
                rules,
                m.start(),
                m.end(),
                right.to_string(),
                rule_id,
                m.as_str(),
            );
        }
    }

    for caps in p.amount_paired.captures_iter(line) {
        let m = caps.get(0).unwrap();
        if prev_char(line, m.start()).is_some_and(is_word_char)
            || next_char(line, m.end()).is_some_and(is_word_char)
        {
            continue;
        }
        let lp = caps.name("lp").map(|x| x.as_str());
        let ls = caps.name("ls").map(|x| x.as_str());
        let rp = caps.name("rp").map(|x| x.as_str());
        let rs = caps.name("rs").map(|x| x.as_str());
        let has_any_unit = lp.is_some() || ls.is_some() || rp.is_some() || rs.is_some();
        if !has_any_unit {
            continue;
        }
        let lu = canon_unit_pair(lp, ls);
        let ru = canon_unit_pair(rp, rs);
        let ln = caps.name("ln").unwrap().as_str();
        let rn_m = caps.name("rn").unwrap();
        let rn = rn_m.as_str();

        if lu.is_some() && lu == ru {
            let rstart = caps.name("rp").map(|x| x.start()).unwrap_or(rn_m.start());
            let right_text = &line[rstart..m.end()];
            if ln.eq_ignore_ascii_case(rn) {
                bump(rules, "ambiguous_correction_kept", 1);
                continue;
            }
            try_add(
                &mut candidates,
                rules,
                m.start(),
                m.end(),
                right_text.to_string(),
                "self_correction_amount",
                m.as_str(),
            );
        } else if lu.is_none() && ru.is_some() && lp.is_none() && ls.is_none() {
            if p.amount_shared.is_match(m.as_str()) {
                let right_text = &line[rn_m.start()..m.end()];
                if ln.eq_ignore_ascii_case(rn) {
                    bump(rules, "ambiguous_correction_kept", 1);
                    continue;
                }
                try_add(
                    &mut candidates,
                    rules,
                    m.start(),
                    m.end(),
                    right_text.to_string(),
                    "self_correction_amount",
                    m.as_str(),
                );
            } else {
                bump(rules, "ambiguous_correction_kept", 1);
            }
        } else {
            bump(rules, "ambiguous_correction_kept", 1);
        }
    }

    if candidates.is_empty() {
        return line.to_string();
    }

    candidates.sort_by_key(|c| (c.0, c.1));
    let mut overlap = vec![false; candidates.len()];
    for i in 0..candidates.len() {
        for j in (i + 1)..candidates.len() {
            if candidates[j].0 < candidates[i].1 {
                if candidates[i].0 == candidates[j].0
                    && candidates[i].1 == candidates[j].1
                    && candidates[i].2 == candidates[j].2
                {
                    overlap[j] = true;
                } else {
                    overlap[i] = true;
                    overlap[j] = true;
                }
            } else {
                break;
            }
        }
    }

    let kept: Vec<_> = candidates
        .into_iter()
        .enumerate()
        .filter(|(i, _)| !overlap[*i])
        .map(|(_, c)| c)
        .collect();

    if kept.is_empty() {
        bump(rules, "ambiguous_correction_kept", 1);
        return line.to_string();
    }

    if kept.len() > 1 {
        for i in 0..(kept.len() - 1) {
            let between = &line[kept[i].1..kept[i + 1].0];
            if !p.sent_delim.is_match(between) {
                bump(rules, "ambiguous_correction_kept", 1);
                return line.to_string();
            }
        }
    }

    let mut out = line.to_string();
    for (start, end, repl, rule_id) in kept.into_iter().rev() {
        out.replace_range(start..end, &repl);
        bump(rules, rule_id, 1);
    }
    out
}

fn has_hesitation_token(line: &str) -> bool {
    for m in pats().hesitation_probe.find_iter(line) {
        let s = m.as_str();
        let before = prev_char(line, m.start());
        let after = next_char(line, m.end());
        let ok_before = match before {
            None => true,
            Some(c) if matches!(c, ' ' | '\t' | ',' | '.' | ';' | ':') => {
                // Title-case Um/Uh/Erm only at line start
                if s.starts_with('U') || s.starts_with('E') {
                    false
                } else {
                    true
                }
            }
            Some(_) => false,
        };
        let ok_after = matches!(after, None | Some(' ' | '\t' | ',' | '.' | ';' | ':' | '!' | '?'));
        if ok_before && ok_after {
            return true;
        }
    }
    false
}

fn line_has_actionable_correction(line: &str) -> bool {
    let mut probe = BTreeMap::new();
    apply_self_corrections(line, &mut probe) != line
}

fn remove_hesitations(line: &str, rules: &mut BTreeMap<String, i64>) -> String {
    let p = pats();
    if !has_hesitation_token(line) {
        return line.to_string();
    }
    let mut removed = 0i64;
    let mut out = if let Some(m) = p.hesitation_lead.find(line) {
        removed += 1;
        line[m.end()..].to_string()
    } else {
        line.to_string()
    };

    let mut count2 = 0i64;
    out = p
        .hesitation_comma
        .replace_all(&out, |_: &regex::Captures| {
            count2 += 1;
            ","
        })
        .to_string();
    removed += count2;

    // Mid hesitations (preserve measurement units like "10 um")
    let mut rebuilt = String::with_capacity(out.len());
    let mut cursor = 0usize;
    for m in p.hesitation_mid.find_iter(&out) {
        if m.start() < cursor {
            continue;
        }
        let before = &out[..m.start()];
        if p.digits_end.is_match(before) {
            rebuilt.push_str(&out[cursor..m.end()]);
            cursor = m.end();
        } else {
            rebuilt.push_str(&out[cursor..m.start()]);
            rebuilt.push(' ');
            // Keep the trailing space match available for back-to-back hesitations
            cursor = m.end() - 1;
            removed += 1;
        }
    }
    rebuilt.push_str(&out[cursor..]);
    out = rebuilt;

    if let Some(m) = p.hesitation_trail.find(&out) {
        let before = &out[..m.start()];
        if !p.digits_end.is_match(before) {
            let tail_punct = out[m.start()..m.end()]
                .chars()
                .last()
                .filter(|c| matches!(c, '.' | '!' | '?'));
            let mut next = out[..m.start()].to_string();
            if let Some(tp) = tail_punct {
                next.push(tp);
            }
            out = next;
            removed += 1;
        }
    }

    if out.trim().is_empty() || removed == 0 {
        return line.to_string();
    }
    out = p.ws.replace_all(&out, " ").trim().to_string();
    out = p.punct_before_space.replace_all(&out, "$1").to_string();
    let multi_comma = Regex::new(r",{2,}").unwrap();
    out = multi_comma.replace_all(&out, ",").to_string();

    if line_has_actionable_correction(&out) {
        bump(rules, "ambiguous_correction_kept", 1);
        return line.to_string();
    }
    bump(rules, "filler_hesitation_removed", removed);
    out
}

fn punct_spacing(line: &str, rules: &mut BTreeMap<String, i64>) -> String {
    let p = pats();
    let step1 = p.punct_before_space.replace_all(line, "$1");
    let step2 = p.open_paren_space.replace_all(&step1, "$1");
    let step3 = p.multi_ws.replace_all(&step2, " ");
    let out = step3.into_owned();
    if out != line {
        bump(rules, "punct_spacing", 1);
    }
    out
}

fn fix_comma_space(line: &str, rules: &mut BTreeMap<String, i64>) -> String {
    let p = pats();
    if !line.contains(',') || p.url_or_path.is_match(line) || p.win_path.is_match(line) {
        return line.to_string();
    }
    let mut n = 0i64;
    let out = p
        .comma_no_space
        .replace_all(line, |caps: &regex::Captures| {
            n += 1;
            format!(", {}", &caps[1])
        })
        .to_string();
    if n > 0 {
        bump(rules, "comma_spacing", n);
    }
    out
}

fn collapse_double_dots(s: &str) -> String {
    let chars: Vec<char> = s.chars().collect();
    let mut out = String::with_capacity(s.len());
    let mut i = 0;
    while i < chars.len() {
        if chars[i] == '.' {
            let mut j = i;
            while j < chars.len() && chars[j] == '.' {
                j += 1;
            }
            if j - i == 2 {
                out.push('.');
            } else {
                for _ in i..j {
                    out.push('.');
                }
            }
            i = j;
        } else {
            out.push(chars[i]);
            i += 1;
        }
    }
    out
}

fn fix_mixed_terminal_punct(line: &str, rules: &mut BTreeMap<String, i64>) -> String {
    let p = pats();
    let mut stashed: HashMap<String, String> = HashMap::new();
    let safe1 = p
        .win_path
        .replace_all(line, |caps: &regex::Captures| {
            let key = format!("\u{0}P{}\u{0}", stashed.len());
            stashed.insert(key.clone(), caps[0].to_string());
            key
        })
        .to_string();
    let safe2 = p
        .url_re
        .replace_all(&safe1, |caps: &regex::Captures| {
            let key = format!("\u{0}P{}\u{0}", stashed.len());
            stashed.insert(key.clone(), caps[0].to_string());
            key
        })
        .to_string();
    let safe3 = p.multi_bang.replace_all(&safe2, "!");
    let safe4 = p.multi_q.replace_all(&safe3, "?");
    let safe5 = collapse_double_dots(&safe4);
    let mut safe = safe5.replace(",.", ".").replace(".,", ".");
    for (k, v) in stashed {
        safe = safe.replace(&k, &v);
    }
    if safe != line {
        bump(rules, "punct_cleanup", 1);
    }
    safe
}

fn capitalize_after_sentence_end(line: &str, rules: &mut BTreeMap<String, i64>) -> String {
    if !line.contains(['.', '!', '?']) {
        return line.to_string();
    }
    let p = pats();
    let mut out = String::with_capacity(line.len());
    let mut cursor = 0usize;
    for caps in p.after_sent_end.captures_iter(line) {
        let m = caps.get(0).unwrap();
        let before_start = floor_char_boundary(line, m.start().saturating_sub(12));
        let before_end = &line[before_start..=m.start()];
        let tok = caps.get(2).unwrap().as_str();
        out.push_str(&line[cursor..m.start()]);
        if !p.no_cap_abbrev.is_match(before_end) && is_plain_word_for_cap(tok) {
            bump(rules, "sentence_cap", 1);
            out.push_str(caps.get(1).unwrap().as_str());
            let mut chars = tok.chars();
            out.push_str(&chars.next().unwrap().to_uppercase().to_string());
            out.push_str(chars.as_str());
        } else {
            out.push_str(m.as_str());
        }
        cursor = m.end();
    }
    out.push_str(&line[cursor..]);
    out
}

fn floor_char_boundary(s: &str, mut idx: usize) -> usize {
    if idx >= s.len() {
        return s.len();
    }
    while idx > 0 && !s.is_char_boundary(idx) {
        idx -= 1;
    }
    idx
}

fn trim_orphan_edge_commas(line: &str, rules: &mut BTreeMap<String, i64>) -> String {
    let trimmed_start = line.strip_prefix(',').map(str::trim_start).unwrap_or(line);
    let trimmed = trimmed_start
        .strip_suffix(',')
        .map(str::trim_end)
        .unwrap_or(trimmed_start);
    if trimmed != line && !trimmed.trim().is_empty() {
        bump(rules, "orphan_comma_trimmed", 1);
        return trimmed.to_string();
    }
    line.to_string()
}

fn maybe_add_terminal_period(line: &str, rules: &mut BTreeMap<String, i64>) -> String {
    let Some(last) = line.chars().last() else {
        return line.to_string();
    };
    if matches!(last, '.' | '!' | '?' | ':' | ';' | '…' | ')' | '"' | '\'' | ',') {
        return line.to_string();
    }
    let p = pats();
    if p.url_or_path.is_match(line) || p.list_prefix.is_match(line) {
        return line.to_string();
    }
    let words: Vec<&str> = line.split_whitespace().collect();
    if words.len() < 3 {
        return line.to_string();
    }
    let first: String = words[0]
        .to_lowercase()
        .chars()
        .filter(|c| c.is_ascii_lowercase())
        .collect();
    if QUESTION_STARTS.contains(&first.as_str()) || p.question_end.is_match(line) {
        return line.to_string();
    }
    bump(rules, "terminal_period", 1);
    format!("{line}.")
}

fn clean_line(line: &str, eff: &str, rules: &mut BTreeMap<String, i64>) -> String {
    if line.is_empty() {
        return String::new();
    }
    let mut out = punct_spacing(line, rules);
    if eff == "basic_format" {
        return cap_line_start(&out, rules);
    }
    out = apply_self_corrections(&out, rules);
    out = remove_hesitations(&out, rules);
    out = punct_spacing(&out, rules);

    if matches!(eff, "quality_natural" | "quality_polished") {
        out = fix_mixed_terminal_punct(&out, rules);
        out = fix_comma_space(&out, rules);
        out = capitalize_after_sentence_end(&out, rules);
    }
    if matches!(eff, "balanced_polished" | "quality_polished") {
        out = trim_orphan_edge_commas(&out, rules);
        out = fix_comma_space(&out, rules);
        out = capitalize_after_sentence_end(&out, rules);
        out = maybe_add_terminal_period(&out, rules);
    }
    cap_line_start(&out, rules)
}

fn elapsed_ms(t0: Instant) -> f64 {
    ((t0.elapsed().as_secs_f64() * 1000.0) * 1000.0).round() / 1000.0
}

pub fn clean(raw_text: &str, mode: &str, style: &str, warning: Option<&str>) -> CleanupResult {
    let t0 = Instant::now();
    let eff_mode = if MODES.contains(&mode) {
        mode
    } else {
        DEFAULT_MODE
    };
    let mut eff_style = if STYLES.contains(&style) {
        style
    } else if warning.is_some() {
        "literal"
    } else {
        DEFAULT_STYLE
    };
    let fallback_cfg = warning.map(str::to_string).or_else(|| {
        if !MODES.contains(&mode) || !STYLES.contains(&style) {
            Some("invalid_config".to_string())
        } else {
            None
        }
    });
    if warning.is_some() {
        eff_style = "literal";
    }
    let (eff, capped) = effective_profile_for(eff_mode, eff_style);
    let norm = normalize_raw(raw_text);

    if norm.is_empty() {
        return CleanupResult {
            text: String::new(),
            cleanup_version: CLEANUP_VERSION.to_string(),
            mode: Some(eff_mode.to_string()),
            style: Some(eff_style.to_string()),
            effective_profile: eff.to_string(),
            capped,
            rules: BTreeMap::new(),
            fallback_reason: Some("empty_input".to_string()),
            cleanup_ms: elapsed_ms(t0),
        };
    }

    if eff == "whitespace_only" {
        return CleanupResult {
            text: norm,
            cleanup_version: CLEANUP_VERSION.to_string(),
            mode: Some(eff_mode.to_string()),
            style: Some(eff_style.to_string()),
            effective_profile: eff.to_string(),
            capped,
            rules: BTreeMap::new(),
            fallback_reason: fallback_cfg,
            cleanup_ms: elapsed_ms(t0),
        };
    }

    let mut rules = BTreeMap::new();
    let cleaned = norm
        .lines()
        .map(|l| clean_line(l, eff, &mut rules))
        .collect::<Vec<_>>()
        .join("\n");
    if cleaned.trim().is_empty() {
        return CleanupResult {
            text: norm,
            cleanup_version: CLEANUP_VERSION.to_string(),
            mode: Some(eff_mode.to_string()),
            style: Some(eff_style.to_string()),
            effective_profile: eff.to_string(),
            capped,
            rules: BTreeMap::new(),
            fallback_reason: Some("empty_output".to_string()),
            cleanup_ms: elapsed_ms(t0),
        };
    }

    CleanupResult {
        text: cleaned,
        cleanup_version: CLEANUP_VERSION.to_string(),
        mode: Some(eff_mode.to_string()),
        style: Some(eff_style.to_string()),
        effective_profile: eff.to_string(),
        capped,
        rules,
        fallback_reason: fallback_cfg,
        cleanup_ms: elapsed_ms(t0),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn precedence_and_literal() {
        let raw = "  um,   Thursday,   actually   Friday   at  2:30 PM  ";
        let norm = normalize_raw(raw);
        for mode in MODES {
            let res = clean(raw, mode, "literal", None);
            assert_eq!(res.text, norm);
            assert_eq!(res.effective_profile, "whitespace_only");
            assert!(res.rules.is_empty());
            assert_eq!(res.capped, *mode != "fast");
        }
        for style in ["natural", "polished"] {
            let res = clean(raw, "fast", style, None);
            assert_eq!(res.effective_profile, "basic_format");
            assert_eq!(res.capped, style != "natural");
            assert!(res.text.contains("Thursday") && res.text.contains("actually"));
        }
        let r_nat = clean("we checked local storage today", "balanced", "natural", None);
        let r_pol = clean("we checked local storage today", "balanced", "polished", None);
        assert!(!r_nat.text.ends_with('.') && r_pol.text.ends_with('.'));
        let r_q = clean("checked storage!! next step,. keep audio", "quality", "natural", None);
        assert!(!r_q.text.contains("!!") && !r_q.text.contains(",.") && r_q.text.contains("Next step"));
    }

    #[test]
    fn positive_corrections_match_python() {
        let cases = [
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
        ];
        for mode in ["balanced", "quality"] {
            for style in ["natural", "polished"] {
                for (inp, expected, rule_id) in cases {
                    let res = clean(inp, mode, style, None);
                    let mut exp = expected.to_string();
                    if style == "polished"
                        && !expected.ends_with(['.', '!', '?'])
                        && expected.split_whitespace().count() >= 3
                    {
                        exp.push('.');
                    }
                    assert_eq!(res.text, exp, "mode={mode} style={style} inp={inp}");
                    assert!(res.rules.contains_key(rule_id), "missing {rule_id} for {inp}: {:?}", res.rules);
                }
            }
        }
    }

    #[test]
    fn preserves_meaning_guards_acronyms_paths_and_idempotency() {
        let cases: &[(&str, &[&str])] = &[
            ("not approved yet", &["not", "approved", "yet"]),
            ("₱1,250 per box, not per item", &["₱1,250", "per box", "not", "per item"]),
            ("fifteen thousand pesos, sorry, fifty dollars", &["fifteen thousand pesos", "sorry", "fifty dollars"]),
            ("Thursday or Friday, actually Friday might work", &["Thursday or Friday", "actually", "Friday might work"]),
            ("10 boxes, actually 12 items", &["10 boxes", "actually", "12 items"]),
            ("From Monday to Wednesday, actually wait.", &["Monday", "Wednesday", "actually", "wait"]),
            ("Between 9 am and 11 am, sorry, check again.", &["9 am", "11 am", "sorry", "check again"]),
            ("Not Thursday, actually Friday.", &["Not Thursday", "actually", "Friday"]),
            ("Maybe Monday, actually Tuesday?", &["Maybe Monday", "actually", "Tuesday"]),
            ("Thursday, actually Friday, I mean Monday.", &["Thursday", "Friday", "Monday"]),
            ("Monday, actually Monday.", &["Monday, actually Monday"]),
            ("Wait, we should check e.g. memory and disk.", &["e.g.", "memory", "disk"]),
            ("Meeting notes: Dr. Santos arrived at 10 a.m. early.", &["Dr. Santos", "10 a.m."]),
            ("Wait... keep the pause intact.", &["Wait...", "pause intact"]),
            ("-10 kg, sorry, 20 kg", &["-10 kg", "20 kg"]),
            ("1/2 kg, sorry, 3 kg", &["1/2 kg", "3 kg"]),
            ("5-10 days, sorry, 12 days", &["5-10 days", "12 days"]),
            ("10:30, sorry, 11 hours", &["10:30", "11 hours"]),
            ("Send the UM report", &["UM report"]),
            ("Contact ERM tomorrow", &["ERM tomorrow"]),
            ("The measurement is 10 um", &["10 um"]),
            ("UH is closed today", &["UH is closed"]),
            ("Monday, uh, actually Friday", &["Monday", "actually Friday"]),
            (r"Open C:\a\..\b before running.", &[r"C:\a\..\b"]),
            ("Visit https://example.com/a,b?x=1 for details.", &["https://example.com/a,b?x=1"]),
            ("iPhone 16 Pro and macOS settings stay untouched.", &["iPhone", "macOS", "untouched"]),
            ("Hindi Thursday, Friday pala", &["Hindi", "Thursday", "Friday pala"]),
            ("Hindi Thursday, ay Friday pala.", &["Hindi Thursday", "Friday pala"]),
            ("Thursday or Friday, ay Friday pala.", &["Thursday or Friday", "Friday pala"]),
            ("Php 15,000, sorry, USD 500 yung quote.", &["Php 15,000", "USD 500"]),
            ("um", &["um"]),
        ];
        for (text, req) in cases {
            for mode in MODES {
                for style in STYLES {
                    let res = clean(text, mode, style, None);
                    let low = res.text.to_lowercase();
                    for r in *req {
                        assert!(low.contains(&r.to_lowercase()), "[{mode}/{style}] missing {r:?} in {:?} from {text:?}", res.text);
                    }
                    let res2 = clean(&res.text, mode, style, None);
                    assert_eq!(res.text, res2.text, "not idempotent [{mode}/{style}] {text:?} -> {:?}", res.text);
                }
            }
        }
    }

    #[test]
    fn corrupt_config_falls_back_to_literal() {
        let dir = std::env::temp_dir().join(format!("scribe_cleanup_cfg_{}", uuid::Uuid::new_v4()));
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join("cleanup15.json"), "{bad json").unwrap();
        let cfg = CleanupConfig::open(&dir);
        assert_eq!(cfg.warning.as_deref(), Some("invalid_config"));
        assert_eq!(cfg.style, "literal");
        let res = clean("  um, Thursday, actually Friday  ", &cfg.mode, &cfg.style, cfg.warning.as_deref());
        assert_eq!(res.text, "um, Thursday, actually Friday");
        assert_eq!(res.fallback_reason.as_deref(), Some("invalid_config"));
        let _ = fs::remove_dir_all(&dir);
    }
}
