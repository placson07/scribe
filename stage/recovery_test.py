import sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from nova_delivery import DeliveryStore
from notepad_delivery import deliver
from recovery import status,confirm_delivered,discard_local,cleanup_discarded_files
class Keys:
    dest=('fixture',)
    def capture(self):return self.dest
    def insert(self,d,t,deadline):return True
with tempfile.TemporaryDirectory(prefix='nova-recovery-stage-') as root:
    with DeliveryStore(root) as owner:
        s,l=owner.store,owner.ledger
        uid=s.new();s.queue(uid);gen=s.claim(uid);s.commit(uid,gen,'synthetic text',10)
        key=Keys();assert deliver(l,s,key,key.dest,uid,'synthetic text')=='uncertain'
        d=status(s,uid)
        assert d['state']=='uncertain'
        assert not confirm_delivered(s,l,uid,d['request'],d['revision'],False)
        assert not confirm_delivered(s,l,uid,'wrong',d['revision'],True)
        assert not confirm_delivered(s,l,uid,d['request'],d['revision']+1,True)
    with DeliveryStore(root) as owner:
        assert status(owner.store,uid)==d
        assert confirm_delivered(owner.store,owner.ledger,uid,d['request'],d['revision'],True)
        assert owner.store.session['dictations']==1
        assert not confirm_delivered(owner.store,owner.ledger,uid,d['request'],d['revision'],True)
with tempfile.TemporaryDirectory(prefix='nova-recovery-stale-') as root:
    with DeliveryStore(root) as owner:
        s,l=owner.store,owner.ledger
        uid=s.new();s.queue(uid);gen=s.claim(uid);s.commit(uid,gen,'synthetic text',10)
        key=Keys();assert deliver(l,s,key,key.dest,uid,'synthetic text')=='uncertain'
        d=status(s,uid);s.edit(uid,d['revision'],'edited synthetic text')
        assert not confirm_delivered(s,l,uid,d['request'],d['revision'],True)
        assert l.status(d['request'])=='uncertain'
        assert not l.claim('newrequest','newticket',uid,d['revision']+1)
        current=status(s,uid)
        assert not discard_local(s,l,uid,d['request'],d['revision'],current['current_revision'],False)
        assert not discard_local(s,l,uid,d['request'],d['revision'],d['revision'],True)
        assert discard_local(s,l,uid,d['request'],d['revision'],current['current_revision'],True)
        assert l.status(d['request'])=='discarded-uncertain'
        assert status(s,uid)=={}
with tempfile.TemporaryDirectory(prefix='nova-cleanup-stale-') as root:
    profile=Path(root)
    with DeliveryStore(profile) as owner:
        s,l=owner.store,owner.ledger
        uid=s.new();s.queue(uid);gen=s.claim(uid);s.commit(uid,gen,'synthetic text',10)
        key=Keys();assert deliver(l,s,key,key.dest,uid,'synthetic text')=='uncertain'
        d=status(s,uid);s.path(uid).write_bytes(b'synthetic audio')
        folder=profile/'diagnostic-recordings';folder.mkdir();wav=folder/(uid+'.wav');wav.write_bytes(b'synthetic audio')
        assert discard_local(s,l,uid,d['request'],d['revision'],d['current_revision'],True)
        def locked(_):raise OSError('synthetic lock')
        assert cleanup_discarded_files(s,profile,locked)==1 and wav.exists()
    with DeliveryStore(profile) as owner:
        assert cleanup_discarded_files(owner.store,profile)==0
        assert not owner.store.path(uid).exists() and not wav.exists()
        assert owner.ledger.status(d['request'])=='discarded-uncertain'
print('PASS staged recovery, stale requests, restart, statistics and durable cleanup')


