from pathlib import Path
import tempfile, os, subprocess, json, sys, time, statistics
from storage15 import Store
import cleanup15 as c15
root = Path(__file__).parent.resolve()


def p95(vals):
    s = sorted(vals)
    idx = max(0, int(round(0.95 * len(s) + 0.499999)) - 1)
    return s[min(idx, len(s) - 1)]


with tempfile.TemporaryDirectory(prefix='nova15-lib-') as tmp:
    result = Path(tmp) / 'results.json'
    d = Store(Path(tmp) / 'isolated-test' / 'NovaPhase12')
    uid = d.new()
    d.queue(uid)
    raw_seed = ' Example   only. '
    cl = c15.clean(raw_seed, 'balanced', 'natural')
    d.commit(uid, d.claim(uid), raw_seed, 1100, cleaned_text=cl.text, cleanup_meta=cl.metadata())
    d.db.close()
    p = subprocess.run(
        [root.parent / 'outputs/Nova-1.8.exe'],
        env=dict(os.environ, NOVA_TEST=str(result), NOVA_PY=sys.executable, NOVA_WORKER=str(root / 'speech18.py')),
        timeout=90,
    )
    time.sleep(1.5)
    data = json.loads(result.read_text('utf8'))
    print(data['checks'])
    assert 'error' not in data and all(data['checks'].values()) and data['checks']['removed']
    assert len(data['rows']) == 31
    print('Delivered', sum(r['ok'] for r in data['rows']), 'of 31')
    assert all(r['ok'] for r in data['rows'])
    warm_ms = [r['ms'] for r in data['rows'][1:]]
    cl_ms = [r['cleanupMs'] for r in data['rows'][1:] if isinstance(r.get('cleanupMs'), (int, float))]
    summary = {
        'warm_count': len(warm_ms),
        'warm_median_ms': statistics.median(warm_ms),
        'warm_p95_ms': p95(warm_ms),
        'cleanup_median_ms': round(statistics.median(cl_ms), 3) if cl_ms else None,
        'cleanup_p95_ms': round(p95(cl_ms), 3) if cl_ms else None,
    }
    data['summary'] = summary
    print('Timing summary:', summary)
    (root / 'library18-results.json').write_text(json.dumps(data), 'utf8')
