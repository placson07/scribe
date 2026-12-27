"""One local writer per profile. SQLite owns the lifecycle of each recording."""
import sqlite3,time,uuid,re,os
from pathlib import Path

class Conflict(Exception):pass

class Store:
    def __init__(self,root,clock=time.time):
        self.root=Path(root)
        self.audio=self.root/'takes'
        self.audio.mkdir(parents=True,exist_ok=True)
        self.clock=clock
        db=self.db=sqlite3.connect(self.root/'nova.sqlite3',timeout=2)
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA synchronous=FULL')
        db.execute('PRAGMA secure_delete=ON')
        if db.execute('pragma user_version').fetchone()[0]>1:raise RuntimeError('Newer database')
        db.executescript("""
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
        CREATE TABLE IF NOT EXISTS migrated(key TEXT PRIMARY KEY);
        PRAGMA user_version=1;
        COMMIT;
        """)
        with db:
            db.execute("UPDATE jobs SET state='queued',error='Interrupted' WHERE state IN ('recording','running')")
        self.import_old()
        self.sweep()
        for r in db.execute("SELECT id FROM jobs WHERE state IN ('queued','failed')").fetchall():
            if not self.path(r[0]).exists():
                with db:db.execute("UPDATE jobs SET state='failed',error='Missing audio' WHERE id=?",tuple(r))
    def path(self,uid):
        if not re.fullmatch('[a-f0-9]{32}',uid):raise ValueError()
        return self.audio/(uid+'.pcm')
    def days(self):return self.db.execute('SELECT days FROM config').fetchone()[0]
    def sweep(self):
        days=self.days()
        with self.db:
            if days>=0:self.db.execute("DELETE FROM records WHERE kind='dictation' AND finished IS NOT NULL AND (?=0 OR finished<=?)",(days,self.clock()-86400*days))
        keep={r[0] for r in self.db.execute("SELECT id FROM jobs WHERE state NOT IN ('done','held')")}
        for path in self.audio.glob('*.pcm'):
            if re.fullmatch('[a-f0-9]{32}',path.stem) and path.stem not in keep:path.unlink(missing_ok=True)
    def retention(self,days):
        if type(days)!=int or days not in (0,1,7,30,90,-1):raise ValueError()
        with self.db:self.db.execute('UPDATE config SET days=?',(days,))
        self.sweep()
    def new(self,model='Whisper Turbo Q8_0 / transcribe.cpp 0.6.0'):
        uid=uuid.uuid4().hex
        with self.db:
            self.db.execute("INSERT INTO records(id,kind,created,model) VALUES(?,'dictation',?,?)",(uid,self.clock(),model))
            self.db.execute("INSERT INTO jobs(id,state) VALUES(?,'recording')",(uid,))
        return uid
    def import_old(self):
        old=self.root.parent/'NovaPhase11'/'pending'
        txt=old/'draft.txt';pcm=old/'take.pcm'
        if not (txt.exists() or pcm.exists()):return
        import hashlib
        source=txt if txt.exists() else pcm
        data=source.read_bytes()
        key=hashlib.sha256(data+str(source.stat().st_mtime_ns).encode()).hexdigest()
        if not self.db.execute('SELECT 1 FROM migrated WHERE key=?',(key,)).fetchone():
            uid=key[:32]
            if source==pcm:
                with self.path(uid).open('wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
            with self.db:
                self.db.execute("INSERT INTO records(id,kind,created,model) VALUES(?,'dictation',?,'Phase 1.1')",(uid,self.clock()))
                self.db.execute("INSERT INTO jobs(id,state) VALUES(?,'queued')",(uid,))
                if source==txt:self._versions(uid,data.decode('utf8'),None)
                self.db.execute('INSERT INTO migrated VALUES(?)',(key,))
        pcm.unlink(missing_ok=True);txt.unlink(missing_ok=True)
    def queue(self,uid):
        with self.db:
            if not self.db.execute("UPDATE jobs SET state='queued' WHERE id=? AND state='recording'",(uid,)).rowcount:raise Conflict()
    def claim(self,uid):
        with self.db:
            row=self.db.execute("""UPDATE jobs SET state='running',generation=generation+1,attempts=attempts+1,error=NULL
                WHERE id=? AND state IN ('queued','failed') RETURNING generation""",(uid,)).fetchone()
            if not row:raise Conflict()
            return row[0]
    def _versions(self,uid,text,ms):
        cleaned='\n'.join(re.sub('[ \t]+',' ',line).strip() for line in text.strip().splitlines())
        if not cleaned:raise ValueError()
        db=self.db
        db.execute('INSERT INTO segments VALUES(?,?,0,?,NULL)',(uuid.uuid4().hex,uid,ms))
        for n,source,body in [(1,'Original',text),(2,'Cleaned',cleaned)]:
            db.execute('INSERT INTO versions VALUES(?,?,?,?,?)',(uid,n,source,body,self.clock()))
        db.execute('UPDATE records SET rev=2 WHERE id=?',(uid,))
        db.execute("UPDATE jobs SET state='held',error=NULL WHERE id=?",(uid,))
        return cleaned
    def commit(self,uid,gen,text,ms,engine=None):
        with self.db:
            if not self.db.execute("""UPDATE jobs SET error=NULL WHERE id=? AND state='running' AND generation=?
              AND EXISTS(SELECT 1 FROM records WHERE id=? AND rev=0)""",(uid,gen,uid)).rowcount:raise Conflict()
            if engine:self.db.execute('UPDATE records SET model=? WHERE id=?',(engine,uid))
            cleaned=self._versions(uid,text,ms)
        self.path(uid).unlink(missing_ok=True)
        return cleaned
    def fail(self,uid,gen,reason):
        with self.db:
            self.db.execute("UPDATE jobs SET state='failed',error=? WHERE id=? AND state='running' AND generation=?",(reason,uid,gen))
    def process(self,uid,decode):
        gen=self.claim(uid)
        try:
            data=self.path(uid).read_bytes()
            result=decode(data)
            engine=result.get('engine')
            label=None
            if engine:label=f"Whisper Turbo Q8_0 / transcribe.cpp 0.6.0 / {engine['backend'].upper()} / {engine['name']} / {engine['threads']} threads"
            result['text']=self.commit(uid,gen,result['text'],round(len(data)/32),label)
            result['id']=uid
            return result
        except Exception as exc:
            self.fail(uid,gen,getattr(exc,'code',type(exc).__name__))
            raise
    def ack(self,uid):
        with self.db:
            if not self.db.execute("UPDATE jobs SET state='done' WHERE id=? AND state='held'",(uid,)).rowcount:raise Conflict()
            if self.days()==0:self.db.execute('DELETE FROM records WHERE id=?',(uid,))
            else:self.db.execute("UPDATE records SET finished=? WHERE id=?",(self.clock(),uid))
    def edit(self,uid,rev,text):
        if not isinstance(text,str) or not text.strip():raise ValueError()
        with self.db:
            if not self.db.execute("UPDATE records SET rev=rev+1 WHERE id=? AND rev=? AND rev>=2",(uid,rev)).rowcount:raise Conflict()
            self.db.execute("INSERT INTO versions VALUES(?,?,'Manual',?,?)",(uid,rev+1,text,self.clock()))
    def delete(self,uid):
        path=self.path(uid)
        with self.db:self.db.execute("DELETE FROM records WHERE id=?",(uid,))
        path.unlink(missing_ok=True)
    def listing(self):
        self.sweep()
        return dict(days=self.days(),rows=[dict(r) for r in self.db.execute("""
          SELECT id,records.created,rev,state,attempts,error,model,substr(body,1,110) AS preview FROM records JOIN jobs USING(id)
          LEFT JOIN versions ON record=id AND revision=rev
          ORDER BY state='done',records.created DESC""")])
    def read(self,uid):
        return [dict(r) for r in self.db.execute('SELECT revision,source,body,created FROM versions WHERE record=? ORDER BY revision DESC',(uid,))]
    def pending(self):
        row=self.db.execute("""SELECT id,state,attempts,error FROM jobs JOIN records USING(id)
              WHERE state IN ('queued','failed','held') ORDER BY created LIMIT 1""").fetchone()
        return self.status(row[0]) if row else {}
    def status(self,uid):
        row=self.db.execute('SELECT id,state,attempts,error AS reason FROM jobs WHERE id=?',(uid,)).fetchone()
        if not row:return {}
        out=dict(row)
        if row['state']=='held':out['held']=self.read(uid)[0]['body']
        else:out['audio']=True
        return out

