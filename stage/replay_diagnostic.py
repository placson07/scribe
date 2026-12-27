import os, sys, json, io, wave, zipfile, time, types
from pathlib import Path
base = Path(os.environ['NOVA_REPLAY'])
os.environ['LOCALAPPDATA'] = str(base)
os.environ.pop('NOVA_TEST', None)
import speech_diagnostic as s, keys19 as keys
from engine14 import hardware as real_hardware
keys.default = {'mods': 2, 'key': 118, 'phrase': 'Local test'}
log = base / 'events'
queued = []
scenario = bool(os.environ.get("NOVA_TEST_SCENARIO"))
def event(msg):
    with log.open('a') as f:
        f.write(msg + '\n')
class Input:
    def __init__(self, channels, samplerate, dtype, blocksize, callback, device=None):
        assert (channels, samplerate, dtype, blocksize) == (1, 16000, 'int16', 800)
        self.callback = callback
    @property
    def active(self):
        return not (base / 'disconnect').exists()
    def start(self):
        if (base / 'missing').exists():
            raise OSError()
        i = int((base / 'clip').read_text().strip())
        with zipfile.ZipFile(Path.home() / 'Documents' / 'Nova voice set.zip') as z:
            with wave.open(io.BytesIO(z.read(str(i) + '.wav'))) as w:
                raw = w.readframes(w.getnframes())
        for n in range(0, len(raw), 1600):
            block = raw[n:n + 1600]
            self.callback(memoryview(block), len(block) // 2, None, types.SimpleNamespace(input_overflow=False))
        event('started')
    def close(self):
        event('closed')
sys.modules['sounddevice'] = types.SimpleNamespace(RawInputStream=Input, query_devices=lambda: [dict(hostapi=0, name='Replay mic', max_input_channels=1)], query_hostapis=lambda: [dict(name='Windows DirectSound')], _initialize=lambda: None, _terminate=lambda: None)
for line in sys.stdin:
    cmd = line.strip()
    try:
        if scenario and cmd.startswith('scenario:'):
            raw = json.loads(cmd[9:])
            if 'lowMemory' in raw:
                s.engine.hardware_fn = (lambda: dict(real_hardware(), available_mib=600)) if raw['lowMemory'] else real_hardware
            if 'signal' in raw:
                (base / raw['signal']).touch()
            if 'clip' in raw:
                (base / 'clip').write_text(str(raw['clip']))
            if 'event' in raw:
                queued.append(raw)
            if 'disconnect' in raw:
                path = base / 'disconnect'
                if raw['disconnect']:
                    path.touch()
                else:
                    path.unlink(missing_ok=True)
            if 'missing' in raw:
                path = base / 'missing'
                if raw['missing']:
                    path.touch()
                else:
                    path.unlink(missing_ok=True)
            if 'kill' in raw:
                (base / 'kill').touch()
            r = {}
        elif scenario and cmd in ('poll', 'draft-poll') and queued:
            r = queued.pop(0)
            r['level'] = s.peak
        elif cmd == 'finish' and (base / 'kill').exists():
            (base / 'kill').unlink()
            event('kill')
            os._exit(1)
        elif cmd == 'draft-poll' and keys.binding and (base / 'drop').exists():
            time.sleep(.025)
            m = keys.w.MSG()
            if keys.u.PeekMessageW(keys.c.byref(m), None, 786, 786, 1):
                event('dropped')
            r = keys.poll(True)
        else:
            if scenario and s.stream and not (base / 'disconnect').exists():
                s.lastFrame = time.monotonic()
            r = s.command(cmd)
        if cmd.startswith("db:"):
            op = json.loads(cmd[3:])["op"]
            if op in ('ack', 'delete'):
                event('discard')
            if op == 'retry':
                event('finish')
        if cmd in ('finish', 'discard', 'load', 'settings', 'save', 'pause', 'resume', 'outside') or cmd.startswith(('save:', 'controls:', 'cleanup-save:')):
            event(cmd.split(':')[0] + (' conflict' if r.get('conflict') else ''))
        if r.get('event'):
            event(r['event'])
        if r.get('delivered'):
            event('delivered')
    except Exception as e:
        r = {'error': type(e).__name__}
        event(str(r))
    print(json.dumps(r), flush=True)
