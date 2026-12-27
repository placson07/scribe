"""Synthetic, local-only tests of one-take diagnostic consent and WAV export."""
import os, sys, tempfile, types, wave
from pathlib import Path

with tempfile.TemporaryDirectory(prefix='nova-diagnostic-test-') as temp:
    os.environ['LOCALAPPDATA']=temp
    os.environ['NOVA_TEST']=str(Path(temp)/'report.json')
    import speech_diagnostic as s
    raw=bytes([12,3,45,6])*800
    mode='ok'
    class Stream:
        def __init__(self,callback,**kwargs):self.callback=callback;self.active=True
        def start(self):
            if mode=='missing':raise OSError('unavailable')
            self.callback(memoryview(raw),len(raw)//2,None,types.SimpleNamespace(input_overflow=mode=='overflow'))
        def close(self):self.active=False
    sys.modules['sounddevice']=types.SimpleNamespace(RawInputStream=Stream,_initialize=lambda:None,_terminate=lambda:None)
    original_process=s.process_take
    def fake_process(uid):
        s.store.path(uid).unlink();return dict(id=uid,text='fixture')
    s.process_take=fake_process
    cmd=s.command
    folder=s.profile/'diagnostic-recordings'
    try:
        cmd('start');cmd('finish');assert not folder.exists()
        assert cmd('diagnostic-arm')['armed'];uid=cmd('start')['id'];assert cmd('diagnostic-status')['active'];cmd('finish')
        status=cmd('diagnostic-status');assert not status['armed'] and status['result']['saved']
        target=Path(status['result']['path']);assert target.parent==folder
        with wave.open(str(target),'rb') as w:
            assert (w.getnchannels(),w.getsampwidth(),w.getframerate())==(1,2,16000)
            assert w.readframes(w.getnframes())==raw
        cmd('start');cmd('finish');assert len(list(folder.glob('*.wav')))==1
        cmd('diagnostic-arm');cmd('start');cmd('discard');assert len(list(folder.glob('*.wav')))==1
        cmd('diagnostic-arm');mode='missing'
        try:cmd('start');raise AssertionError('expected failure')
        except OSError:pass
        assert not cmd('diagnostic-status')['armed'];mode='ok'
        cmd('start');cmd('finish');assert len(list(folder.glob('*.wav')))==1
        cmd('diagnostic-arm');cmd('start')
        real_save=s.save_diagnostic;s.save_diagnostic=lambda uid:dict(saved=False,error='disk error')
        assert cmd('finish')['text']=='fixture';assert not cmd('diagnostic-status')['result']['saved']
        s.save_diagnostic=real_save
        cmd('diagnostic-arm');assert cmd('diagnostic-disarm')['armed'] is False
        cmd('start');cmd('finish');assert len(list(folder.glob('*.wav')))==1
        cmd('diagnostic-arm');delete_id=cmd('start')['id'];cmd('finish')
        assert len(list(folder.glob('*.wav')))==2
        cmd('diagnostic-delete:'+delete_id);assert len(list(folder.glob('*.wav')))==1
        import unittest.mock as mock
        cmd('diagnostic-arm');cmd('start')
        with mock.patch('wave.Wave_write.writeframesraw',side_effect=OSError('simulated disk failure')):
            cmd('finish')
        assert not cmd('diagnostic-status')['result']['saved']
        assert len(list(folder.glob('*.wav')))==1 and not list(folder.glob('*.tmp'))
        cmd('diagnostic-arm');cmd('start')
        with mock.patch.object(s.os,'replace',side_effect=OSError('simulated rename failure')):
            cmd('finish')
        assert not cmd('diagnostic-status')['result']['saved']
        assert len(list(folder.glob('*.wav')))==1 and not list(folder.glob('*.tmp'))
        cmd('diagnostic-arm');old_id=cmd('start')['id'];cmd('finish')
        s.diagnostic_last=None  # Simulate a restart or a subsequent take.
        cmd('diagnostic-delete:'+old_id);assert len(list(folder.glob('*.wav')))==1
        print('PASS default off, one take, byte-identical WAV, cancel, failed start, next-take isolation, disk failure, disarm')
    finally:
        s.stop();s.scheduler.close();s.engine.close();s.store.db.close()
