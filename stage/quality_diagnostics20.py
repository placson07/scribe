"""Local, aggregate-only evaluation of existing user-approved audio fixtures."""
import io, json, math, os, statistics, tempfile, wave, zipfile
from pathlib import Path

with tempfile.TemporaryDirectory(prefix='nova-quality20-') as profile:
    os.environ['LOCALAPPDATA'] = profile
    import speech19 as s
    try:
        active = s.engine.prepare()
        variants = {'original': [], 'end_trim_100ms': [], 'end_trim_200ms': [], 'silence_pad_250ms': []}
        metrics = []
        with zipfile.ZipFile(Path.home() / 'Documents' / 'Nova voice set.zip') as z:
            refs = json.loads(z.read('references.json'))
            for i in range(9):
                with wave.open(io.BytesIO(z.read(str(i) + '.wav'))) as w:
                    assert (w.getnchannels(), w.getframerate(), w.getsampwidth()) == (1, 16000, 2)
                    raw = w.readframes(w.getnframes())
                import array
                values = array.array('h', raw)
                rms = lambda xs: math.sqrt(sum(x*x for x in xs)/len(xs)) if xs else 0
                metrics.append((rms(values[-3200:]), rms(values), sum(abs(x)>=32760 for x in values)/len(values)))
                reference = s.words(refs[i][1])
                for name, data in [('original',raw),('end_trim_100ms',raw[:-3200]),('end_trim_200ms',raw[:-6400]),('silence_pad_250ms',bytes(8000)+raw+bytes(8000))]:
                    text = s.engine.decode(data)['text']
                    variants[name].append(s.score(reference, s.words(text)))
        print(json.dumps({'backend':active['backend'],'clips':9,'words':sum(len(s.words(row[1])) for row in refs[:9]),'edits':{k:sum(v) for k,v in variants.items()},'edits_by_group':{k:{label:sum(v[i] for i in ids) for label,ids in {'english':(0,3,6),'filipino':(1,4,7),'mixed':(2,5,8)}.items()} for k,v in variants.items()},'improved_clips':{k:sum(a<b for a,b in zip(v,variants['original'])) for k,v in variants.items()},'worsened_clips':{k:sum(a>b for a,b in zip(v,variants['original'])) for k,v in variants.items()},'clips_loud_end':sum(end>overall*.5 for end,overall,_ in metrics),'max_saturated_fraction':max(row[2] for row in metrics)}))
    finally:
        s.scheduler.close(); s.engine.close(); s.store.db.close()
