use crate::cleanup::{normalize_raw, CleanupResult, CLEANUP_VERSION};
use crate::ledger::{self, now_secs, OwnerFence};
use crate::paths::is_safe_file_for_unlink;
use regex::Regex;
use rusqlite::{params, Connection, OptionalExtension};
use serde_json::{json, Value};
use std::collections::{BTreeMap, HashSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;
use std::time::Duration;
use uuid::Uuid;

fn hex32(uid: &str) -> bool {
    uid.len() == 32 && uid.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}

fn sanitize_rules_json(rules: Option<&Value>) -> String {
    static KEY_RE: OnceLock<Regex> = OnceLock::new();
    let re = KEY_RE.get_or_init(|| Regex::new(r"^[a-z0-9_]{1,48}$").unwrap());
    let mut clean = BTreeMap::new();
    if let Some(map) = rules.and_then(Value::as_object) {
        for (k, v) in map {
            if re.is_match(k) {
                if let Some(n) = v.as_i64().filter(|&n| n > 0) {
                    clean.insert(k.clone(), n);
                }
            }
        }
    }
    serde_json::to_string(&clean).unwrap_or_else(|_| "{}".to_string())
}

fn safe_unlink(path: &Path) -> bool {
    match fs::remove_file(path) {
        Ok(()) => true,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => true,
        Err(_) => false,
    }
}

fn count_words(text: &str) -> i64 {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"\w+(?:'\w+)?").unwrap())
        .find_iter(text)
        .count() as i64
}

pub struct Store {
    pub root: PathBuf,
    pub audio_dir: PathBuf,
    pub db: Connection,
    pub fence: OwnerFence,
}

impl Store {
    pub fn open(root: impl AsRef<Path>) -> Result<Self, String> {
        let root = root.as_ref().to_path_buf();
        fs::create_dir_all(&root).map_err(|e| format!("create profile dir: {e}"))?;
        let audio_dir = root.join("takes");
        fs::create_dir_all(&audio_dir).map_err(|e| format!("create takes dir: {e}"))?;
        let mut fence = OwnerFence::acquire(root.join("delivery.lock"))?;
        let db = Connection::open(root.join("nova.sqlite3"))
            .map_err(|e| format!("open nova.sqlite3: {e}"))?;
        db.busy_timeout(Duration::from_secs(2))
            .map_err(|e| e.to_string())?;
        db.execute_batch("PRAGMA foreign_keys=ON; PRAGMA synchronous=FULL; PRAGMA secure_delete=ON;")
            .map_err(|e| e.to_string())?;
        let user_version: i64 = db
            .query_row("PRAGMA user_version", [], |r| r.get(0))
            .map_err(|e| e.to_string())?;
        if user_version > 1 {
            return Err("Newer database".into());
        }
        db.execute_batch(
            r#"
            BEGIN IMMEDIATE;
            CREATE TABLE IF NOT EXISTS config(id INTEGER PRIMARY KEY CHECK(id=1), days INTEGER NOT NULL);
            INSERT OR IGNORE INTO config VALUES(1,0);
            CREATE TABLE IF NOT EXISTS records(
              id TEXT PRIMARY KEY, kind TEXT NOT NULL, created REAL NOT NULL, finished REAL,
              rev INTEGER DEFAULT 0, model TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs(
              id TEXT PRIMARY KEY REFERENCES records ON DELETE CASCADE,
              state TEXT NOT NULL CHECK(state IN ('recording','queued','running','failed','held','done')),
              attempts INTEGER DEFAULT 0, error TEXT, generation INTEGER DEFAULT 0);
            CREATE INDEX IF NOT EXISTS state_idx ON jobs(state);
            CREATE TABLE IF NOT EXISTS segments(
              segment TEXT PRIMARY KEY, record TEXT REFERENCES records ON DELETE CASCADE,
              start_ms INTEGER, end_ms INTEGER, speaker TEXT);
            CREATE TABLE IF NOT EXISTS versions(
              record TEXT REFERENCES records ON DELETE CASCADE, revision INTEGER, source TEXT,
              body TEXT NOT NULL, created REAL, PRIMARY KEY(record,revision));
            CREATE TABLE IF NOT EXISTS version_meta(
              record TEXT NOT NULL,
              revision INTEGER NOT NULL,
              cleanup_version TEXT,
              mode TEXT,
              style TEXT,
              effective_profile TEXT,
              rules_json TEXT,
              fallback_reason TEXT,
              cleanup_ms REAL,
              PRIMARY KEY(record, revision),
              FOREIGN KEY(record, revision) REFERENCES versions(record, revision) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS migrated(key TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS usage(
              id INTEGER PRIMARY KEY,
              at REAL NOT NULL,
              words INTEGER NOT NULL,
              audio_ms INTEGER,
              app TEXT NOT NULL
            );
            PRAGMA user_version=1;
            COMMIT;
            "#,
        )
        .map_err(|e| format!("init schema: {e}"))?;

        ledger::init_schema(&db)?;
        let _ = ledger::recover(&db, &mut fence)?;

        db.execute(
            "UPDATE jobs SET state='queued',error='Interrupted' WHERE state IN ('recording','running')",
            [],
        )
        .map_err(|e| e.to_string())?;

        let store = Self {
            root,
            audio_dir,
            db,
            fence,
        };
        let _ = store.sweep();
        let _ = store.cleanup_discarded_files();

        let missing_ids: Vec<String> = {
            let mut stmt = store
                .db
                .prepare("SELECT id FROM jobs WHERE state IN ('queued','failed')")
                .map_err(|e| e.to_string())?;
            let rows = stmt
                .query_map([], |r| r.get(0))
                .map_err(|e| e.to_string())?;
            rows.filter_map(Result::ok).collect()
        };
        for id in missing_ids {
            if let Ok(p) = store.pcm_path(&id) {
                if !p.exists() {
                    let _ = store.db.execute(
                        "UPDATE jobs SET state='failed',error='Missing audio' WHERE id=?1",
                        params![id],
                    );
                }
            }
        }
        Ok(store)
    }

    pub fn pcm_path(&self, uid: &str) -> Result<PathBuf, String> {
        if !hex32(uid) {
            return Err("invalid record id".into());
        }
        Ok(self.audio_dir.join(format!("{uid}.pcm")))
    }

    pub fn days(&self) -> Result<i64, String> {
        self.db
            .query_row("SELECT days FROM config WHERE id=1", [], |r| r.get(0))
            .map_err(|e| e.to_string())
    }

    pub fn sweep(&self) -> usize {
        let days = self.days().unwrap_or(0);
        if days >= 0 {
            let cutoff = now_secs() - 86400.0 * (days as f64);
            let _ = self.db.execute(
                "DELETE FROM records WHERE kind='dictation' AND finished IS NOT NULL AND (?1=0 OR finished<=?2)
                 AND NOT EXISTS (SELECT 1 FROM delivery_intents di WHERE di.record_id=records.id AND di.state IN ('reserved','sending','uncertain'))",
                params![days, cutoff],
            );
        }
        let mut keep = HashSet::new();
        if let Ok(mut stmt) = self
            .db
            .prepare("SELECT id FROM jobs WHERE state NOT IN ('done','held')")
        {
            if let Ok(rows) = stmt.query_map([], |r| r.get::<_, String>(0)) {
                for id in rows.flatten() {
                    keep.insert(id);
                }
            }
        }
        let mut pending = 0usize;
        if let Ok(entries) = fs::read_dir(&self.audio_dir) {
            for entry in entries.flatten() {
                let path = entry.path();
                if path.extension().and_then(|e| e.to_str()) == Some("pcm") {
                    if let Some(stem) = path.file_stem().and_then(|s| s.to_str()) {
                        if hex32(stem) && !keep.contains(stem) && !safe_unlink(&path) {
                            pending += 1;
                        }
                    }
                }
            }
        }
        pending
    }

    pub fn set_retention(&self, days: i64) -> Result<(), String> {
        if !matches!(days, 0 | 1 | 7 | 30 | 90 | -1) {
            return Err("invalid retention".into());
        }
        self.db
            .execute("UPDATE config SET days=?1 WHERE id=1", params![days])
            .map_err(|e| e.to_string())?;
        self.sweep();
        Ok(())
    }

    pub fn new_record(&self, model: &str) -> Result<String, String> {
        let uid = Uuid::new_v4().simple().to_string();
        let tx = self.db.unchecked_transaction().map_err(|e| e.to_string())?;
        tx.execute(
            "INSERT INTO records(id,kind,created,model) VALUES(?1,'dictation',?2,?3)",
            params![uid, now_secs(), model],
        )
        .map_err(|e| e.to_string())?;
        tx.execute(
            "INSERT INTO jobs(id,state) VALUES(?1,'recording')",
            params![uid],
        )
        .map_err(|e| e.to_string())?;
        tx.commit().map_err(|e| e.to_string())?;
        Ok(uid)
    }

    pub fn queue(&self, uid: &str) -> Result<(), String> {
        let changed = self
            .db
            .execute(
                "UPDATE jobs SET state='queued' WHERE id=?1 AND state='recording'",
                params![uid],
            )
            .map_err(|e| e.to_string())?;
        if changed == 0 {
            return Err("Conflict".into());
        }
        Ok(())
    }

    pub fn claim(&self, uid: &str) -> Result<i64, String> {
        let gen: Option<i64> = self
            .db
            .query_row(
                r#"UPDATE jobs SET state='running',generation=generation+1,attempts=attempts+1,error=NULL
                   WHERE id=?1 AND state IN ('queued','failed') RETURNING generation"#,
                params![uid],
                |r| r.get(0),
            )
            .optional()
            .map_err(|e| e.to_string())?;
        gen.ok_or_else(|| "Conflict".to_string())
    }

    pub fn commit(
        &self,
        uid: &str,
        gen: i64,
        raw_text: &str,
        ms: i64,
        engine_label: Option<&str>,
        cleaned: &CleanupResult,
    ) -> Result<(String, bool), String> {
        let norm = normalize_raw(raw_text);
        let final_clean = if !cleaned.text.trim().is_empty() {
            cleaned.text.clone()
        } else {
            norm
        };
        if final_clean.trim().is_empty() {
            return Err("empty transcript".into());
        }
        let meta = cleaned.metadata();
        let rules_json = sanitize_rules_json(meta.get("rules"));

        let tx = self.db.unchecked_transaction().map_err(|e| e.to_string())?;
        let ok = tx
            .execute(
                r#"UPDATE jobs SET error=NULL WHERE id=?1 AND state='running' AND generation=?2
                   AND EXISTS(SELECT 1 FROM records WHERE id=?1 AND rev=0)"#,
                params![uid, gen],
            )
            .map_err(|e| e.to_string())?;
        if ok == 0 {
            return Err("Conflict".into());
        }
        if let Some(label) = engine_label {
            tx.execute(
                "UPDATE records SET model=?1 WHERE id=?2",
                params![label, uid],
            )
            .map_err(|e| e.to_string())?;
        }
        let seg_id = Uuid::new_v4().simple().to_string();
        tx.execute(
            "INSERT INTO segments VALUES(?1,?2,0,?3,NULL)",
            params![seg_id, uid, ms],
        )
        .map_err(|e| e.to_string())?;
        let ts = now_secs();
        tx.execute(
            "INSERT INTO versions VALUES(?1,1,'Original',?2,?3)",
            params![uid, raw_text, ts],
        )
        .map_err(|e| e.to_string())?;
        tx.execute(
            "INSERT INTO versions VALUES(?1,2,'Cleaned',?2,?3)",
            params![uid, final_clean, ts],
        )
        .map_err(|e| e.to_string())?;
        tx.execute(
            r#"INSERT INTO version_meta(
                 record, revision, cleanup_version, mode, style, effective_profile,
                 rules_json, fallback_reason, cleanup_ms
               ) VALUES(?1,2,?2,?3,?4,?5,?6,?7,?8)"#,
            params![
                uid,
                meta.get("cleanup_version").and_then(Value::as_str).unwrap_or(CLEANUP_VERSION),
                meta.get("mode").and_then(Value::as_str),
                meta.get("style").and_then(Value::as_str),
                meta.get("effective_profile").and_then(Value::as_str),
                rules_json,
                meta.get("fallback_reason").and_then(Value::as_str),
                meta.get("cleanup_ms").and_then(Value::as_f64),
            ],
        )
        .map_err(|e| e.to_string())?;
        tx.execute("UPDATE records SET rev=2 WHERE id=?1", params![uid])
            .map_err(|e| e.to_string())?;
        tx.execute(
            "UPDATE jobs SET state='held',error=NULL WHERE id=?1",
            params![uid],
        )
        .map_err(|e| e.to_string())?;
        tx.commit().map_err(|e| e.to_string())?;

        let unlink_ok = self.pcm_path(uid).map(|p| safe_unlink(&p)).unwrap_or(false);
        Ok((final_clean, unlink_ok))
    }

    pub fn fail_recording(&self, uid: &str, reason: &str) -> bool {
        self.db
            .execute(
                "UPDATE jobs SET state='failed',generation=generation+1,attempts=attempts+1,error=?1 WHERE id=?2 AND state='recording'",
                params![reason, uid],
            )
            .map(|n| n > 0)
            .unwrap_or(false)
    }

    pub fn fail(&self, uid: &str, gen: i64, reason: &str) {
        let _ = self.db.execute(
            "UPDATE jobs SET state='failed',error=?1 WHERE id=?2 AND state='running' AND generation=?3",
            params![reason, uid, gen],
        );
    }

    pub fn stats(&self, uid: &str) -> Option<(i64, Option<i64>)> {
        self.db
            .query_row(
                r#"SELECT v.body,(SELECT SUM(end_ms-start_ms) FROM segments WHERE record=r.id)
                   FROM records r JOIN versions v ON v.record=r.id AND v.revision=r.rev WHERE r.id=?1"#,
                params![uid],
                |r| Ok((count_words(&r.get::<_, String>(0)?), r.get::<_, Option<i64>>(1)?)),
            )
            .optional()
            .ok()
            .flatten()
    }

    pub fn write_usage(&self, words: i64, audio_ms: Option<i64>, app: &str) {
        let clean_name = app.split_whitespace().collect::<Vec<_>>().join(" ");
        let trimmed: String = clean_name.chars().take(80).collect();
        let name = if trimmed.is_empty() {
            "Scribe"
        } else {
            &trimmed
        };
        let _ = self.db.execute(
            "INSERT INTO usage(at,words,audio_ms,app) VALUES(?1,?2,?3,?4)",
            params![now_secs(), words, audio_ms, name],
        );
    }

    pub fn note_usage(&self, uid: &str, app: &str) {
        if let Some((words, audio_ms)) = self.stats(uid) {
            self.write_usage(words, audio_ms, app);
        }
    }

    pub fn ack(&self, uid: &str) -> Result<(), String> {
        let st = self.stats(uid);
        let tx = self.db.unchecked_transaction().map_err(|e| e.to_string())?;
        let changed = tx
            .execute("UPDATE jobs SET state='done' WHERE id=?1 AND state='held'", params![uid])
            .map_err(|e| e.to_string())?;
        if changed == 0 {
            return Err("Conflict".into());
        }
        let days: i64 = tx
            .query_row("SELECT days FROM config WHERE id=1", [], |r| r.get(0))
            .map_err(|e| e.to_string())?;
        if days == 0 {
            tx.execute("DELETE FROM records WHERE id=?1", params![uid])
                .map_err(|e| e.to_string())?;
        } else {
            tx.execute(
                "UPDATE records SET finished=?1 WHERE id=?2",
                params![now_secs(), uid],
            )
            .map_err(|e| e.to_string())?;
        }
        tx.commit().map_err(|e| e.to_string())?;
        if let Some((words, audio_ms)) = st {
            self.write_usage(words, audio_ms, "Scribe");
        }
        Ok(())
    }

    pub fn edit(&self, uid: &str, rev: i64, text: &str) -> Result<(), String> {
        if text.trim().is_empty() {
            return Err("empty edit".into());
        }
        let tx = self.db.unchecked_transaction().map_err(|e| e.to_string())?;
        let changed = tx
            .execute(
                "UPDATE records SET rev=rev+1 WHERE id=?1 AND rev=?2 AND rev>=2",
                params![uid, rev],
            )
            .map_err(|e| e.to_string())?;
        if changed == 0 {
            return Err("Conflict".into());
        }
        tx.execute(
            "INSERT INTO versions VALUES(?1,?2,'Manual',?3,?4)",
            params![uid, rev + 1, text, now_secs()],
        )
        .map_err(|e| e.to_string())?;
        tx.commit().map_err(|e| e.to_string())
    }

    pub fn delete_record(&self, uid: &str) -> Result<bool, String> {
        let _ = self.pcm_path(uid)?;
        let tx = self.db.unchecked_transaction().map_err(|e| e.to_string())?;
        tx.execute(
            "INSERT OR IGNORE INTO discarded_audio_cleanup(record_id) VALUES(?1)",
            params![uid],
        )
        .map_err(|e| e.to_string())?;
        let changed = tx
            .execute("DELETE FROM records WHERE id=?1", params![uid])
            .map_err(|e| e.to_string())?;
        if changed != 1 {
            return Ok(false);
        }
        tx.commit().map_err(|e| e.to_string())?;
        Ok(true)
    }

    pub fn cleanup_discarded_files(&self) -> usize {
        let mut targets: Vec<(Option<String>, String)> = Vec::new();
        if let Ok(mut stmt) = self
            .db
            .prepare("SELECT request_id,record_id FROM delivery_intents WHERE local_discarded=1 AND cleanup_pending=1")
        {
            if let Ok(rows) = stmt.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))) {
                for row in rows.flatten() {
                    targets.push((Some(row.0), row.1));
                }
            }
        }
        if let Ok(mut stmt) = self.db.prepare("SELECT record_id FROM discarded_audio_cleanup") {
            if let Ok(rows) = stmt.query_map([], |r| r.get::<_, String>(0)) {
                for uid in rows.flatten() {
                    targets.push((None, uid));
                }
            }
        }
        for (req, uid) in targets {
            let Ok(pcm) = self.pcm_path(&uid) else {
                continue;
            };
            let wav = self.root.join("diagnostic-recordings").join(format!("{uid}.wav"));
            let mut ok = true;
            for item in [pcm, wav] {
                if !is_safe_file_for_unlink(&self.root, &item) || !safe_unlink(&item) {
                    ok = false;
                }
            }
            if !ok {
                continue;
            }
            if let Some(request_id) = req {
                let _ = self.db.execute(
                    "UPDATE delivery_intents SET cleanup_pending=0 WHERE request_id=?1 AND local_discarded=1 AND cleanup_pending=1",
                    params![request_id],
                );
            } else {
                let _ = self.db.execute(
                    "DELETE FROM discarded_audio_cleanup WHERE record_id=?1",
                    params![uid],
                );
            }
        }
        let t1: i64 = self
            .db
            .query_row(
                "SELECT COUNT(*) FROM delivery_intents WHERE local_discarded=1 AND cleanup_pending=1",
                [],
                |r| r.get(0),
            )
            .unwrap_or(0);
        let t2: i64 = self
            .db
            .query_row("SELECT COUNT(*) FROM discarded_audio_cleanup", [], |r| r.get(0))
            .unwrap_or(0);
        (t1 + t2).max(0) as usize
    }

    pub fn delivery_status(&self, record_id: &str) -> Value {
        let row: Option<(String, i64, String, Option<i64>)> = self
            .db
            .query_row(
                r#"SELECT request_id,revision,state,(SELECT rev FROM records r WHERE r.id=delivery_intents.record_id)
                   FROM delivery_intents
                   WHERE record_id=?1 AND local_discarded=0 AND
                     (state IN ('reserved','sending','uncertain') OR
                      (state='confirmed' AND EXISTS(SELECT 1 FROM records r JOIN jobs j ON j.id=r.id
                        WHERE r.id=delivery_intents.record_id AND r.rev=delivery_intents.revision AND j.state='held')))
                   ORDER BY CASE WHEN state IN ('reserved','sending','uncertain') THEN 0 ELSE 1 END, updated DESC LIMIT 1"#,
                params![record_id],
                |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)),
            )
            .optional()
            .ok()
            .flatten();
        match row {
            None => json!({}),
            Some((request, revision, state, current_revision)) => json!({
                "request": request,
                "revision": revision,
                "state": state,
                "current_revision": current_revision,
            }),
        }
    }

    pub fn confirm_delivered(
        &mut self,
        record_id: &str,
        request: &str,
        revision: i64,
        ack: bool,
    ) -> Result<bool, String> {
        if !ack {
            return Ok(false);
        }
        let cur = self.delivery_status(record_id);
        if cur.get("request").and_then(Value::as_str) != Some(request)
            || cur.get("revision").and_then(Value::as_i64) != Some(revision)
        {
            return Ok(false);
        }
        let state = cur.get("state").and_then(Value::as_str).unwrap_or("");
        if state == "uncertain" {
            if !ledger::resolve_uncertain_delivered(&self.db, &mut self.fence, request, revision)? {
                return Ok(false);
            }
        } else if state != "confirmed" {
            return Ok(false);
        }
        ledger::ack_confirmed(&self.db, &mut self.fence, request, revision)
    }

    pub fn discard_local(
        &mut self,
        record_id: &str,
        request: &str,
        revision: i64,
        current_revision: i64,
        ack: bool,
    ) -> Result<bool, String> {
        if !ack {
            return Ok(false);
        }
        let cur = self.delivery_status(record_id);
        if cur.get("request").and_then(Value::as_str) != Some(request)
            || cur.get("revision").and_then(Value::as_i64) != Some(revision)
            || cur.get("current_revision").and_then(Value::as_i64) != Some(current_revision)
            || cur.get("state").and_then(Value::as_str) != Some("uncertain")
        {
            return Ok(false);
        }
        ledger::discard_uncertain_local(
            &self.db,
            &mut self.fence,
            request,
            revision,
            current_revision,
            true,
        )
    }

    pub fn listing(&self) -> Result<Value, String> {
        self.sweep();
        let days = self.days()?;
        let mut stmt = self
            .db
            .prepare(
                r#"SELECT id,records.created,rev,state,attempts,error,model,substr(body,1,110) AS preview
                   FROM records JOIN jobs USING(id)
                   LEFT JOIN versions ON record=id AND revision=rev
                   ORDER BY state='done',records.created DESC"#,
            )
            .map_err(|e| e.to_string())?;
        let rows: Vec<Value> = stmt
            .query_map([], |r| {
                Ok(json!({
                    "id": r.get::<_, String>(0)?,
                    "created": r.get::<_, f64>(1)?,
                    "rev": r.get::<_, i64>(2)?,
                    "state": r.get::<_, String>(3)?,
                    "attempts": r.get::<_, i64>(4)?,
                    "error": r.get::<_, Option<String>>(5)?,
                    "model": r.get::<_, String>(6)?,
                    "preview": r.get::<_, Option<String>>(7)?,
                }))
            })
            .map_err(|e| e.to_string())?
            .filter_map(Result::ok)
            .collect();
        Ok(json!({ "days": days, "rows": rows }))
    }

    pub fn read_versions(&self, uid: &str) -> Result<Vec<Value>, String> {
        let mut stmt = self
            .db
            .prepare(
                r#"SELECT v.revision, v.source, v.body, v.created,
                          m.cleanup_version, m.mode, m.style, m.effective_profile,
                          m.rules_json, m.fallback_reason, m.cleanup_ms
                   FROM versions v
                   LEFT JOIN version_meta m ON m.record=v.record AND m.revision=v.revision
                   WHERE v.record=?1
                   ORDER BY v.revision DESC"#,
            )
            .map_err(|e| e.to_string())?;
        let rows = stmt
            .query_map(params![uid], |r| {
                Ok(json!({
                    "revision": r.get::<_, i64>(0)?,
                    "source": r.get::<_, String>(1)?,
                    "body": r.get::<_, String>(2)?,
                    "created": r.get::<_, f64>(3)?,
                    "cleanup_version": r.get::<_, Option<String>>(4)?,
                    "mode": r.get::<_, Option<String>>(5)?,
                    "style": r.get::<_, Option<String>>(6)?,
                    "effective_profile": r.get::<_, Option<String>>(7)?,
                    "rules_json": r.get::<_, Option<String>>(8)?,
                    "fallback_reason": r.get::<_, Option<String>>(9)?,
                    "cleanup_ms": r.get::<_, Option<f64>>(10)?,
                }))
            })
            .map_err(|e| e.to_string())?
            .filter_map(Result::ok)
            .collect();
        Ok(rows)
    }

    pub fn pending(&self) -> Value {
        let id: Option<String> = self
            .db
            .query_row(
                r#"SELECT id FROM jobs JOIN records USING(id)
                   WHERE state IN ('queued','failed','held') ORDER BY created LIMIT 1"#,
                [],
                |r| r.get(0),
            )
            .optional()
            .ok()
            .flatten();
        match id {
            Some(uid) => self.status(&uid),
            None => json!({}),
        }
    }

    pub fn status(&self, uid: &str) -> Value {
        let row: Option<(String, String, i64, Option<String>)> = self
            .db
            .query_row(
                "SELECT id,state,attempts,error FROM jobs WHERE id=?1",
                params![uid],
                |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)),
            )
            .optional()
            .ok()
            .flatten();
        let Some((id, state, attempts, reason)) = row else {
            return json!({});
        };
        let mut obj = json!({
            "id": id,
            "state": state,
            "attempts": attempts,
            "reason": reason,
        });
        if state == "held" {
            let held = self
                .read_versions(&id)
                .ok()
                .and_then(|v| v.first().and_then(|x| x.get("body").and_then(Value::as_str)).map(str::to_string))
                .unwrap_or_default();
            obj["held"] = Value::String(held);
        } else {
            obj["audio"] = Value::Bool(true);
        }
        obj
    }

    pub fn current_revision(&self, uid: &str) -> Option<i64> {
        self.db
            .query_row("SELECT rev FROM records WHERE id=?1", params![uid], |r| r.get(0))
            .optional()
            .ok()
            .flatten()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::cleanup::clean;

    #[test]
    fn schema_v1_compat_and_delivery_triggers() {
        let dir = std::env::temp_dir().join(format!("scribe_store_test_{}", Uuid::new_v4()));
        fs::create_dir_all(&dir).unwrap();
        let mut store = Store::open(&dir).unwrap();
        let uid = store.new_record("TinyASR").unwrap();
        fs::write(store.pcm_path(&uid).unwrap(), vec![0u8; 6400]).unwrap();
        store.queue(&uid).unwrap();
        let gen = store.claim(&uid).unwrap();
        let c = clean("um, Thursday, actually Friday", "balanced", "natural", None);
        let (text, unlinked) = store
            .commit(&uid, gen, "um, Thursday, actually Friday", 200, Some("TinyASR"), &c)
            .unwrap();
        assert_eq!(text, "Friday");
        assert!(unlinked);
        assert_eq!(store.read_versions(&uid).unwrap().len(), 2);

        // Claim & begin delivery -> record delete trigger must block
        let req = Uuid::new_v4().simple().to_string();
        let ticket = Uuid::new_v4().simple().to_string();
        assert!(ledger::claim(&store.db, &mut store.fence, &req, &ticket, &uid, 2, now_secs() + 10.0).unwrap());
        assert_eq!(ledger::begin(&store.db, &mut store.fence, &req).unwrap().as_deref(), Some("Friday"));
        assert!(store.db.execute("DELETE FROM records WHERE id=?1", params![uid]).is_err());

        // Mark uncertain, resolve delivered, ack confirmed, usage logged
        assert!(ledger::finish_uncertain(&store.db, &mut store.fence, &req).unwrap());
        store.note_usage(&uid, "notepad.exe");
        let usage_count: i64 = store
            .db
            .query_row("SELECT COUNT(*) FROM usage", [], |r| r.get(0))
            .unwrap();
        assert_eq!(usage_count, 1);
        assert!(store.confirm_delivered(&uid, &req, 2, true).unwrap());
        assert!(store.listing().unwrap()["rows"].as_array().unwrap().is_empty());

        drop(store);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn opens_copy_of_existing_stage_user_db_read_write_safely() {
        let src = Path::new(env!("CARGO_MANIFEST_DIR"))
            .parent()
            .unwrap()
            .join("profiles")
            .join("stage_user")
            .join("nova.sqlite3");
        if !src.is_file() {
            return;
        }
        let dir = std::env::temp_dir().join(format!("scribe_stage_copy_{}", Uuid::new_v4()));
        fs::create_dir_all(&dir).unwrap();
        fs::copy(&src, dir.join("nova.sqlite3")).unwrap();
        let store = Store::open(&dir).unwrap();
        let list = store.listing().unwrap();
        assert!(list.get("days").is_some());
        let usage_before: i64 = store
            .db
            .query_row("SELECT COUNT(*) FROM usage", [], |r| r.get(0))
            .unwrap();
        println!("Copied stage_user DB opened OK: usage_rows={usage_before}, days={}", list["days"]);
        let uid = store.new_record("TinyASR").unwrap();
        store.queue(&uid).unwrap();
        let gen = store.claim(&uid).unwrap();
        let c = clean("test smoke", "balanced", "natural", None);
        store.commit(&uid, gen, "test smoke", 100, Some("TinyASR"), &c).unwrap();
        store.ack(&uid).unwrap();
        let usage_after: i64 = store
            .db
            .query_row("SELECT COUNT(*) FROM usage", [], |r| r.get(0))
            .unwrap();
        assert_eq!(usage_after, usage_before + 1);
        drop(store);
        let _ = fs::remove_dir_all(&dir);
    }
}
