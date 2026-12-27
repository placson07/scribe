"""Saved-voice calibration. Return aggregate timing and scored word edits only."""
import csv, io, json, math, re, statistics, time, wave, zipfile
from pathlib import Path
def tokens(s):
    s=s.lower().replace('twenty five dollars','25').replace('a hundred','100').replace('one hundred','100')
    return re.findall(r"\w+(?:'\w+)?",s.replace('’',"'"))
def distance(a,b):
    d=list(range(len(b)+1))
    for i,x in enumerate(a):
        prev=d;d=[i+1]
        for j,y in enumerate(b):d.append(min(prev[j+1]+1,d[j]+1,prev[j]+(x!=y)))
    return d[-1]
def measure(decode,passes=2,language=None):
    if type(passes)!=int or passes not in (1,2,3):raise ValueError()
    archive=Path.home()/'Documents'/'Nova voice set.zip'
    if not archive.exists():return dict(error='missing_samples')
    clips=[]
    with zipfile.ZipFile(archive) as z:
        refs=json.loads(z.read('references.json'))
        for i in range(10):
            with wave.open(io.BytesIO(z.read(str(i)+'.wav'))) as w:
                if (w.getnchannels(),w.getframerate(),w.getsampwidth())!=(1,16000,2):raise ValueError()
                clips.append(w.readframes(w.getnframes()))
    groups=['en','tl','mix','en','tl','mix','en','tl','mix','free']
    ref_words=[tokens(row[1]) for row in refs[:10]]
    counts={name:sum(len(ref_words[i]) for i,g in enumerate(groups) if g==name) for name in ('en','tl','mix')}
    if counts!={'en':42,'tl':31,'mix':40}:return dict(error='reference_mismatch')
    t=time.perf_counter();first=decode(clips[0],language)
    cold=round(1000*(time.perf_counter()-t))
    if first.get('error'):return first
    runs=[]
    per_language={group:[] for group in counts}
    same={i:None for i in range(10)}
    repeat_matches=0
    for n in range(passes):
        totals={g:0 for g in counts}
        for i,raw in enumerate(clips):
            t=time.perf_counter();res=decode(raw,language)
            ms=round(1000*(time.perf_counter()-t))
            if res.get('error'):return res
            runs.append(ms)
            text=res['text']
            if n==0:same[i]=text
            elif same[i]==text:repeat_matches+=1
            if groups[i] in totals:
                totals[groups[i]]+=distance(ref_words[i],tokens(text))
        for g in totals:per_language[g].append(totals[g])
    ordered=sorted(runs)
    return dict(clips=10,scored=9,passes=passes,words=counts,edits=per_language,
                median_ms=statistics.median(runs),p95_ms=ordered[math.ceil(.95*len(ordered))-1],
                first_ms=cold,repeat_matches=repeat_matches,repeat_count=10*(passes-1),
                engine=first['engine'])

