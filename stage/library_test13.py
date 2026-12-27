from pathlib import Path
import tempfile,os,subprocess,json,sys,zipfile,io,wave
from storage12 import Store
root=Path(__file__).parent.resolve()
with tempfile.TemporaryDirectory() as tmp:
    result=Path(tmp)/'results.json'
    d=Store(Path(tmp)/'isolated-test'/'NovaPhase12')
    uid=d.new()
    d.queue(uid)
    d.commit(uid,d.claim(uid),' Example   only. ',1100)
    d.db.close()
    p=subprocess.run([root.parent/'outputs/Nova-1.3.exe'],env=dict(os.environ,NOVA_TEST=str(result),NOVA_PY=sys.executable,NOVA_WORKER=str(root/'speech13.py')),timeout=60)
    import time;time.sleep(1.5)
    data=json.loads(result.read_text())
    print(data['checks'])
    assert 'error' not in data and all(data['checks'].values()) and data['checks']['removed']
    assert len(data['rows'])==31
    print('Delivered',sum(r['ok'] for r in data['rows']),'of 31')
    assert all(r['ok'] for r in data['rows'])
    (root/'library13-results.json').write_text(json.dumps(data))



