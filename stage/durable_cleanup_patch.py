from pathlib import Path
p=Path('work/cross_app_stage/recovery.py');s=p.read_text(encoding='utf-8-sig')
s=s.replace('"""Staging-only explicit recovery, using opaque IDs and no transcript in results."""','"""Staging-only explicit recovery, using opaque IDs and no transcript in results."""\nimport os, stat')
a=s.index('def cleanup_discarded_files(')
s=s[:a]+'''def delete_record(store, record):
    """Queue explicit local audio cleanup in the record deletion transaction."""
    store.path(record)
    if store.db.in_transaction: raise RuntimeError('Open transaction')
    store.db.execute('BEGIN IMMEDIATE')
    try:
        store.db.execute('INSERT OR IGNORE INTO discarded_audio_cleanup(record_id) VALUES(?)',(record,))
        if store.db.execute('DELETE FROM records WHERE id=?',(record,)).rowcount!=1:
            store.db.rollback();return False
        store.db.commit();return True
    except BaseException:
        store.db.rollback();raise

def _safe_parent(profile, parent):
    expected=profile.resolve()/parent.name
    try:
        info=os.lstat(parent)
        if stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',0x400):return False
    except FileNotFoundError:
        pass
    return parent.resolve()==expected

def cleanup_discarded_files(store, profile, remove=None):
    """Retry only file cleanup already authorized by an explicit local discard."""
    if remove is None: remove=lambda p:p.unlink(missing_ok=True)
    rows=store.db.execute("SELECT request_id,record_id FROM delivery_intents WHERE local_discarded=1 AND cleanup_pending=1").fetchall()
    queued=store.db.execute('SELECT record_id FROM discarded_audio_cleanup').fetchall()
    for request,uid in [(r,u) for r,u in rows]+[(None,row[0]) for row in queued]:
        try:
            pcm=store.path(uid)
            wav=profile/'diagnostic-recordings'/(uid+'.wav')
        except ValueError:
            continue
        ok=True
        for item in (pcm,wav):
            try:
                if not _safe_parent(profile,item.parent): raise OSError('Unsafe audio directory')
                remove(item)
            except OSError: ok=False
        if not ok: continue
        with store.db:
            if request is not None:
                store.db.execute("UPDATE delivery_intents SET cleanup_pending=0 WHERE request_id=? AND local_discarded=1 AND cleanup_pending=1",(request,))
            else: store.db.execute('DELETE FROM discarded_audio_cleanup WHERE record_id=?',(uid,))
    tombstones=store.db.execute("SELECT COUNT(*) FROM delivery_intents WHERE local_discarded=1 AND cleanup_pending=1").fetchone()[0]
    return tombstones+store.db.execute('SELECT COUNT(*) FROM discarded_audio_cleanup').fetchone()[0]
'''
p.write_text(s,encoding='utf-8')
