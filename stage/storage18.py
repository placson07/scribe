"""Phase 1.8 retains the 1.5 schema and keeps history-off usage in memory."""
from datetime import datetime,timedelta
from storage15 import Store as Base,Conflict
from calibration14 import tokens

class Store(Base):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.session={'dictations':0,'words':0,'audio_ms':0,'unknown_duration':0}
        with self.db:
            self.db.execute("""CREATE TABLE IF NOT EXISTS usage(
                id INTEGER PRIMARY KEY,
                at REAL NOT NULL,
                words INTEGER NOT NULL,
                audio_ms INTEGER,
                app TEXT NOT NULL
            )""")
    def _stats(self,uid):
        row=self.db.execute("""SELECT v.body,(SELECT SUM(end_ms-start_ms) FROM segments WHERE record=r.id)
            FROM records r JOIN versions v ON v.record=r.id AND v.revision=r.rev WHERE r.id=?""",(uid,)).fetchone()
        if not row:return None
        return dict(words=len(tokens(row[0])),audio_ms=row[1])
    def _write_usage(self,stats,app):
        name=' '.join(str(app or 'Scribe').split())[:80] or 'Scribe'
        with self.db:
            self.db.execute(
                "INSERT INTO usage(at,words,audio_ms,app) VALUES(?,?,?,?)",
                (self.clock(),int(stats['words'] or 0),stats['audio_ms'],name),
            )
    def note_usage(self,uid,app='Scribe'):
        """Aggregate only. The spoken text is not stored."""
        stats=self._stats(uid)
        if stats:self._write_usage(stats,app)
    def ack(self,uid):
        stats=self._stats(uid)
        super().ack(uid)
        if stats:
            self.session['dictations']+=1;self.session['words']+=stats['words']
            if stats['audio_ms'] is None:self.session['unknown_duration']+=1
            else:self.session['audio_ms']+=stats['audio_ms']
            self._write_usage(stats,'Scribe')
    def defer_resource(self,uid,reason):
        with self.db:
            self.db.execute("UPDATE jobs SET error=? WHERE id=? AND state IN ('queued','failed')",(reason,uid))
    def dashboard(self):
        self.sweep()
        counts={r[0]:r[1] for r in self.db.execute('SELECT state,COUNT(*) FROM jobs GROUP BY state')}
        daily={}
        retained={'dictations':0,'words':0,'audio_ms':0,'unknown_duration':0}
        for uid,finished in self.db.execute("SELECT id,finished FROM records JOIN jobs USING(id) WHERE kind='dictation' AND state='done' AND finished IS NOT NULL"):
            stats=self._stats(uid)
            if not stats:continue
            day=datetime.fromtimestamp(finished).date().isoformat()
            bucket=daily.setdefault(day,{'dictations':0,'words':0})
            bucket['dictations']+=1;bucket['words']+=stats['words']
            retained['dictations']+=1;retained['words']+=stats['words']
            if stats['audio_ms'] is None:retained['unknown_duration']+=1
            else:retained['audio_ms']+=stats['audio_ms']
        return dict(session=dict(self.session),retained=retained,days=self.days(),queue=counts,
                    trend=[dict(day=day,**daily.get(day,{'dictations':0,'words':0})) for day in
                           [(datetime.fromtimestamp(self.clock()).date()-timedelta(days=n)).isoformat() for n in range(6,-1,-1)]])

