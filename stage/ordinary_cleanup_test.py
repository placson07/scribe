import sys,tempfile,sqlite3
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from nova_delivery import DeliveryStore
from recovery import delete_record,cleanup_discarded_files
with tempfile.TemporaryDirectory(prefix='nova-cleanup-ordinary-') as folder:
 root=Path(folder)
 with DeliveryStore(root) as owner:
  s,l=owner.store,owner.ledger;uid=s.new();s.queue(uid);g=s.claim(uid);s.commit(uid,g,'synthetic text',10)
  pcm=s.path(uid);pcm.write_bytes(b'fake');directory=root/'diagnostic-recordings';directory.mkdir();wav=directory/(uid+'.wav');wav.write_bytes(b'fake');unrelated=directory/'unrelated.wav';unrelated.write_bytes(b'untouched')
  assert delete_record(s,uid)
  def locked_pcm(p):
   if p==pcm:raise OSError('locked')
   p.unlink(missing_ok=True)
  assert cleanup_discarded_files(s,root,locked_pcm)==1
  assert pcm.exists() and not wav.exists() and unrelated.exists()
 with DeliveryStore(root) as owner:
  assert owner.store.db.execute('SELECT COUNT(*) FROM discarded_audio_cleanup WHERE record_id=?',(uid,)).fetchone()[0]==1
  assert cleanup_discarded_files(owner.store,root)==0
  assert not pcm.exists() and unrelated.exists()
  uid=owner.store.new();owner.store.queue(uid);g=owner.store.claim(uid);owner.store.commit(uid,g,'synthetic text',10)
  rev=owner.store.db.execute('SELECT rev FROM records WHERE id=?',(uid,)).fetchone()[0]
  assert owner.ledger.claim('guard','guardticket',uid,rev)
  try:delete_record(owner.store,uid);raise AssertionError('deleted reserved item')
  except sqlite3.IntegrityError:pass
  assert owner.store.db.execute('SELECT COUNT(*) FROM discarded_audio_cleanup WHERE record_id=?',(uid,)).fetchone()[0]==0
  uid=owner.store.new();owner.store.queue(uid);g=owner.store.claim(uid);owner.store.commit(uid,g,'synthetic text',10)
  pcm=owner.store.path(uid);pcm.write_bytes(b'fake');wav=directory/(uid+'.wav');wav.write_bytes(b'fake')
  assert delete_record(owner.store,uid)
  def locked_wav(p):
   if p==wav:raise OSError('locked')
   p.unlink(missing_ok=True)
  assert cleanup_discarded_files(owner.store,root,locked_wav)==1
  assert not pcm.exists() and wav.exists()
 with DeliveryStore(root) as owner:
  assert owner.store.db.execute('SELECT COUNT(*) FROM discarded_audio_cleanup WHERE record_id=?',(uid,)).fetchone()[0]==1
  assert cleanup_discarded_files(owner.store,root)==0 and not wav.exists()
print('PASS ordinary deletion cleanup retry, independent files and transaction rollback')
