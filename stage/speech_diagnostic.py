"""Local Nova worker (Phase 1.5). Input commands use stdin only. No network or clipboard."""
import sys, os, json, time, io, wave, zipfile, hashlib, array, ctypes, re, threading
from pathlib import Path
from time import perf_counter as clock
from contextlib import ExitStack

root = Path(__file__).resolve().parents[1]
old = root.parent / 'wja'
base = old / 'outputs' / 'Nova'
native = base / 'native'
os.environ['TRANSCRIBE_LIBRARY'] = str(native / 'transcribe.dll')
dll = os.add_dll_directory(str(native))
model = base / 'models' / 'whisper-large-v3-turbo-Q8_0.gguf'

from storage18 import Store, Conflict
from scheduler18 import Scheduler
from models18 import catalog,review
from engine18 import Engine, EngineError
from cleanup15 import CleanupConfig, clean as cleanup_text

profile = Path(os.environ['LOCALAPPDATA']) / 'NovaPhase12'
if os.getenv('NOVA_TEST'):
    profile = Path(os.environ['NOVA_TEST']).parent / 'isolated-test' / 'NovaPhase12'

store = Store(profile)
diagnostic_folder = profile / 'diagnostic-recordings'
if diagnostic_folder.is_dir():
    for leftover in diagnostic_folder.glob('.nova-*.tmp'):
        if re.fullmatch(r'\.nova-[a-f0-9]{32}\.tmp', leftover.name):
            try: leftover.unlink(missing_ok=True)
            except OSError: pass
engine = Engine(profile)
scheduler = Scheduler(profile,engine)
cleanup_cfg = CleanupConfig(profile)
current = None
diagnostic_armed = False
diagnostic_take = None
diagnostic_last = None
lastSweep = time.monotonic()
write_error = False
stack = ExitStack()
session = stream = out = None
capture_lock = threading.RLock()
watch_cancel = threading.Event()
lastHeartbeat = 0
interrupt_reason = None


def _run_cleanup(raw_text, mode=None, style=None):
    use_warn = cleanup_cfg.warning if (mode is None and style is None) else None
    return cleanup_text(
        raw_text,
        mode=cleanup_cfg.mode if mode is None else mode,
        style=cleanup_cfg.style if style is None else style,
        warning=use_warn,
    )


def words(s):
    return re.findall(r"\w+(?:'\w+)?", s.lower().replace('’', "'").replace('twenty five dollars', '25').replace('a hundred', '100').replace('one hundred', '100'))


def score(a, b):
    d = list(range(len(b) + 1))
    for i, x in enumerate(a):
        p = d
        d = [i + 1]
        for j, y in enumerate(b):
            d.append(min(p[j + 1] + 1, d[j] + 1, p[j] + (x != y)))
    return d[-1]


def load():
    active = engine.prepare()
    return dict(device=active['name'], backend=active['backend'], reason=engine.reason)


def decode(data):
    return engine.decode(data)


def sample(i):
    if not 0 <= i < 10:
        raise ValueError()
    with zipfile.ZipFile(Path.home() / 'Documents' / 'Nova voice set.zip') as z:
        ref = json.loads(z.read('references.json'))[i][1]
        with wave.open(io.BytesIO(z.read(str(i) + '.wav'))) as w:
            assert (w.getnchannels(), w.getframerate(), w.getsampwidth()) == (1, 16000, 2)
            result = decode(w.readframes(w.getnframes()))
    # Score WER against RAW ASR transcript BEFORE cleanup (per Phase 1.5 P1 contract).
    raw_text = result['text']
    a = words(ref)
    cleaned = _run_cleanup(raw_text)
    meta = cleaned.metadata()
    result.update(
        rawText=raw_text,
        text=cleaned.text,
        cleanup=meta,
        cleanupMs=meta['cleanup_ms'],
        edits=score(a, words(raw_text)) if a else None,
        words=len(a),
        clip=i,
    )
    return result


def stop():
    global stream, out
    with capture_lock:
        watch_cancel.set()
        try:
            if stream:
                stream.close()
        finally:
            stream = None
            if out:
                saved = out
                out = None
                with saved:
                    saved.flush()
                    os.fsync(saved.fileno())


def interrupt(reason):
    global interrupt_reason
    with capture_lock:
        if not stream:
            return
        interrupt_reason = reason
        try:
            stop()
        except Exception:
            pass


def monitor_capture(cancel):
    while not cancel.wait(.2):
        with capture_lock:
            if cancel.is_set() or not stream:
                return
            try:
                device_lost = not stream.active or time.monotonic() - lastFrame > 2.5
            except Exception:
                device_lost = True
            if device_lost or write_error:
                interrupt('Mic interrupted · Audio may be incomplete')
                return
            if time.monotonic() - lastHeartbeat > 6:
                interrupt('Control connection interrupted · Audio may be incomplete')
                return


def reconcile_interrupt():
    global interrupt_reason
    with capture_lock:
        if not interrupt_reason:
            return None
        reason = interrupt_reason
        if current:
            store.fail_recording(current, reason)
        interrupt_reason = None
        keys.tracking = False
        keys.close()
        return reason


import keys19 as keys, controls19 as controls
controls.init(profile)
lastFrame = 0
peak = 0
if os.getenv('NOVA_TEST'):
    keys.config = Path(os.environ['NOVA_TEST']).with_suffix('.settings')


def process_take(uid):
    try:engine.prepare()
    except EngineError as exc:
        store.defer_resource(uid,exc.code)
        raise
    return store.process(uid,lambda data:engine.decode(data,prepared=True),_run_cleanup)

def save_diagnostic(uid):
    """Save one explicitly selected take, separately from transcript history."""
    target_dir = profile / 'diagnostic-recordings'
    tmp = None
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / (uid + '.wav')
        if target.exists(): raise FileExistsError()
        tmp = target_dir / ('.nova-' + uid + '.tmp')
        with tmp.open('xb') as f:
            with wave.open(f, 'wb') as wav:
                wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(16000)
                with store.path(uid).open('rb') as src:
                    while True:
                        block = src.read(65536)
                        if not block: break
                        wav.writeframesraw(block)
            f.flush(); os.fsync(f.fileno())
        os.replace(tmp, target)
        return dict(saved=True, path=str(target), id=uid)
    except (OSError, wave.Error):
        if tmp:
            try: tmp.unlink(missing_ok=True)
            except OSError: pass
        return dict(saved=False, error='Could not save the diagnostic recording')


def command(cmd):
    global stream, out, current, lastSweep, write_error, lastFrame, peak, lastHeartbeat, watch_cancel, diagnostic_armed, diagnostic_take, diagnostic_last
    if cmd in ('diagnostic-arm', 'diagnostic-disarm'):
        if stream or out: raise Conflict()
        diagnostic_armed = cmd == 'diagnostic-arm'
        return dict(armed=diagnostic_armed)
    if cmd == 'diagnostic-status':
        return dict(armed=diagnostic_armed, active=bool(stream and diagnostic_take == current), result=diagnostic_last)
    if cmd.startswith('diagnostic-delete:'):
        uid = cmd[len('diagnostic-delete:'):]
        store.path(uid)  # Validate the opaque recording identifier.
        target = profile / 'diagnostic-recordings' / (uid + '.wav')
        target.unlink(missing_ok=True)
        if diagnostic_last and diagnostic_last.get('saved') and diagnostic_last.get('id') == uid:
            diagnostic_last = None
        return {}
    if cmd == 'status' and stream:
        interrupt('Control connection interrupted · Audio may be incomplete')
    reason = reconcile_interrupt()
    if reason and cmd in ('poll', 'draft-poll', 'finish', 'outside'):
        return dict(event='lost', reason=reason) if cmd.endswith('poll') else dict(error='Interrupted')
    if cmd=='maintenance-status':return scheduler.status()
    if cmd=='dashboard':
        if stream:raise Conflict()
        return dict(**store.dashboard(),scheduler=scheduler.status(),models=catalog(profile))
    if cmd.startswith('maintenance:'):
        if stream:raise Conflict()
        req=json.loads(cmd[12:]);action=req['action']
        if action=='calibrate':scheduler.queue('calibration')
        elif action=='verify':scheduler.queue('verify',req['model'])
        elif action=='cancel':scheduler.cancel()
        elif action=='policy':scheduler.set_policy(req['policy'])
        elif action=='review':
            review(profile,req['model'],req['digest'],req['approve'])
        else:raise ValueError()
        return dict(scheduler=scheduler.status(),models=catalog(profile))
    if cmd in ('start','external','finish','outside','load','discard') or cmd.startswith(('clip:','engine:','db:')):
        # Informational reads do not preempt; explicit foreground work does.
        is_read=cmd.startswith('db:') and json.loads(cmd[3:]).get('op') in ('list','read','select')
        if not is_read:scheduler.foreground()
    if cmd == 'cleanup-settings':
        return cleanup_cfg.status()
    if cmd.startswith('cleanup-save:'):
        if stream:
            raise Conflict()
        return cleanup_cfg.save(json.loads(cmd[13:]))
    if cmd.startswith('cleanup-preview:'):
        req = json.loads(cmd[16:])
        text = req.get('text', '')
        mode = req.get('mode', cleanup_cfg.mode)
        style = req.get('style', cleanup_cfg.style)
        res = _run_cleanup(text, mode=mode, style=style)
        return dict(text=res.text, cleanup=res.metadata(), cleanupMs=res.cleanup_ms)
    if cmd == 'engine-status':
        return engine.status()
    if cmd.startswith('engine:'):
        if stream:
            raise Conflict()
        req = cmd[7:]
        try:
            if req == 'recheck':
                engine.recheck()
            elif req == 'calibrate':
                scheduler.queue('calibration')
            else:
                engine.apply(req)
        except EngineError as exc:
            return dict(**engine.status(), operation_error=exc.code)
        return engine.status()
    if cmd == 'controls' or cmd == 'refresh-devices' or cmd.startswith('controls:'):
        if stream:
            raise Conflict()
        if cmd.startswith('controls:'):
            controls.save(json.loads(cmd[9:]))
        return controls.get(cmd == 'refresh-devices')
    if cmd == 'clear-pause':
        keys.paused = False
        return {}
    if cmd in ('pause', 'resume'):
        if stream:
            raise Conflict()
        return keys.pause(cmd == 'pause')
    if keys.paused and cmd.startswith('save:'):
        raise Conflict()
    if time.monotonic() - lastSweep > 60 and not stream:
        store.sweep()
        lastSweep = time.monotonic()
    if cmd.startswith('db:'):
        req = json.loads(cmd[3:])
        action = req['op']
        uid = req.get('id')
        if stream:
            raise Conflict()
        if action == 'list':
            return store.listing()
        if action == 'read':
            return dict(versions=store.read(uid))
        if action == 'edit':
            store.edit(uid, req['rev'], req['text'])
        elif action == 'delete':
            command('diagnostic-delete:' + uid)
            store.delete(uid)
        elif action == 'days':
            store.retention(req['days'])
        elif action == 'ack':
            store.ack(uid)
        elif action == 'retry':
            if store.status(uid).get('state') not in ('queued', 'failed'):
                raise Conflict()
            current = uid
            return process_take(uid)
        elif action == 'select':
            item = store.status(uid)
            if item.get('state') in ('queued', 'failed', 'held'):
                current = uid
            return item
        else:
            raise ValueError()
        if uid and uid == current and action in ('ack', 'delete'):
            current = None
        return {}
    if cmd in ('receipt:ready', 'receipt:held'):
        (root / 'work' / 'demo-status.log').write_text(cmd)
        return {}
    if cmd == 'settings':
        return keys.configure()
    if cmd.startswith('save:'):
        return keys.configure(json.loads(cmd[5:]))
    if cmd in ('poll', 'draft-poll'):
        time.sleep(.025)
        if stream:
            lastHeartbeat = time.monotonic()
            try:
                lost = not stream.active or time.monotonic() - lastFrame > 2.5
            except Exception:
                lost = True
            if lost or write_error:
                interrupt('Mic interrupted · Audio may be incomplete')
                return dict(event='lost', reason=reconcile_interrupt())
        r = keys.poll(cmd == 'draft-poll', controls.options['review'], controls.options['mode'] == 'toggle') if keys.binding or keys.paused or keys.tracking else dict(event='unbound')
        r['level'] = peak if stream else 0
        scheduler.tick(recording=bool(stream),event=r.get('event') in ('press','release','cancel','lost'))
        return r
    if cmd == 'defer':
        current = None
        return {}
    if cmd == 'reset':
        keys.tracking = False
        keys.close()
        return {}
    if cmd == 'external':
        if not keys.dest or keys.capture() != keys.dest:
            raise RuntimeError()
        return command('start')
    if cmd == 'outside':
        keys.close()
        done = threading.Event()
        def monitor():
            while not done.wait(.025):
                if keys.capture() != keys.dest:
                    keys.dest = None
                    break
        threading.Thread(target=monitor, daemon=True).start()
        try:
            result = command('finish')
            if keys.insert(keys.dest, result['text']):
                store.ack(result['id'])
                current = None
                result['delivered'] = True
            return result
        finally:
            done.set()
            keys.dest = None
    if cmd == 'status':
        if current and store.status(current).get('state') == 'recording' and not stream:
            store.queue(current)
        return store.status(current) if current else store.pending()
    if cmd == 'load':
        try:
            return load()
        except EngineError as exc:
            return dict(device='Unavailable', reason=engine.reason, operation_error=exc.code)
    if cmd.startswith('clip:'):
        return sample(int(cmd[5:]))
    if cmd == 'start':
        if stream or out:
            raise Conflict()
        diagnostic_take = None
        save_this_take, diagnostic_armed = diagnostic_armed, False
        if save_this_take: diagnostic_last = None
        import sounddevice as sd
        chosen = controls.selected()
        current = store.new()
        if save_this_take: diagnostic_take = current
        write_error = False
        lastFrame = time.monotonic()
        lastHeartbeat = lastFrame
        peak = 0
        watch_cancel = threading.Event()
        first_frame = threading.Event()
        def callback(data, frames, when, status):
            global write_error, lastFrame, peak
            try:
                lastFrame = time.monotonic()
                peak = min(100, max((abs(x) for x in memoryview(data).cast('B').cast('h')[::10]), default=0) // 118)
                written = out.write(bytes(data))
                if written != len(data) or status.input_overflow:
                    write_error = True
                if written == len(data) and written > 0:
                    first_frame.set()
            except Exception:
                write_error = True
        try:
            out = store.path(current).open('xb', buffering=0)
            stream = sd.RawInputStream(device=chosen, channels=1, samplerate=16000, dtype='int16', blocksize=800, callback=callback)
            stream.start()
            if not first_frame.wait(2):raise OSError('Microphone produced no audio')
            if write_error:raise OSError('Microphone input overflow')
            keys.tracking = True
            lastHeartbeat = time.monotonic()
            controls.sound(True)
            threading.Thread(target=monitor_capture, args=(watch_cancel,), daemon=True).start()
        except Exception:
            diagnostic_take = None
            stop()
            if current and store.path(current).exists() and store.path(current).stat().st_size:
                store.fail_recording(current, 'Microphone start interrupted')
            else:
                store.delete(current)
                current = None
            raise
        return dict(recording=True, id=current, diagnostic=diagnostic_take == current)
    if cmd == 'finish':
        keys.tracking = False
        keys.close()
        stop()
        controls.sound(False)
        if reconcile_interrupt():
            raise IOError('Interrupted')
        if not current:
            raise Conflict()
        store.queue(current)
        if write_error:
            gen = store.claim(current)
            store.fail(current, gen, 'Incomplete recording')
            diagnostic_take = None
            raise IOError()
        if diagnostic_take == current:
            diagnostic_last = save_diagnostic(current)
        diagnostic_take = None
        return process_take(current)
    if cmd == 'discard':
        diagnostic_take = None
        keys.tracking = False
        keys.close()
        stop()
        controls.sound(False)
        if current:
            command('diagnostic-delete:' + current)
            store.delete(current)
            current = None
        return {}
    if cmd == 'seq':
        return dict(seq=ctypes.windll.user32.GetClipboardSequenceNumber())
    raise ValueError()


if __name__ == '__main__':
    for s in (sys.stdin, sys.stdout):
        if hasattr(s, 'reconfigure'):
            try:
                s.reconfigure(encoding='utf-8')
            except Exception:
                pass
    try:
        for line in sys.stdin:
            t = clock()
            try:
                result = command(line.strip())
            except Exception as e:
                result = dict(error=type(e).__name__)
            result['workerMs'] = round(1000 * (clock() - t))
            print(json.dumps(result), flush=True)
    finally:
        stop()
        keys.uninstall_hook()
        scheduler.close()
        engine.close()
        stack.close()
