import os,sys,tempfile,sqlite3,zipfile,wave,io,json,csv,statistics,time,subprocess
from pathlib import Path
from storage12 import Store,Conflict
def reject(fn,exc=Conflict):
    try:fn()
    except exc:return
    raise AssertionError('Unexpected success')
with tempfile.TemporaryDirectory() as td:
    os.environ['LOCALAPPDATA']=td
    import speech12 as s
    d=s.store
    def integrity():
        assert d.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        assert not d.db.execute('PRAGMA foreign_key_check').fetchall()
    def restart():
        global d
        integrity();d.db.close();s.store=d=Store(s.profile)
    def stage(raw):
        uid=d.new()
        d.path(uid).write_bytes(raw);d.queue(uid)
        return uid
    def rows():return d.listing()['rows']
    assert d.days()==0
    with zipfile.ZipFile(Path.home()/'Documents'/'Nova voice set.zip') as z:
        clips=[]
        for i in range(10):
            with wave.open(io.BytesIO(z.read(str(i)+'.wav'))) as w:clips.append(w.readframes(w.getnframes()))
    prior=[r['Transcript'].strip() for r in csv.DictReader((s.old/'outputs'/'Nova-Taglish-results.csv').open(encoding='utf-8-sig')) if r['Model']=='Whisper Turbo']
    s.load()
    durations=[]
    for i,raw in enumerate(clips):
        uid=stage(raw)
        start=time.perf_counter()
        r=d.process(uid,s.decode)
        durations.append(round((time.perf_counter()-start)*1000))
        assert r['text'].strip()==prior[i] and not d.path(uid).exists()
        assert len(d.read(uid))==2
        d.ack(uid);assert not rows() and not d.read(uid)
        reject(lambda:d.ack(uid));reject(lambda:d.process(uid,s.decode))
    print('PASS history disabled, all 10 exact, no retained rows/audio, duplicate acknowledgement and processing blocked',durations)
    d.retention(7)
    ids=[stage(raw) for raw in clips]
    assert len(set(ids))==10
    for uid in ids:d.claim(uid)
    restart()
    for i,uid in enumerate(ids):
        assert d.status(uid)['state']=='queued'
        r=d.process(uid,s.decode)
        assert r['text'].strip()==prior[i]
        restart()
        assert d.status(uid)['held']==r['text'] and d.status(uid)['attempts']==2
        d.ack(uid)
        d.edit(uid,2,'Edited '+str(i))
        reject(lambda:d.edit(uid,2,'stale'))
        reject(lambda:d.commit(uid,1,'stale',1))
        assert d.read(uid)[0]['body']=='Edited '+str(i)
    restart()
    assert len(rows())==10 and not list(d.audio.iterdir())
    print('PASS 10 queued on restart, 10 held on restart, edits and stale retries')
    d.delete(ids[0]);assert not d.read(ids[0])
    reject(lambda:d.edit(ids[0],3,'resurrect'))
    d.clock=lambda:time.time()+86400*8
    assert not rows()
    d.clock=time.time
    for days in (1,7,30,90,-1):
        d.retention(days)
        uid=stage(clips[1]);g=d.claim(uid)
        assert d.commit(uid,g,'  Keep   this.\nHindi  pa. ',3)=='Keep this.\nHindi pa.'
        d.ack(uid)
        d.clock=lambda:time.time()+86400*91
        assert len(rows())==int(days==-1)
        d.clock=time.time
    uid=stage(clips[0]);d.retention(0)
    assert len(rows())==1 and d.path(uid).exists()
    reject(lambda:d.retention(4),ValueError)
    d.delete(uid)
    print('PASS retention periods, deletion cascade, disable preserves pending, whitespace-only cleanup')
    for raw in [b'',b'\0'*400,b'\0'*16000,b'\0'*16001]:
        uid=stage(raw);reject(lambda:d.process(uid,s.decode),ValueError)
        assert d.path(uid).exists() and d.status(uid)['state']=='failed'
        d.delete(uid)
    uid=stage(clips[1]);d.path(uid).unlink();restart();assert d.status(uid)['state']=='failed';d.delete(uid)
    uid=stage(clips[2]);g=d.claim(uid)
    d.db.execute("CREATE TRIGGER failure BEFORE INSERT ON versions WHEN NEW.revision=2 BEGIN SELECT RAISE(ABORT,'simulated failure'); END")
    reject(lambda:d.commit(uid,g,'hold',900),sqlite3.IntegrityError)
    assert not d.read(uid) and d.path(uid).exists()
    d.db.execute('DROP TRIGGER failure');restart()
    assert d.process(uid,s.decode)['text']==prior[2];d.delete(uid)
    print('PASS empty, short, silent, damaged and missing takes, transaction rollback and retry')
    old=s.profile.parent/'NovaPhase11'/'pending';old.mkdir(parents=True,exist_ok=True)
    (old/'take.pcm').write_bytes(clips[0]);restart();restart()
    assert len(rows())==1
    uid=rows()[0]['id'];assert d.process(uid,s.decode)['text']==prior[0];d.ack(uid)
    (old/'draft.txt').write_text('prior draft','utf8');restart();restart()
    assert d.pending()['held']=='prior draft';d.delete(d.pending()['id'])
    assert not rows()
    print('PASS Phase 1.1 pending audio and transcript migration, repeated reopen')
    integrity();d.db.close();s.stack.close()
