"""Replay approved fixtures through the opt-in save path; print aggregate results only."""
import io, json, os, sys, tempfile, types, wave, zipfile
from pathlib import Path
with tempfile.TemporaryDirectory(prefix='nova-diagnostic-replay-') as td:
    os.environ['LOCALAPPDATA']=td
    os.environ['NOVA_TEST']=str(Path(td)/'report.json')
    import speech_diagnostic as s
    raw=b''
    class Stream:
        def __init__(self,callback,**kwargs):self.callback=callback;self.active=True
        def start(self):
            for i in range(0,len(raw),1600):
                block=raw[i:i+1600]
                self.callback(memoryview(block),len(block)//2,None,types.SimpleNamespace(input_overflow=False))
        def close(self):self.active=False
    sys.modules['sounddevice']=types.SimpleNamespace(RawInputStream=Stream,_initialize=lambda:None,_terminate=lambda:None)
    try:
        active=s.load(); totals={'words':0,'edits':0,'saved':0}
        with zipfile.ZipFile(Path.home()/'Documents'/'Nova voice set.zip') as z:
            refs=json.loads(z.read('references.json'))
            for i in range(10):
                with wave.open(io.BytesIO(z.read(str(i)+'.wav'))) as w:raw=w.readframes(w.getnframes())
                if i%2==0:s.command('diagnostic-arm')
                uid=s.command('start')['id'];result=s.command('finish')
                if i%2==0:
                    saved=s.command('diagnostic-status')['result'];assert saved['saved']
                    with wave.open(saved['path'],'rb') as w:assert w.readframes(w.getnframes())==raw
                    totals['saved']+=1
                ref=s.words(refs[i][1]);totals['words']+=len(ref)
                original=s.store.db.execute("SELECT body FROM versions WHERE record=? AND source='Original'",(uid,)).fetchone()[0]
                if ref:totals['edits']+=s.score(ref,s.words(original))
                s.store.ack(uid)
        print(json.dumps({'backend':active['backend'],'clips':10,**totals,'wer_pct':round(100*totals['edits']/totals['words'],2)}))
    finally:s.stop();s.scheduler.close();s.engine.close();s.store.db.close()
