use regex::Regex;
use rusqlite::{params, Connection, OptionalExtension};
use std::fs::{self, File, OpenOptions};
use std::io::{Seek, SeekFrom, Write};
use std::os::windows::io::AsRawHandle;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;
use std::time::{SystemTime, UNIX_EPOCH};
use windows::Win32::Foundation::HANDLE;
use windows::Win32::Storage::FileSystem::{
    LockFileEx, UnlockFileEx, LOCKFILE_EXCLUSIVE_LOCK, LOCKFILE_FAIL_IMMEDIATELY,
};
use windows::Win32::System::IO::OVERLAPPED;

pub fn now_secs() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0)
}

pub struct OwnerFence {
    pub path: PathBuf,
    file: Option<File>,
    pub started: bool,
    pub recovered: bool,
}

impl OwnerFence {
    pub fn acquire(path: impl AsRef<Path>) -> Result<Self, String> {
        let path = fs::canonicalize(path.as_ref().parent().ok_or("missing parent")?)
            .unwrap_or_else(|_| path.as_ref().parent().unwrap().to_path_buf())
            .join(path.as_ref().file_name().ok_or("missing lock filename")?);
        let mut file = OpenOptions::new()
            .read(true)
            .write(true)
            .create(true)
            .truncate(false)
            .open(&path)
            .map_err(|e| format!("open delivery.lock: {e}"))?;
        let end = file.seek(SeekFrom::End(0)).map_err(|e| e.to_string())?;
        if end == 0 {
            file.write_all(b"0").map_err(|e| e.to_string())?;
            file.flush().map_err(|e| e.to_string())?;
        }
        file.seek(SeekFrom::Start(0)).map_err(|e| e.to_string())?;
        let mut overlapped = OVERLAPPED::default();
        let locked = unsafe {
            LockFileEx(
                HANDLE(file.as_raw_handle()),
                LOCKFILE_EXCLUSIVE_LOCK | LOCKFILE_FAIL_IMMEDIATELY,
                0,
                1,
                0,
                &mut overlapped,
            )
        };
        if locked.is_err() {
            return Err("profile delivery lock already held by another process".into());
        }
        Ok(Self {
            path,
            file: Some(file),
            started: false,
            recovered: false,
        })
    }

    pub fn is_held(&self) -> bool {
        self.file.is_some()
    }
}

impl Drop for OwnerFence {
    fn drop(&mut self) {
        if let Some(file) = self.file.take() {
            let mut overlapped = OVERLAPPED::default();
            unsafe {
                let _ = UnlockFileEx(HANDLE(file.as_raw_handle()), 0, 1, 0, &mut overlapped);
            }
        }
    }
}

fn valid_id(s: &str) -> bool {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"^[a-zA-Z0-9_-]{1,100}$").unwrap())
        .is_match(s)
}

pub fn init_schema(db: &Connection) -> Result<(), String> {
    db.execute_batch("PRAGMA foreign_keys=ON; PRAGMA synchronous=FULL; PRAGMA secure_delete=ON;")
        .map_err(|e| e.to_string())?;
    db.execute_batch(
        r#"
        BEGIN IMMEDIATE;
        CREATE TABLE IF NOT EXISTS delivery_intents(
          request_id TEXT PRIMARY KEY, ticket TEXT NOT NULL UNIQUE,
          record_id TEXT NOT NULL, revision INTEGER NOT NULL,
          state TEXT NOT NULL CHECK(state IN ('reserved','sending','blocked','uncertain','confirmed')),
          updated REAL NOT NULL, expires REAL NOT NULL, local_discarded INTEGER NOT NULL DEFAULT 0,
          cleanup_pending INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS discarded_audio_cleanup(record_id TEXT PRIMARY KEY);
        CREATE UNIQUE INDEX IF NOT EXISTS one_open_delivery_per_record
          ON delivery_intents(record_id) WHERE state IN ('reserved','sending','uncertain');
        COMMIT;
        "#,
    )
    .map_err(|e| format!("init delivery_intents: {e}"))?;

    // Ensure additive columns exist on older DBs (matches delivery_ledger.py)
    let mut cols = Vec::new();
    {
        let mut stmt = db
            .prepare("PRAGMA table_info(delivery_intents)")
            .map_err(|e| e.to_string())?;
        let rows = stmt
            .query_map([], |r| r.get::<_, String>(1))
            .map_err(|e| e.to_string())?;
        for r in rows {
            cols.push(r.map_err(|e| e.to_string())?);
        }
    }
    if !cols.iter().any(|c| c == "expires") {
        db.execute(
            "ALTER TABLE delivery_intents ADD COLUMN expires REAL NOT NULL DEFAULT 0",
            [],
        )
        .map_err(|e| e.to_string())?;
    }
    if !cols.iter().any(|c| c == "local_discarded") {
        db.execute(
            "ALTER TABLE delivery_intents ADD COLUMN local_discarded INTEGER NOT NULL DEFAULT 0",
            [],
        )
        .map_err(|e| e.to_string())?;
    }
    if !cols.iter().any(|c| c == "cleanup_pending") {
        db.execute(
            "ALTER TABLE delivery_intents ADD COLUMN cleanup_pending INTEGER NOT NULL DEFAULT 0",
            [],
        )
        .map_err(|e| e.to_string())?;
    }

    db.execute_batch(
        r#"
        BEGIN IMMEDIATE;
        CREATE TRIGGER IF NOT EXISTS guard_delivery_edit BEFORE UPDATE OF rev ON records
          WHEN EXISTS(SELECT 1 FROM delivery_intents d WHERE d.record_id=OLD.id AND d.state IN ('reserved','sending'))
          BEGIN SELECT RAISE(ABORT,'delivery in progress'); END;
        CREATE TRIGGER IF NOT EXISTS guard_delivery_version_update BEFORE UPDATE ON versions
          WHEN EXISTS(SELECT 1 FROM delivery_intents d WHERE d.record_id=OLD.record AND d.revision=OLD.revision AND d.state IN ('reserved','sending'))
          BEGIN SELECT RAISE(ABORT,'delivery version in progress'); END;
        CREATE TRIGGER IF NOT EXISTS guard_delivery_version_delete BEFORE DELETE ON versions
          WHEN EXISTS(SELECT 1 FROM delivery_intents d WHERE d.record_id=OLD.record AND d.revision=OLD.revision AND d.state IN ('reserved','sending'))
          BEGIN SELECT RAISE(ABORT,'delivery version in progress'); END;
        CREATE TRIGGER IF NOT EXISTS guard_delivery_version_target_insert BEFORE INSERT ON versions
          WHEN EXISTS(SELECT 1 FROM delivery_intents d WHERE d.record_id=NEW.record AND d.revision=NEW.revision AND d.state IN ('reserved','sending'))
          BEGIN SELECT RAISE(ABORT,'delivery version in progress'); END;
        CREATE TRIGGER IF NOT EXISTS guard_delivery_version_target_update BEFORE UPDATE ON versions
          WHEN EXISTS(SELECT 1 FROM delivery_intents d WHERE d.record_id=NEW.record AND d.revision=NEW.revision AND d.state IN ('reserved','sending'))
          BEGIN SELECT RAISE(ABORT,'delivery version in progress'); END;
        DROP TRIGGER IF EXISTS guard_delivery_delete;
        CREATE TRIGGER guard_delivery_delete BEFORE DELETE ON records
          WHEN EXISTS(SELECT 1 FROM delivery_intents d WHERE d.record_id=OLD.id AND (d.state IN ('reserved','sending') OR (d.state='uncertain' AND d.local_discarded=0)))
          BEGIN SELECT RAISE(ABORT,'delivery unresolved'); END;
        DROP TRIGGER IF EXISTS guard_delivery_ack;
        CREATE TRIGGER guard_delivery_ack BEFORE UPDATE OF state ON jobs
          WHEN OLD.state='held' AND NEW.state<>'held' AND EXISTS(
            SELECT 1 FROM delivery_intents d WHERE d.record_id=OLD.id AND d.state IN ('reserved','sending','uncertain')) OR
          (OLD.state='held' AND NEW.state<>'held' AND EXISTS(SELECT 1 FROM delivery_intents d WHERE d.record_id=OLD.id AND d.state='confirmed')
           AND NOT EXISTS(SELECT 1 FROM delivery_intents d JOIN records r ON r.id=d.record_id WHERE d.record_id=OLD.id AND d.state='confirmed' AND d.revision=r.rev))
          BEGIN SELECT RAISE(ABORT,'delivery unresolved'); END;
        COMMIT;
        "#,
    )
    .map_err(|e| format!("init delivery triggers: {e}"))
}

pub fn recover(db: &Connection, fence: &mut OwnerFence) -> Result<usize, String> {
    if !fence.is_held() {
        return Err("owner fence not held".into());
    }
    if fence.started || fence.recovered {
        return Err("recovery already ran".into());
    }
    fence.recovered = true;
    let now = now_secs();
    let sending = db
        .execute(
            "UPDATE delivery_intents SET state='uncertain',updated=?1 WHERE state='sending'",
            params![now],
        )
        .map_err(|e| e.to_string())?;
    db.execute(
        "UPDATE delivery_intents SET state='blocked',updated=?1 WHERE state='reserved'",
        params![now],
    )
    .map_err(|e| e.to_string())?;
    Ok(sending)
}

pub fn claim(
    db: &Connection,
    fence: &mut OwnerFence,
    request_id: &str,
    ticket: &str,
    record_id: &str,
    revision: i64,
    expires: f64,
) -> Result<bool, String> {
    if !fence.is_held() {
        return Err("owner fence not held".into());
    }
    fence.started = true;
    if !valid_id(request_id) || !valid_id(ticket) || !valid_id(record_id) || revision < 1 {
        return Ok(false);
    }
    let now = now_secs();
    if !(now < expires && expires <= now + 300.0) {
        return Ok(false);
    }
    let tx = db.unchecked_transaction().map_err(|e| e.to_string())?;
    let changed = tx
        .execute(
            r#"INSERT OR IGNORE INTO delivery_intents(request_id,ticket,record_id,revision,state,updated,expires)
               SELECT ?1,?2,?3,?4,'reserved',?5,?6 WHERE EXISTS(
                 SELECT 1 FROM records r JOIN jobs j ON j.id=r.id JOIN versions v ON v.record=r.id AND v.revision=r.rev
                 WHERE r.id=?3 AND r.rev=?4 AND j.state='held') AND NOT EXISTS(
                 SELECT 1 FROM delivery_intents d WHERE d.record_id=?3 AND d.revision=?4 AND d.state='confirmed')"#,
            params![request_id, ticket, record_id, revision, now, expires],
        )
        .map_err(|e| e.to_string())?;
    tx.commit().map_err(|e| e.to_string())?;
    Ok(changed == 1)
}

pub fn begin(db: &Connection, fence: &mut OwnerFence, request_id: &str) -> Result<Option<String>, String> {
    if !fence.is_held() {
        return Err("owner fence not held".into());
    }
    fence.started = true;
    if !valid_id(request_id) {
        return Ok(None);
    }
    let now = now_secs();
    let tx = db.unchecked_transaction().map_err(|e| e.to_string())?;
    tx.execute(
        "UPDATE delivery_intents SET state='blocked',updated=?1 WHERE request_id=?2 AND state='reserved' AND expires<=?1",
        params![now, request_id],
    )
    .map_err(|e| e.to_string())?;
    let changed = tx
        .execute(
            r#"UPDATE delivery_intents SET state='sending',updated=?1 WHERE request_id=?2 AND state='reserved' AND expires>?1
               AND EXISTS(SELECT 1 FROM records r JOIN jobs j ON j.id=r.id JOIN versions v ON v.record=r.id AND v.revision=r.rev
                 WHERE r.id=delivery_intents.record_id AND r.rev=delivery_intents.revision AND j.state='held')"#,
            params![now, request_id],
        )
        .map_err(|e| e.to_string())?;
    if changed != 1 {
        tx.commit().map_err(|e| e.to_string())?;
        return Ok(None);
    }
    let body: Option<String> = tx
        .query_row(
            "SELECT v.body FROM delivery_intents d JOIN versions v ON v.record=d.record_id AND v.revision=d.revision WHERE d.request_id=?1",
            params![request_id],
            |r| r.get(0),
        )
        .optional()
        .map_err(|e| e.to_string())?;
    tx.commit().map_err(|e| e.to_string())?;
    Ok(body)
}

pub fn finish_uncertain(db: &Connection, fence: &mut OwnerFence, request_id: &str) -> Result<bool, String> {
    if !fence.is_held() {
        return Err("owner fence not held".into());
    }
    fence.started = true;
    let changed = db
        .execute(
            "UPDATE delivery_intents SET state='uncertain',updated=?1 WHERE request_id=?2 AND state='sending'",
            params![now_secs(), request_id],
        )
        .map_err(|e| e.to_string())?;
    Ok(changed == 1 || status(db, request_id).as_deref() == Some("uncertain"))
}

pub fn cancel_reserved(db: &Connection, fence: &mut OwnerFence, request_id: &str) -> Result<bool, String> {
    if !fence.is_held() {
        return Err("owner fence not held".into());
    }
    fence.started = true;
    let changed = db
        .execute(
            "UPDATE delivery_intents SET state='blocked',updated=?1 WHERE request_id=?2 AND state='reserved'",
            params![now_secs(), request_id],
        )
        .map_err(|e| e.to_string())?;
    Ok(changed == 1 || status(db, request_id).as_deref() == Some("blocked"))
}

pub fn cancel_before_dispatch(db: &Connection, fence: &mut OwnerFence, request_id: &str) -> Result<bool, String> {
    if !fence.is_held() {
        return Err("owner fence not held".into());
    }
    fence.started = true;
    let changed = db
        .execute(
            "UPDATE delivery_intents SET state='blocked',updated=?1 WHERE request_id=?2 AND state='sending'",
            params![now_secs(), request_id],
        )
        .map_err(|e| e.to_string())?;
    Ok(changed == 1 || status(db, request_id).as_deref() == Some("blocked"))
}

pub fn resolve_uncertain_delivered(
    db: &Connection,
    fence: &mut OwnerFence,
    request_id: &str,
    revision: i64,
) -> Result<bool, String> {
    if !fence.is_held() {
        return Err("owner fence not held".into());
    }
    fence.started = true;
    let changed = db
        .execute(
            r#"UPDATE delivery_intents SET state='confirmed',updated=?1
               WHERE request_id=?2 AND revision=?3 AND state='uncertain' AND local_discarded=0
                 AND EXISTS(SELECT 1 FROM records r JOIN jobs j ON j.id=r.id WHERE r.id=delivery_intents.record_id AND r.rev=delivery_intents.revision AND j.state='held')"#,
            params![now_secs(), request_id, revision],
        )
        .map_err(|e| e.to_string())?;
    Ok(changed == 1)
}

pub fn discard_uncertain_local(
    db: &Connection,
    fence: &mut OwnerFence,
    request_id: &str,
    attempt_revision: i64,
    current_revision: i64,
    ack: bool,
) -> Result<bool, String> {
    if !fence.is_held() {
        return Err("owner fence not held".into());
    }
    fence.started = true;
    if !ack {
        return Ok(false);
    }
    let tx = db.unchecked_transaction().map_err(|e| e.to_string())?;
    let uid: Option<String> = tx
        .query_row(
            r#"SELECT d.record_id FROM delivery_intents d JOIN records r ON r.id=d.record_id
               JOIN jobs j ON j.id=r.id WHERE d.request_id=?1 AND d.revision=?2 AND d.state='uncertain'
               AND r.rev=?3 AND j.state='held'"#,
            params![request_id, attempt_revision, current_revision],
            |r| r.get(0),
        )
        .optional()
        .map_err(|e| e.to_string())?;
    let Some(uid) = uid else {
        return Ok(false);
    };
    if tx
        .execute(
            "UPDATE delivery_intents SET local_discarded=1,cleanup_pending=1,updated=?1 WHERE request_id=?2 AND state='uncertain' AND local_discarded=0",
            params![now_secs(), request_id],
        )
        .map_err(|e| e.to_string())?
        != 1
    {
        return Ok(false);
    }
    if tx
        .execute(
            "DELETE FROM records WHERE id=?1 AND rev=?2",
            params![uid, current_revision],
        )
        .map_err(|e| e.to_string())?
        != 1
    {
        return Ok(false);
    }
    tx.commit().map_err(|e| e.to_string())?;
    Ok(true)
}

pub fn ack_confirmed(
    db: &Connection,
    fence: &mut OwnerFence,
    request_id: &str,
    revision: i64,
) -> Result<bool, String> {
    if !fence.is_held() {
        return Err("owner fence not held".into());
    }
    fence.started = true;
    let tx = db.unchecked_transaction().map_err(|e| e.to_string())?;
    let uid: Option<String> = tx
        .query_row(
            r#"SELECT d.record_id FROM delivery_intents d JOIN records r ON r.id=d.record_id
               JOIN jobs j ON j.id=r.id WHERE d.request_id=?1 AND d.revision=?2 AND d.state='confirmed'
               AND r.rev=d.revision AND j.state='held'"#,
            params![request_id, revision],
            |r| r.get(0),
        )
        .optional()
        .map_err(|e| e.to_string())?;
    let Some(uid) = uid else {
        return Ok(false);
    };
    if tx
        .execute("UPDATE jobs SET state='done' WHERE id=?1 AND state='held'", params![uid])
        .map_err(|e| e.to_string())?
        != 1
    {
        return Ok(false);
    }
    let days: i64 = tx
        .query_row("SELECT days FROM config WHERE id=1", [], |r| r.get(0))
        .map_err(|e| e.to_string())?;
    let changed = if days == 0 {
        tx.execute(
            "DELETE FROM records WHERE id=?1 AND rev=?2",
            params![uid, revision],
        )
        .map_err(|e| e.to_string())?
    } else {
        tx.execute(
            "UPDATE records SET finished=?1 WHERE id=?2 AND rev=?3",
            params![now_secs(), uid, revision],
        )
        .map_err(|e| e.to_string())?
    };
    if changed != 1 {
        return Ok(false);
    }
    tx.commit().map_err(|e| e.to_string())?;
    Ok(true)
}

pub fn status(db: &Connection, request_id: &str) -> Option<String> {
    let row: Option<(String, i64)> = db
        .query_row(
            "SELECT state,local_discarded FROM delivery_intents WHERE request_id=?1",
            params![request_id],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional()
        .ok()
        .flatten();
    match row {
        Some((st, 1)) if st == "uncertain" => Some("discarded-uncertain".to_string()),
        Some((st, _)) => Some(st),
        None => None,
    }
}
