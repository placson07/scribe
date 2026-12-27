"""Seed only a named staging profile with synthetic uncertain delivery."""
import os,sys
from pathlib import Path
stage=Path(__file__).resolve().parent
sys.path.insert(0,str(stage))
from nova_delivery import DeliveryStore
name=os.environ['NOVA_STAGE_PROFILE'];assert name.startswith('ui-ipc-') and name.replace('-','').isalnum()
root=(stage/'profiles'/name).resolve();assert root.parent==(stage/'profiles').resolve();root.mkdir(parents=True,exist_ok=False)
with DeliveryStore(root) as owner:
 s,l=owner.store,owner.ledger;uid=s.new();s.queue(uid);g=s.claim(uid);s.commit(uid,g,'synthetic text',10)
 rev=s.db.execute('SELECT rev FROM records WHERE id=?',(uid,)).fetchone()[0]
 assert l.claim('ui-attempt','ui-ticket',uid,rev) and l.begin('ui-attempt')=='synthetic text' and l.finish('ui-attempt','uncertain')
 print(uid)
