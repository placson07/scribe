"""Analyze the latest user-authorized diagnostic WAV without emitting audio or text."""
import array, hashlib, json, math, os, statistics, tempfile, wave
from pathlib import Path

folder=Path(os.environ['LOCALAPPDATA'])/'NovaPhase12'/'diagnostic-recordings'
files=sorted(folder.glob('*.wav'),key=lambda p:p.stat().st_mtime,reverse=True)
if not files:raise SystemExit('No saved diagnostic recording found')
recording=files[0]
before=hashlib.sha256(recording.read_bytes()).digest()
with wave.open(str(recording),'rb') as w:
    channels,width,rate=w.getnchannels(),w.getsampwidth(),w.getframerate()
    if (channels,width,rate)!=(1,2,16000):raise SystemExit('Unsupported recording format')
    raw=w.readframes(w.getnframes())
samples=array.array('h',raw)
def rms(xs):return math.sqrt(sum(x*x for x in xs)/len(xs)) if xs else 0
def db(x):return round(20*math.log10(x/32768),1) if x else None
chunks=[samples[i:i+800] for i in range(0,len(samples),800)]
levels=[rms(c) for c in chunks]
maximum=max(levels,default=0)
threshold=max(100,maximum*.08)
active=[i for i,x in enumerate(levels) if x>=threshold]
longest=run=0
for value in samples:
    run=run+1 if value==0 else 0
    longest=max(longest,run)
summary={'seconds':round(len(samples)/rate,2),'peak_dbfs':db(max(map(abs,samples),default=0)),
         'overall_rms_dbfs':db(rms(samples)),'loudest_50ms_rms_dbfs':db(maximum),
         'first_200ms_rms_dbfs':db(rms(samples[:3200])),'last_200ms_rms_dbfs':db(rms(samples[-3200:])),
         'clipped_samples':sum(abs(x)>=32760 for x in samples),'longest_exact_silence_ms':round(longest/rate*1000),
         'first_active_estimate_ms':active[0]*50 if active else None,
         'last_active_to_end_estimate_ms':round((len(samples)/rate-(active[-1]+1)*.05)*1000) if active else None}
with tempfile.TemporaryDirectory(prefix='nova-local-diagnostic-') as td:
    os.environ['LOCALAPPDATA']=td
    os.environ['NOVA_TEST']=str(Path(td)/'report.json')
    import speech19 as s
    try:
        backend=s.load()['backend']
        runs=[s.decode(raw)['text'] for _ in range(3)]
        reference='The quick brown fox jumps over the lazy dog.'
        summary['provisional_reference_words']=len(s.words(reference))
        summary['provisional_reference_edits']=s.score(s.words(reference),s.words(runs[0]))
        padded=s.decode(bytes(8000)+raw+bytes(8000))['text']
        amplitude_edits={}
        for gain in (2,4):
            amplified=array.array('h',(max(-32768,min(32767,x*gain)) for x in samples)).tobytes()
            candidate=s.decode(amplified)['text']
            amplitude_edits[str(gain)+'x']=s.score(s.words(runs[0]),s.words(candidate))
        cleaned=s._run_cleanup(runs[0]).text
        summary.update(backend=backend,repeat_matches=sum(x==runs[0] for x in runs[1:]),repeat_comparisons=2,
          padding_changed_normalized_words=s.words(padded)!=s.words(runs[0]),
          padding_word_edits_vs_original=s.score(s.words(runs[0]),s.words(padded)),
          cleanup_changed_normalized_words=s.words(cleaned)!=s.words(runs[0]),amplification_word_edits_vs_original=amplitude_edits)
    finally:s.scheduler.close();s.engine.close();s.store.db.close()
summary['original_unchanged']=hashlib.sha256(recording.read_bytes()).digest()==before
print(json.dumps(summary))
