"""Staging-only explicit recovery, using opaque IDs and no transcript in results."""
import os, stat

def _is_reparse_or_link(info):
    return bool(stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',0x400))

def _safe_file_for_unlink(profile, item):
    if not _safe_parent(profile, item.parent):
        return False
    try:
        info = os.lstat(item)
    except FileNotFoundError:
        return True
    if _is_reparse_or_link(info) or not stat.S_ISREG(info.st_mode):
        return False
    return True

def ensure_plain_directory(path, allow_missing=False):
    try:
        info=os.lstat(path)
    except FileNotFoundError:
        if allow_missing:return
        raise
    if not stat.S_ISDIR(info.st_mode) or _is_reparse_or_link(info):
        raise OSError('Unsafe staging directory')

def validate_profile_paths(profile):
    ensure_plain_directory(profile.parent)
    ensure_plain_directory(profile)
    for name in ('takes','diagnostic-recordings'):
        ensure_plain_directory(profile/name,allow_missing=True)

def status(store, record):
    row = store.db.execute('''SELECT request_id,revision,state,(SELECT rev FROM records r WHERE r.id=delivery_intents.record_id) FROM delivery_intents
        WHERE record_id=? AND local_discarded=0 AND
          (state IN ('reserved','sending','uncertain') OR
           (state='confirmed' AND EXISTS(SELECT 1 FROM records r JOIN jobs j ON j.id=r.id WHERE r.id=delivery_intents.record_id AND r.rev=delivery_intents.revision AND j.state='held')))
        ORDER BY CASE WHEN state IN ('reserved','sending','uncertain') THEN 0 ELSE 1 END, updated DESC LIMIT 1''',(record,)).fetchone()
    return {} if row is None else dict(request=row[0], revision=row[1], state=row[2], current_revision=row[3])

def confirm_delivered(store, ledger, record, request, revision, acknowledged):
    if acknowledged is not True or type(revision) is not int: return False
    current=status(store,record)
    if current.get('request') != request or current.get('revision') != revision: return False
    if current['state']=='uncertain':
        if not ledger.resolve_uncertain(request,revision,'delivered'): return False
    elif current['state']!='confirmed': return False
    stats=store._stats(record)
    if not ledger.ack_confirmed(request,revision): return False
    if stats:
        store.session['dictations'] += 1
        store.session['words'] += stats['words']
        if stats['audio_ms'] is None: store.session['unknown_duration'] += 1
        else: store.session['audio_ms'] += stats['audio_ms']
    return True


def discard_local(store, ledger, record, request, revision, current_revision, acknowledged):
    if acknowledged is not True or type(revision) is not int or type(current_revision) is not int: return False
    current = status(store, record)
    if current.get('request') != request or current.get('revision') != revision or current.get('current_revision') != current_revision or current.get('state') != 'uncertain': return False
    return ledger.discard_uncertain_local(request, revision, current_revision, True)


def delete_record(store, record):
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
        if _is_reparse_or_link(info) or not stat.S_ISDIR(info.st_mode):return False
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
                if not _safe_file_for_unlink(profile,item): raise OSError('Unsafe audio file or directory')
                remove(item)
            except OSError: ok=False
        if not ok: continue
        with store.db:
            if request is not None:
                store.db.execute("UPDATE delivery_intents SET cleanup_pending=0 WHERE request_id=? AND local_discarded=1 AND cleanup_pending=1",(request,))
            else: store.db.execute('DELETE FROM discarded_audio_cleanup WHERE record_id=?',(uid,))
    tombstones=store.db.execute("SELECT COUNT(*) FROM delivery_intents WHERE local_discarded=1 AND cleanup_pending=1").fetchone()[0]
    return tombstones+store.db.execute('SELECT COUNT(*) FROM discarded_audio_cleanup').fetchone()[0]
