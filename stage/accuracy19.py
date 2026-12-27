import os,tempfile,json,statistics,time
from pathlib import Path
with tempfile.TemporaryDirectory(prefix='nova19-accuracy-') as d:
 os.environ['LOCALAPPDATA']=d
 import speech19 as s
 try:
  load=s.load()
  results=[s.sample(i) for i in range(10)]
  edits=sum(x['edits'] or 0 for x in results)
  words=sum(x['words'] for x in results)
  latencies=[x['inference'] for x in results]
  assert words==113
  print(json.dumps(dict(backend=load['backend'],scored_words=words,edits=edits,wer_pct=round(100*edits/words,2),median_ms=statistics.median(latencies),clips=len(results))))
  Path('work/accuracy19-results.json').write_text(json.dumps(dict(backend=load['backend'],words=words,edits=edits,wer_pct=round(100*edits/words,2),median_ms=statistics.median(latencies))))
 finally:s.scheduler.close();s.engine.close();s.store.db.close()
