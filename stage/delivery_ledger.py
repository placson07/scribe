"""Experimental local delivery ledger. Not connected to the live Nova database.

Stores identifiers and delivery states, never transcript text. The caller must
keep pending text versions immutable while a sending attempt is in flight.
"""
import os, re, sqlite3, time
from pathlib import Path
import msvcrt

class OwnerFence:
    """Experimental per-profile Windows byte-range lock; all senders must honor it."""
    def __init__(self,path):
        self.path=Path(path).resolve();self.file=open(self.path,'a+b');self.file.seek(0,os.SEEK_END)
        if self.file.tell()==0:self.file.write(b'0');self.file.flush()
        self.file.seek(0)
        try:msvcrt.locking(self.file.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:self.file.close();raise
        self.owner=os.getpid();self.held=True;self.started=False;self.recovered=False
    def check(self):return self.held and self.owner==os.getpid() and not self.file.closed
    def close(self):
        if self.check():
            self.file.seek(0);msvcrt.locking(self.file.fileno(),msvcrt.LK_UNLCK,1);self.held=False;self.file.close()

class Ledger:
    def __init__(self, db, fence, clock=time.time):
        if not isinstance(fence,OwnerFence) or not fence.check():raise RuntimeError('Exclusive owner fence required')
        db_path=db.execute('PRAGMA database_list').fetchone()[2]
        if not db_path or fence.path!=(Path(db_path).resolve().parent/'delivery.lock'):raise RuntimeError('Fence does not match database')
        if db.in_transaction:raise RuntimeError('Open transaction not allowed')
        db.execute('PRAGMA foreign_keys=ON')
        if db.execute('PRAGMA foreign_keys').fetchone()[0]!=1:raise RuntimeError('Foreign keys required')
        db.execute('PRAGMA secure_delete=ON')
        self.db,self.clock,self.fence=db,clock,fence
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            self.db.execute('''CREATE TABLE IF NOT EXISTS delivery_intents(
          request_id TEXT PRIMARY KEY, ticket TEXT NOT NULL UNIQUE,
          record_id TEXT NOT NULL, revision INTEGER NOT NULL,
          state TEXT NOT NULL CHECK(state IN ('reserved','sending','blocked','uncertain','confirmed')),
          updated REAL NOT NULL, expires REAL NOT NULL, local_discarded INTEGER NOT NULL DEFAULT 0)''')
            columns={row[1] for row in self.db.execute('PRAGMA table_info(delivery_intents)')}
            if 'expires' not in columns:self.db.execute('ALTER TABLE delivery_intents ADD COLUMN expires REAL NOT NULL DEFAULT 0')
            if 'local_discarded' not in columns:self.db.execute('ALTER TABLE delivery_intents ADD COLUMN local_discarded INTEGER NOT NULL DEFAULT 0')
            if 'cleanup_pending' not in columns:self.db.execute('ALTER TABLE delivery_intents ADD COLUMN cleanup_pending INTEGER NOT NULL DEFAULT 0')
            self.db.execute('CREATE TABLE IF NOT EXISTS discarded_audio_cleanup(record_id TEXT PRIMARY KEY)')
            self.db.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_open_delivery_per_record ON delivery_intents(record_id) WHERE state IN ('reserved','sending','uncertain')")
            self.db.execute('''CREATE TRIGGER IF NOT EXISTS guard_delivery_edit BEFORE UPDATE OF rev ON records
          WHEN EXISTS(SELECT 1 FROM delivery_intents d WHERE d.record_id=OLD.id AND d.state IN ('reserved','sending'))
          BEGIN SELECT RAISE(ABORT,'delivery in progress'); END''')
            for operation in ('UPDATE','DELETE'):
                self.db.execute('''CREATE TRIGGER IF NOT EXISTS guard_delivery_version_%s BEFORE %s ON versions
          WHEN EXISTS(SELECT 1 FROM delivery_intents d WHERE d.record_id=OLD.record AND d.revision=OLD.revision AND d.state IN ('reserved','sending'))
          BEGIN SELECT RAISE(ABORT,'delivery version in progress'); END''' % (operation.lower(),operation))
            for operation in ('INSERT','UPDATE'):
                self.db.execute('''CREATE TRIGGER IF NOT EXISTS guard_delivery_version_target_%s BEFORE %s ON versions
          WHEN EXISTS(SELECT 1 FROM delivery_intents d WHERE d.record_id=NEW.record AND d.revision=NEW.revision AND d.state IN ('reserved','sending'))
          BEGIN SELECT RAISE(ABORT,'delivery version in progress'); END''' % (operation.lower(),operation))
            self.db.execute('DROP TRIGGER IF EXISTS guard_delivery_delete')
            self.db.execute('''CREATE TRIGGER guard_delivery_delete BEFORE DELETE ON records
          WHEN EXISTS(SELECT 1 FROM delivery_intents d WHERE d.record_id=OLD.id AND (d.state IN ('reserved','sending') OR (d.state='uncertain' AND d.local_discarded=0)))
          BEGIN SELECT RAISE(ABORT,'delivery unresolved'); END''')
            self.db.execute('DROP TRIGGER IF EXISTS guard_delivery_ack')
            self.db.execute('''CREATE TRIGGER guard_delivery_ack BEFORE UPDATE OF state ON jobs
          WHEN OLD.state='held' AND NEW.state<>'held' AND EXISTS(
            SELECT 1 FROM delivery_intents d WHERE d.record_id=OLD.id AND d.state IN ('reserved','sending','uncertain')) OR
          (OLD.state='held' AND NEW.state<>'held' AND EXISTS(SELECT 1 FROM delivery_intents d WHERE d.record_id=OLD.id AND d.state='confirmed')
           AND NOT EXISTS(SELECT 1 FROM delivery_intents d JOIN records r ON r.id=d.record_id WHERE d.record_id=OLD.id AND d.state='confirmed' AND d.revision=r.rev))
          BEGIN SELECT RAISE(ABORT,'delivery unresolved'); END''')
            self.db.commit()
        except Exception:self.db.rollback();raise
    @staticmethod
    def valid(value):return isinstance(value,str) and bool(re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',value))
    def check_owner(self,mark_started=True):
        if not self.fence.check():raise RuntimeError('Owner fence is not held')
        if mark_started:self.fence.started=True
    def claim(self,request_id,ticket,record_id,revision,expires=None):
        self.check_owner()
        if not all(map(self.valid,(request_id,ticket,record_id))) or type(revision)!=int or revision<1:return False
        if self.db.in_transaction:raise RuntimeError('Open transaction not allowed')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            now=self.clock();expires=now+5 if expires is None else expires
            if type(expires) not in (int,float) or not now<expires<=now+300:self.db.rollback();return False
            result=self.db.execute('''INSERT OR IGNORE INTO delivery_intents(request_id,ticket,record_id,revision,state,updated,expires)
              SELECT ?,?,?,?,'reserved',?,? WHERE EXISTS(
                SELECT 1 FROM records r JOIN jobs j ON j.id=r.id JOIN versions v ON v.record=r.id AND v.revision=r.rev
                WHERE r.id=? AND r.rev=? AND j.state='held') AND NOT EXISTS(
                SELECT 1 FROM delivery_intents d WHERE d.record_id=? AND d.revision=? AND d.state='confirmed')''',
                (request_id,ticket,record_id,revision,now,expires,record_id,revision,record_id,revision))
            accepted=result.rowcount==1;self.db.commit();return accepted
        except Exception:self.db.rollback();raise
    def begin(self,request_id):
        self.check_owner()
        if not self.valid(request_id):return None
        if self.db.in_transaction:raise RuntimeError('Open transaction not allowed')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            now=self.clock()
            self.db.execute("UPDATE delivery_intents SET state='blocked',updated=? WHERE request_id=? AND state='reserved' AND expires<=?",(now,request_id,now))
            result=self.db.execute('''UPDATE delivery_intents SET state='sending',updated=? WHERE request_id=? AND state='reserved' AND expires>?
              AND EXISTS(SELECT 1 FROM records r JOIN jobs j ON j.id=r.id JOIN versions v ON v.record=r.id AND v.revision=r.rev
                WHERE r.id=delivery_intents.record_id AND r.rev=delivery_intents.revision AND j.state='held')''',
                (now,request_id,now))
            if result.rowcount!=1:self.db.commit();return None
            row=self.db.execute('''SELECT v.body FROM delivery_intents d JOIN versions v
              ON v.record=d.record_id AND v.revision=d.revision WHERE d.request_id=?''',(request_id,)).fetchone()
            if row is None:raise sqlite3.IntegrityError('Missing pending version')
            text=row[0];self.db.commit();return text
        except Exception:self.db.rollback();raise
    def expire_reserved(self):
        self.check_owner()
        with self.db:
            return self.db.execute("UPDATE delivery_intents SET state='blocked',updated=? WHERE state='reserved' AND expires<=?",(self.clock(),self.clock())).rowcount
    def expire_sending(self):
        self.check_owner()
        with self.db:
            return self.db.execute("UPDATE delivery_intents SET state='uncertain',updated=? WHERE state='sending' AND expires<=?",(self.clock(),self.clock())).rowcount
    def finish(self,request_id,outcome):
        self.check_owner()
        if outcome!='uncertain':raise ValueError('Once sending starts, delivery is uncertain until explicitly confirmed')
        with self.db:
            changed=self.db.execute("UPDATE delivery_intents SET state=?,updated=? WHERE request_id=? AND state='sending'",(outcome,self.clock(),request_id)).rowcount
            return changed==1 or self.status(request_id)=='uncertain'
    def cancel_reserved(self,request_id):
        self.check_owner()
        with self.db:
            changed=self.db.execute("UPDATE delivery_intents SET state='blocked',updated=? WHERE request_id=? AND state='reserved'",(self.clock(),request_id)).rowcount
            return changed==1 or self.status(request_id)=='blocked'
    def cancel_before_dispatch(self,request_id):
        """Caller must prove the transport has not been invoked."""
        self.check_owner()
        with self.db:
            changed=self.db.execute("UPDATE delivery_intents SET state='blocked',updated=? WHERE request_id=? AND state='sending'",(self.clock(),request_id)).rowcount
            return changed==1 or self.status(request_id)=='blocked'
    def resolve_uncertain(self,request_id,revision,decision):
        """Only call after explicit user confirmation of what happened."""
        self.check_owner()
        # Retry after a possible late send remains blocked until receiver fencing exists.
        if decision!='delivered' or type(revision)!=int:return False
        state='confirmed'
        with self.db:
            return self.db.execute('''UPDATE delivery_intents SET state=?,updated=?
              WHERE request_id=? AND revision=? AND state='uncertain' AND local_discarded=0 AND EXISTS(SELECT 1 FROM records r JOIN jobs j ON j.id=r.id WHERE r.id=delivery_intents.record_id AND r.rev=delivery_intents.revision AND j.state='held') ''',
                (state,self.clock(),request_id,revision)).rowcount==1
    def discard_uncertain_local(self,request_id,attempt_revision,current_revision,acknowledge_possible_delivery):
        """Explicitly delete the local pending record while retaining an uncertainty tombstone."""
        self.check_owner()
        if acknowledge_possible_delivery is not True or type(attempt_revision)!=int or type(current_revision)!=int:return False
        if self.db.in_transaction:raise RuntimeError('Open transaction not allowed')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            row=self.db.execute('''SELECT d.record_id FROM delivery_intents d JOIN records r ON r.id=d.record_id
              JOIN jobs j ON j.id=r.id WHERE d.request_id=? AND d.revision=? AND d.state='uncertain'
              AND r.rev=? AND j.state='held' ''',(request_id,attempt_revision,current_revision)).fetchone()
            if not row:self.db.rollback();return False
            uid=row[0]
            if self.db.execute("UPDATE delivery_intents SET local_discarded=1,cleanup_pending=1,updated=? WHERE request_id=? AND state='uncertain' AND local_discarded=0",(self.clock(),request_id)).rowcount!=1:self.db.rollback();return False
            if self.db.execute('DELETE FROM records WHERE id=? AND rev=?',(uid,current_revision)).rowcount!=1:self.db.rollback();return False
            self.db.commit();return True
        except Exception:self.db.rollback();raise
    def recover(self):
        self.check_owner(False)
        if self.fence.started or self.fence.recovered:raise RuntimeError('Recovery is allowed once before new operations')
        self.fence.recovered=True
        with self.db:
            sending=self.db.execute("UPDATE delivery_intents SET state='uncertain',updated=? WHERE state='sending'",(self.clock(),)).rowcount
            self.db.execute("UPDATE delivery_intents SET state='blocked',updated=? WHERE state='reserved'",(self.clock(),))
            return sending
    def ack_confirmed(self,request_id,revision):
        """Explicit completion only when the currently held revision still matches."""
        self.check_owner()
        if type(revision)!=int:return False
        if self.db.in_transaction:raise RuntimeError('Open transaction not allowed')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            row=self.db.execute('''SELECT d.record_id FROM delivery_intents d JOIN records r ON r.id=d.record_id
              JOIN jobs j ON j.id=r.id WHERE d.request_id=? AND d.revision=? AND d.state='confirmed'
              AND r.rev=d.revision AND j.state='held' ''',(request_id,revision)).fetchone()
            if not row:self.db.rollback();return False
            uid=row[0]
            if self.db.execute("UPDATE jobs SET state='done' WHERE id=? AND state='held'",(uid,)).rowcount!=1:self.db.rollback();return False
            days=self.db.execute('SELECT days FROM config WHERE id=1').fetchone()[0]
            if days==0:changed=self.db.execute('DELETE FROM records WHERE id=? AND rev=?',(uid,revision)).rowcount
            else:changed=self.db.execute('UPDATE records SET finished=? WHERE id=? AND rev=?',(self.clock(),uid,revision)).rowcount
            if changed!=1:self.db.rollback();return False
            self.db.commit()
            return True
        except Exception:self.db.rollback();raise
    def status(self,request_id):
        row=self.db.execute('SELECT state,local_discarded FROM delivery_intents WHERE request_id=?',(request_id,)).fetchone()
        return 'discarded-uncertain' if row and row[0]=='uncertain' and row[1] else row[0] if row else None




