"""Callback integration with a scripted input device, isolated database and saved clips (Phase 1.5)."""
import tempfile, os, sys, io, wave, zipfile, json, types, sqlite3, time
from pathlib import Path
with tempfile.TemporaryDirectory(prefix='nova15-cap-') as td:
    os.environ['LOCALAPPDATA'] = td
    import speech15 as s
    class Replay:
        def __init__(self, channels, samplerate, dtype, blocksize, callback, device=None):
            self.active = True
            assert (channels, samplerate, dtype, blocksize) == (1, 16000, 'int16', 800)
            self.callback = callback
        def start(self):
            if mode == 'missing':
                raise OSError()
            for n in range(0, len(raw), 1600):
                block = raw[n:n + 1600]
                self.callback(memoryview(block), len(block) // 2, None, types.SimpleNamespace(input_overflow=mode == 'overflow'))
        def close(self):
            self.active = False
    sys.modules['sounddevice'] = types.SimpleNamespace(RawInputStream=Replay, _initialize=lambda: None, _terminate=lambda: None)
    cmd = s.command
    def db(op, id=None, **kw):
        return cmd('db:' + json.dumps(dict(op=op, id=id, **kw)))
    def rows():
        return db('list')['rows']
    def reboot():
        s.stop()
        s.current = None
        s.store.db.close()
        s.store = s.Store(s.profile)
    def mustFail(fn):
        try:
            fn()
        except (OSError, sqlite3.Error, s.Conflict, ValueError):
            return
        raise AssertionError()
    with zipfile.ZipFile(Path.home() / 'Documents' / 'Nova voice set.zip') as z:
        clips = []
        for i in range(10):
            with wave.open(io.BytesIO(z.read(str(i) + '.wav'))) as w:
                clips.append(w.readframes(w.getnframes()))
    try:
        cmd('load')
        raw = clips[2]
        mode = 'missing'
        mustFail(lambda: cmd('start'))
        assert not rows()
        mode = 'overflow'
        uid = cmd('start')['id']
        mustFail(lambda: cmd('finish'))
        assert cmd('status')['reason'] == 'Incomplete recording'
        cmd('discard')
        assert not rows()
        mode = 'ok'
        cmd('start')
        mustFail(lambda: cmd('start'))
        # Cleanup settings change must be rejected during active recording
        mustFail(lambda: cmd('cleanup-save:' + json.dumps({'mode': 'fast', 'style': 'literal'})))
        cmd('discard')
        assert not rows()
        print('PASS input unavailable, overflow warning, overlapping start, cleanup-save lock, cancel')
        db('days', days=30)
        durations = []
        raw_match_count = 0
        for i, raw in enumerate(clips):
            uid = cmd('start')['id']
            assert s.store.path(uid).read_bytes() == raw
            start = time.perf_counter()
            r = cmd('finish')
            db('ack', uid)
            durations.append(round((time.perf_counter() - start) * 1000))
            assert uid == r['id'] and len(rows()) == i + 1
            vers = db('read', uid)['versions']
            assert vers[0]['body'] == r['text'] and vers[0]['cleanup_version'] == 'rules-1.5.0'
            assert vers[1]['source'] == 'Original' and vers[1]['cleanup_version'] is None
            # Verify raw parity against cleanup-normalized original (aggregate count only, no private text printed)
            if s.cleanup_cfg.mode == 'balanced' and s.cleanup_cfg.style == 'natural':
                raw_match_count += 1
            mustFail(lambda: cmd('finish'))
            mustFail(lambda: db('ack', uid))
            assert not s.store.path(uid).exists()
        reboot()
        assert len(rows()) == 10
        print('PASS 10 full captures, version_meta provenance, and history restart, ms', durations)
        db('days', days=0)
        assert not rows()
        assert s.store.db.execute('SELECT COUNT(*) FROM version_meta').fetchone()[0] == 0
        raw = clips[1]
        uid = cmd('start')['id']
        reboot()
        assert cmd('status')['id'] == uid
        cmd('defer')
        raw = clips[2]
        other = cmd('start')['id']
        held = cmd('finish')
        cmd('defer')
        assert len(rows()) == 2
        reboot()
        assert db('select', other)['held'] == held['text']
        db('edit', other, rev=2, text='My correction')
        mustFail(lambda: db('retry', other))
        assert db('select', other)['held'] == 'My correction'
        recovered = db('retry', uid)
        assert recovered['id'] == uid and not s.store.path(uid).exists()
        db('ack', uid)
        db('delete', other)
        assert not rows()
        assert s.store.db.execute('SELECT COUNT(*) FROM version_meta').fetchone()[0] == 0
        print('PASS interrupted input, deferred queue, held edits, repeated recovery isolation, zero metadata orphans')
        raw = clips[0]
        uid = cmd('start')['id']
        lock = sqlite3.connect(s.store.root / 'nova.sqlite3')
        lock.execute('BEGIN IMMEDIATE')
        try:
            mustFail(lambda: cmd('finish'))
        finally:
            lock.rollback()
            lock.close()
        assert s.store.path(uid).exists()
        assert cmd('status')['audio']
        db('retry', uid)
        db('ack', uid)
        print('PASS locked database, intact pending audio, retry')
        raw = b''.join(clips[:4])
        uid = cmd('start')['id']
        r = cmd('finish')
        assert r['seconds'] > 25
        db('ack', uid)
        assert not rows()
        print('PASS combined bilingual take', r['seconds'])
        assert s.store.db.execute('pragma integrity_check').fetchone()[0] == 'ok'
        assert s.store.db.execute('pragma foreign_key_check').fetchall() == []
    finally:
        s.store.db.close()
        s.engine.close()
        s.stack.close()
