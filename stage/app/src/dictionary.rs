use crate::paths::atomic_write_bytes;
use regex::Regex;
use serde::{Deserialize, Serialize};
use std::collections::HashSet;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;
use std::time::{SystemTime, UNIX_EPOCH};

const MAX_TERMS: usize = 200;
const MAX_CONTEXT_BYTES: usize = 3500;

const STOPS: &[&str] = &[
    "a", "an", "the", "and", "or", "but", "if", "then", "so", "to", "of", "in", "on", "at",
    "for", "from", "with", "as", "by", "is", "am", "are", "was", "were", "be", "been", "being",
    "it", "its", "this", "that", "these", "those", "i", "you", "we", "he", "she", "they", "me",
    "my", "your", "our", "not", "no", "yes", "ok", "okay", "do", "did", "does", "have", "has",
    "had", "will", "would", "can", "could", "should", "just", "about", "into", "over", "after",
    "before", "up", "down", "out", "what", "when", "where", "who", "how", "there", "here",
];

fn token_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*").unwrap())
}

fn is_stop(term_lower: &str) -> bool {
    STOPS.contains(&term_lower)
}

pub fn tokenize(text: &str) -> Vec<String> {
    token_re()
        .find_iter(text)
        .map(|m| m.as_str().to_string())
        .collect()
}

fn keep_term(term: &str) -> bool {
    if term.is_empty() || term.bytes().all(|b| b.is_ascii_digit()) {
        return false;
    }
    let lower = term.to_lowercase();
    if is_stop(&lower) {
        return false;
    }
    let char_len = term.chars().count();
    if char_len >= 3 {
        return true;
    }
    char_len == 2
        && (term.chars().all(|c| !c.is_alphabetic() || c.is_uppercase())
            && term.chars().any(|c| c.is_alphabetic())
            || term.chars().any(|c| c.is_ascii_digit()))
}

#[derive(Debug, Clone, PartialEq, Eq)]
enum Op {
    Equal(usize, usize, usize, usize),
    Delete(usize, usize, usize, usize),
    Insert(usize, usize, usize, usize),
    Replace(usize, usize, usize, usize),
}

/// Computes diff opcodes matching Python's difflib intent on casefolded token slices.
fn diff_opcodes(a: &[String], b: &[String]) -> Vec<Op> {
    let n = a.len();
    let m = b.len();
    // Standard LCS DP table. Token lists in dictated edits are small (tens to hundreds).
    // Cap table size to guard against extreme pastes.
    if n.saturating_mul(m) > 250_000 {
        return Vec::new();
    }
    let cols = m + 1;
    let mut dp = vec![0u32; (n + 1) * cols];
    for i in (0..n).rev() {
        for j in (0..m).rev() {
            dp[i * cols + j] = if a[i] == b[j] {
                dp[(i + 1) * cols + (j + 1)] + 1
            } else {
                dp[(i + 1) * cols + j].max(dp[i * cols + (j + 1)])
            };
        }
    }
    // Extract matched pairs
    let mut matches = Vec::new();
    let (mut i, mut j) = (0usize, 0usize);
    while i < n && j < m {
        if a[i] == b[j] {
            matches.push((i, j));
            i += 1;
            j += 1;
        } else if dp[(i + 1) * cols + j] >= dp[i * cols + (j + 1)] {
            i += 1;
        } else {
            j += 1;
        }
    }
    matches.push((n, m));

    let mut ops = Vec::new();
    let (mut pi, mut pj) = (0usize, 0usize);
    for (mi, mj) in matches {
        if pi < mi || pj < mj {
            if pi == mi {
                ops.push(Op::Insert(pi, mi, pj, mj));
            } else if pj == mj {
                ops.push(Op::Delete(pi, mi, pj, mj));
            } else {
                ops.push(Op::Replace(pi, mi, pj, mj));
            }
        }
        if mi < n {
            ops.push(Op::Equal(mi, mi + 1, mj, mj + 1));
        }
        pi = mi + 1;
        pj = mj + 1;
    }
    ops
}

pub fn corrections(original: &str, edited: &str) -> Vec<String> {
    let before = tokenize(original);
    let after = tokenize(edited);
    let before_low: Vec<String> = before.iter().map(|s| s.to_lowercase()).collect();
    let after_low: Vec<String> = after.iter().map(|s| s.to_lowercase()).collect();
    let mut found = Vec::new();
    let mut seen = HashSet::new();

    for op in diff_opcodes(&before_low, &after_low) {
        let (i1, j1, j2, is_insert) = match op {
            Op::Equal(..) | Op::Delete(..) => continue,
            Op::Insert(i1, _, j1, j2) => (i1, j1, j2, true),
            Op::Replace(i1, _, j1, j2) => (i1, j1, j2, false),
        };
        if is_insert && i1 == before.len() {
            continue;
        }
        let chunk = &after[j1..j2];
        if chunk.len() > 5 {
            continue;
        }
        for term in chunk {
            if !keep_term(term) {
                continue;
            }
            let key = term.to_lowercase();
            if seen.insert(key) {
                found.push(term.clone());
            }
        }
    }
    found
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TermRow {
    pub text: String,
    #[serde(default = "default_n")]
    pub n: u64,
    #[serde(default = "default_source")]
    pub source: String,
    #[serde(default)]
    pub at: f64,
}

fn default_n() -> u64 {
    1
}

fn default_source() -> String {
    "edit".to_string()
}

#[derive(Debug, Clone, Serialize)]
pub struct TermView {
    pub text: String,
    pub n: u64,
    pub source: String,
}

#[derive(Debug, Default, Serialize, Deserialize)]
struct DictionaryFile {
    #[serde(default)]
    terms: Vec<TermRow>,
}

pub struct Dictionary {
    path: PathBuf,
    rows: Vec<TermRow>,
}

fn now_secs() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0)
}

impl Dictionary {
    pub fn open(path: impl AsRef<Path>) -> Self {
        let path = path.as_ref().to_path_buf();
        let mut dict = Self {
            path,
            rows: Vec::new(),
        };
        dict.load();
        dict
    }

    fn load(&mut self) {
        self.rows.clear();
        let Ok(raw) = fs::read_to_string(&self.path) else {
            return;
        };
        let Ok(parsed) = serde_json::from_str::<DictionaryFile>(&raw) else {
            return;
        };
        self.rows = parsed
            .terms
            .into_iter()
            .filter(|r| !r.text.is_empty())
            .collect();
    }

    fn save(&self) -> Result<(), String> {
        let payload = DictionaryFile {
            terms: self.rows.iter().take(MAX_TERMS).cloned().collect(),
        };
        let json = serde_json::to_vec(&payload).map_err(|e| e.to_string())?;
        atomic_write_bytes(&self.path, &json)
    }

    pub fn list(&self) -> Vec<TermView> {
        self.rows
            .iter()
            .map(|r| TermView {
                text: r.text.clone(),
                n: r.n.max(1),
                source: if r.source.is_empty() {
                    "edit".to_string()
                } else {
                    r.source.clone()
                },
            })
            .collect()
    }

    pub fn context(&self) -> String {
        let mut parts = Vec::new();
        let mut size = 0usize;
        for row in &self.rows {
            let text = row.text.trim();
            if text.is_empty() {
                continue;
            }
            if size + text.len() + 1 > MAX_CONTEXT_BYTES {
                break;
            }
            parts.push(text);
            size += text.len() + 1;
        }
        parts.join("\n")
    }

    fn put(&mut self, term: &str, source: &str) -> bool {
        let key = term.to_lowercase();
        if let Some(pos) = self.rows.iter().position(|r| r.text.to_lowercase() == key) {
            let mut row = self.rows.remove(pos);
            row.text = term.to_string();
            row.n = row.n.max(1) + 1;
            row.at = now_secs();
            row.source = source.to_string();
            self.rows.insert(0, row);
            return false;
        }
        self.rows.insert(
            0,
            TermRow {
                text: term.to_string(),
                n: 1,
                source: source.to_string(),
                at: now_secs(),
            },
        );
        if self.rows.len() > MAX_TERMS {
            self.rows.truncate(MAX_TERMS);
        }
        true
    }

    pub fn add_manual(&mut self, text: &str) -> Result<Vec<String>, String> {
        let term = text.split_whitespace().collect::<Vec<_>>().join(" ");
        if term.is_empty()
            || term.chars().count() > 80
            || !term.chars().any(|c| c.is_alphabetic())
            || term.split_whitespace().count() > 6
        {
            return Ok(Vec::new());
        }
        let added = self.put(&term, "manual");
        self.save()?;
        Ok(if added { vec![term] } else { Vec::new() })
    }

    pub fn remove(&mut self, text: &str) -> Result<(), String> {
        let key = text
            .split_whitespace()
            .collect::<Vec<_>>()
            .join(" ")
            .to_lowercase();
        self.rows.retain(|r| r.text.to_lowercase() != key);
        self.save()
    }

    pub fn learn(&mut self, original: &str, edited: &str) -> Result<Vec<String>, String> {
        let found = corrections(original, edited);
        let mut added = Vec::new();
        for term in &found {
            if self.put(term, "edit") {
                added.push(term.clone());
            }
        }
        if !found.is_empty() {
            self.save()?;
        }
        Ok(added)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn learns_corrections_and_ignores_trailing_text() {
        assert_eq!(
            corrections("I talked to Pol in Manila", "I talked to Paul in Manila"),
            vec!["Paul"]
        );
        // Pure trailing insert after original dictation is ignored
        assert!(corrections("hello world", "hello world extra notes typed").is_empty());
        // Stop words and numbers are filtered
        assert!(corrections("go to 12", "go the 34").is_empty());
        // 2-char uppercase/alphanumeric kept
        assert_eq!(corrections("check ax api", "check AI Q1 api"), vec!["AI", "Q1"]);
    }

    #[test]
    fn manual_add_remove_and_context_cap() {
        let dir = std::env::temp_dir().join(format!("scribe_dict_test_{}", uuid::Uuid::new_v4()));
        fs::create_dir_all(&dir).unwrap();
        let path = dir.join("dictionary.json");
        let mut d = Dictionary::open(&path);
        assert_eq!(d.add_manual("  MaxiLife  ").unwrap(), vec!["MaxiLife"]);
        // Duplicate bumps count, not added
        assert!(d.add_manual("maxilife").unwrap().is_empty());
        assert_eq!(d.list()[0].n, 2);
        assert!(d.context().contains("maxilife"));
        // Invalid inputs rejected
        assert!(d.add_manual("12345").unwrap().is_empty());
        assert!(d.add_manual("one two three four five six seven").unwrap().is_empty());
        // Persist across reopen
        let d2 = Dictionary::open(&path);
        assert_eq!(d2.list().len(), 1);
        d.remove("maxilife").unwrap();
        assert!(d.list().is_empty());
        // Context byte cap
        for i in 0..190 {
            let _ = d.add_manual(&format!("WordName{}", "X".repeat(25).to_string() + &i.to_string()));
        }
        assert!(d.context().len() <= MAX_CONTEXT_BYTES);
        let _ = fs::remove_dir_all(&dir);
    }
}
