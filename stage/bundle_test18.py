import tempfile,time,json,hashlib,os,sys,unittest
from pathlib import Path
from storage18 import Store
from storage15 import Store as Prior
from scheduler18 import Scheduler
import models18
from cleanup15 import clean

class Engine:
    active={'backend':'gpu'}
    reason=''
    def close(self):self.active=None

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp);d=Store(root)
    def item():
        uid=d.new();d.queue(uid)
        c=clean(' example words. ','balanced','natural')
        d.commit(uid,d.claim(uid),' example words. ',1200,cleaned_text=c.text,cleanup_meta=c.metadata())
        return uid
    uid=item();d.ack(uid)
    assert d.dashboard()['session']['dictations']==1 and not d.dashboard()['retained']['dictations']
    d.retention(7);uid=item();d.edit(uid,2,'Edited sample words');d.ack(uid)
    r=d.dashboard()
    assert r['session']['dictations']==2 and r['retained']['dictations']==1 and r['retained']['words']==3
    pending=d.new();d.queue(pending);d.defer_resource(pending,'low_memory')
    assert d.status(pending)['attempts']==0 and d.status(pending)['state']=='queued'
    d.db.close()
    prior=Prior(root);assert prior.db.execute('pragma user_version').fetchone()[0]==1
    prior.edit(uid,3,'Prior version edit');prior.db.close()
    d=Store(root);assert d.read(uid)[0]['source']=='Manual'
    assert d.db.execute('pragma foreign_key_check').fetchall()==[]
    d.delete(uid);d.delete(pending);d.db.close()
    print('PASS dashboard history-off session accounting, retained trend, deferral without attempt, 1.5 rollback compatibility')

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp);clock=[0];hw={'plugged':True,'available_mib':4096,'cpu_percent':15}
    class Proc:
        def __init__(self):self.code=None
        def poll(self):return self.code
    e=Engine()
    s=Scheduler(root,e,lambda:clock[0],lambda:hw,lambda job:Proc())
    def stop():
        s.proc=None
    s._stop=stop
    s.set_policy('release');clock[0]=31;s.tick();assert e.active is None
    s.queue('calibration');clock[0]+=8;s.tick();assert s.job['state']=='running'
    # Simulate a completed calibration checkpoint before a user press.
    (root/'calibration18-checkpoint.json').write_text(json.dumps({'modes':{'gpu':{'runs':[{},{}]}}}))
    s.foreground();assert s.job['state']=='paused' and s.progress()==2 and not s.proc
    clock[0]+=8;s.tick();assert s.job['state']=='running' and s.progress()==2
    hw['plugged']=False;clock[0]+=1;s.tick();assert s.job['state']=='paused'
    hw['plugged']=True;clock[0]+=8;s.tick();s.proc.code=0;s.settle();assert s.job['state']=='done'
    s.queue('verify','small');s.cancel();assert s.job['state']=='cancelled'
    print('PASS release idle, preemption, checkpoint, power deferral, resume, cancel')

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp);model=root/'sample.bin';model.write_bytes(b'local sample')
    original=models18.SPECS['small'];spec=dict(original,path=model,digest=hashlib.sha256(b'local sample').hexdigest())
    models18.SPECS['small']=spec
    try:
        try:models18.review(root,'small',spec['digest'],True);raise AssertionError()
        except ValueError:pass
        assert models18.verify(root,'small')
        models18.review(root,'small',spec['digest'],True)
        row=next(x for x in models18.catalog(root) if x['id']=='small')
        assert row['review_approved'] and not row['active']
        model.write_bytes(b'mismatched data')
        assert not models18.verify(root,'small')
        row=next(x for x in models18.catalog(root) if x['id']=='small')
        assert row['status']=='mismatch' and not row['review_approved']
        (root/'model-review18.json').write_text('{"small":"invalid"}')
        assert not next(x for x in models18.catalog(root) if x['id']=='small')['review_approved']
    finally:models18.SPECS['small']=original
    print('PASS model verification, digest-bound approval, mismatch, corrupt review, activation remains pinned')

