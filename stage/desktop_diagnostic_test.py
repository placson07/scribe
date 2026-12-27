from pathlib import Path
import os, sys, json, tempfile, subprocess, time
root = Path(__file__).parent.resolve()
with tempfile.TemporaryDirectory(prefix='nova15-') as folder:
    profile = Path(folder)
    report = profile / 'report.json'
    env = dict(
        os.environ,
        NOVA_TEST=str(report),
        NOVA_REPLAY=str(profile),
        NOVA_TEST_SCENARIO='1',
        NOVA_TEST_TRAY='1',
        NOVA_PY=sys.executable,
        NOVA_WORKER=str(root / 'replay_diagnostic.py'),
    )
    exe = root.parent / 'outputs/Nova-1.9-diagnostic.exe'
    p = subprocess.Popen([exe, '--tray'], env=env)
    try:
        for _ in range(250):
            if p.poll() is not None:
                break
            if (profile / 'reveal').exists():
                subprocess.run([exe], env=env, timeout=10)
                break
            time.sleep(.1)
        p.wait(timeout=120)
        time.sleep(1)
        if not report.exists():
            raise RuntimeError('No report')
        result = json.loads(report.read_text('utf8'))
        print(json.dumps(result))
        (root / 'desktop-diagnostic-results.json').write_text(json.dumps(result), 'utf8')
        assert not result.get('error') and all(result['checks'].values()) and len(result['rows']) == 10
    finally:
        if p.poll() is None:
            p.terminate()
            p.wait()
        if (profile / 'events').exists():
            print('Events:', (profile / 'events').read_text()[-1200:])
