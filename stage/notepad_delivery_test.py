import sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from nova_delivery import DeliveryStore
from notepad_delivery import deliver
class FakeKeys:
    def __init__(self,fail=False): self.calls=0; self.fail=fail; self.dest=('fixture',)
    def capture(self): return self.dest
    def insert(self,dest,text,deadline):
        self.calls+=1
        if self.fail: raise OSError('synthetic transport failure')
        return True

def pending(store):
    uid=store.new();store.queue(uid);g=store.claim(uid);store.commit(uid,g,'synthetic text',100)
    return uid
with tempfile.TemporaryDirectory(prefix='nova-notepad-stage-') as root:
    with DeliveryStore(root) as owner:
        key=FakeKeys();uid=pending(owner.store)
        assert deliver(owner.ledger,owner.store,key,key.dest,uid,'synthetic text')=='uncertain'
        assert key.calls==1 and owner.store.status(uid)['state']=='held'
        assert deliver(owner.ledger,owner.store,key,key.dest,uid,'synthetic text')=='blocked'
        assert key.calls==1
        uid2=pending(owner.store);broken=FakeKeys(True)
        assert deliver(owner.ledger,owner.store,broken,broken.dest,uid2,'synthetic text')=='uncertain'
        assert broken.calls==1
        uid3=pending(owner.store);other=FakeKeys()
        assert deliver(owner.ledger,owner.store,other,('wrong',),uid3,'synthetic text')=='blocked'
        assert other.calls==0
        uid4=pending(owner.store)
        class ReturnedFocus(FakeKeys):
            def capture(self): return self.original
        bounced=ReturnedFocus();bounced.original=bounced.dest
        original_claim=owner.ledger.claim
        def claim_after_focus_loss(*args):
            bounced.dest=None
            return original_claim(*args)
        owner.ledger.claim=claim_after_focus_loss
        try:
            assert deliver(owner.ledger,owner.store,bounced,bounced.original,uid4,'synthetic text')=='blocked'
            assert bounced.calls==0
        finally: owner.ledger.claim=original_claim
    with DeliveryStore(root) as owner:
        assert owner.store.status(uid)['state']=='held'
        assert owner.store.status(uid2)['state']=='held'
        assert owner.store.db.execute("SELECT count(*) FROM delivery_intents WHERE state='uncertain'").fetchone()[0]==2
print('PASS staged Notepad routing, no automatic ack or duplicate, exception and restart recovery')

