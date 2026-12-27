import json, os, tempfile
with tempfile.TemporaryDirectory(prefix='nova-quality-') as d:
    os.environ['LOCALAPPDATA'] = d
    import speech19 as s
    try:
        active = s.engine.prepare()
        result = s.engine._child().call({'op': 'benchmark', 'passes': 3}, 180)
        print(json.dumps({k: result[k] for k in ('clips', 'passes', 'words', 'edits', 'repeat_matches', 'repeat_count', 'median_ms')} | {'backend': active['backend']}))
    finally:
        s.scheduler.close()
        s.engine.close()
        s.store.db.close()
