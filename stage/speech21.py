"""Local Nova worker (Phase 1.5). Input commands use stdin only. No network or clipboard."""
import sys, os, json, time, io, wave, zipfile, hashlib, array, ctypes, re, threading, queue, subprocess, urllib.request
from dataclasses import replace as dc_replace
from pathlib import Path
from time import perf_counter as clock
from contextlib import ExitStack

WHISPER_MODELS = ('taglish', 'large')
MODEL_LABELS = {'tinyasr': 'English · TinyASR', 'taglish': 'Taglish · Whisper large v3 turbo', 'large': 'Taglish · Whisper large v3'}

root = Path(r'C:\Users\Administrator\Documents\Codex\2026-12-19\et-s-continue-my-nova-project')
old = Path(r'C:\Users\Administrator\Documents\Codex\2026-12-19\wja')
base = old / 'outputs' / 'Nova'
for native in (
    Path(__file__).resolve().parent.parent / 'native',
    base / 'native',
):
    transcribe = native / 'transcribe.dll'
    if transcribe.is_file():
        os.environ['TRANSCRIBE_LIBRARY'] = str(transcribe)
        try:
            os.add_dll_directory(str(native))
        except (AttributeError, OSError):
            pass
        break
model = Path(__file__).resolve().parent.parent / 'models' / 'whisper-large-v3-turbo-Q8_0.gguf'
if not model.is_file():
    model = base / 'models' / 'whisper-large-v3-turbo-Q8_0.gguf'

from storage18 import Store, Conflict
from scheduler18 import Scheduler
from models18 import catalog,review
from engine18 import Engine, EngineError
from tinyasr_engine import TinyAsr
from dictionary21 import Dictionary
from cleanup15 import CleanupConfig, clean as cleanup_text

# This staging worker cannot open the user's normal profile.
from delivery_ledger import Ledger, OwnerFence
from notepad_delivery import deliver as deliver_notepad
from universal_delivery import capture_target as capture_universal, deliver_universal
from bridge_broker import BridgeBroker, BridgeTarget
from capture_store import CaptureStore, new_capture_record
from wake_capture import WakeCaptureManager, match_wake_phrase
from instance_gate import InstanceGate
from focus_monitor import FocusMonitor
import recovery
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'bridge'))
try:
    from pipe_server import BridgePipeServer
except ImportError:
    BridgePipeServer = None
class StagingStore(Store):
    def import_old(self):
        # Never migrate or remove legacy pending files during isolated testing.
        return
stage_profiles = Path(__file__).resolve().parent / 'profiles'
stage_profiles.mkdir(exist_ok=True)
recovery.ensure_plain_directory(stage_profiles)
profile_name = os.environ.get('NOVA_STAGE_PROFILE', '')
if not re.fullmatch(r'[a-zA-Z0-9_-]{1,60}', profile_name):
    raise RuntimeError('An isolated stage profile name is required')
profile = stage_profiles / profile_name
profile.mkdir(parents=True, exist_ok=True)
recovery.validate_profile_paths(profile)
instance_gate = InstanceGate()
try:
    owner_fence = OwnerFence(profile / 'delivery.lock')
except BaseException:
    instance_gate.close()
    raise
try:
    store = StagingStore(profile)
    ledger = Ledger(store.db, owner_fence)
    ledger.recover()
except BaseException:
    owner_fence.close()
    instance_gate.close()
    raise
diagnostic_folder = profile / 'diagnostic-recordings'
recovery.cleanup_discarded_files(store, profile)
if diagnostic_folder.is_dir():
    for leftover in diagnostic_folder.glob('.nova-*.tmp'):
        if re.fullmatch(r'\.nova-[a-f0-9]{32}\.tmp', leftover.name):
            try: leftover.unlink(missing_ok=True)
            except OSError: pass
engine = Engine(profile)
asr = TinyAsr()
lexicon = Dictionary(profile / 'dictionary.json')
engine_lock = threading.RLock()
scheduler = Scheduler(profile,engine)
cleanup_cfg = CleanupConfig(profile)
capture_store = CaptureStore(store.db)
pending_wake_captures = queue.Queue()
last_wake_error = None
PINNED_EXTENSION_ID = 'ngbheddadbhgjhkpgfaaedonoklpggeh'
DEFAULT_BRIDGE_ORIGINS = [
    'https://chatgpt.com',
    'https://claude.ai',
    'https://gemini.google.com',
    'https://www.perplexity.ai',
    'https://teams.microsoft.com',
    'https://teams.cloud.microsoft',
    'https://mail.google.com',
    'https://outlook.office.com',
    'https://outlook.live.com',
    'https://outlook.cloud.microsoft',
    'https://chat.google.com',
    'https://app.slack.com',
]
bridge_server = None
bridge_broker = None
bridge_target = None
bridge_target_record = None
bridge_quarantine_state = None  # Persists (connection_id, ticket, request_id) across disable/re-enable
bridge_allowed_origins = set()
universal_target = None
universal_target_record = None


def _cancel_bridge_target():
    global bridge_target, bridge_target_record, universal_target, universal_target_record
    universal_target = None
    universal_target_record = None
    tgt = bridge_target
    bridge_target = None
    bridge_target_record = None
    if tgt is not None and bridge_broker is not None:
        try:
            bridge_broker.cancel_active(tgt.ticket, connection_id=tgt.connection_id)
        except Exception:
            pass


def _try_capture_bridge_target(ttl=180.0):
    global bridge_target, bridge_target_record
    if not bridge_server or not bridge_server.is_connected() or not bridge_broker or bridge_broker.is_quarantined:
        return None
    sess = bridge_server._pick_session(None)
    if sess is None or sess.closed:
        return None
    fg = bridge_server._foreground_browser_exe()
    if not fg or sess.connection_info.get('browser_exe') != fg:
        return None
    cid = sess.connection_info['connection_id']
    res = bridge_server.rpc('capture', {'frame_id': 0}, timeout=0.6, connection_id=cid)
    if res.get('result') != 'captured':
        return None
    # Reject immediately if the capturing connection disconnected before target construction (no fallback).
    live_sess = bridge_server._sessions.get(cid)
    if live_sess is None or live_sess.closed:
        return None
    t = res['target']
    conn = live_sess.connection_info
    bridge_target = BridgeTarget(
        connection_id=conn['connection_id'],
        extension_id=conn.get('extension_id', ''),
        origin=t['origin'],
        app_policy=t['app_policy'],
        tab_id=t['tab_id'],
        frame_id=t['frame_id'],
        document_id=t['document_id'],
        editor_fingerprint=t['editor_fingerprint'],
        recipient_hash=t['recipient_hash'],
        window_id=t['window_id'],
        generation=t['generation'],
        ticket=t['ticket'],
        deadline=time.time() + float(ttl),
    )
    bridge_target_record = None
    return bridge_target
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
audio_q = queue.Queue()
held_stream = None
held_device = object()
mic_lock = threading.Lock()
ring = bytearray()
ring_lock = threading.Lock()
# Two seconds from before the take is armed, so a slow start cannot drop the first words.
RING_MAX = 16000 * 2 * 2
capturing = False
take_pcm = bytearray()
fed_at = 0
heard_speech = False


def _run_cleanup(raw_text, mode=None, style=None):
    use_warn = cleanup_cfg.warning if (mode is None and style is None) else None
    return cleanup_text(
        raw_text,
        mode=cleanup_cfg.mode if mode is None else mode,
        style=cleanup_cfg.style if style is None else style,
        warning=use_warn,
    )


def _version_key(value):
    nums = []
    for part in str(value or '').lstrip('vV').split('.'):
        digits = ''
        for ch in part:
            if ch.isdigit():
                digits += ch
            else:
                break
        nums.append(int(digits or 0))
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums[:3])


def _update_check():
    current = '1.0.0'
    latest_msg = 'You are on the latest version.'
    url = 'https://api.github.com/repos/placson07/scribe/releases/latest'
    token = os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN') or ''
    if not token:
        try:
            token = subprocess.check_output(['gh', 'auth', 'token'], text=True, stderr=subprocess.DEVNULL, timeout=5).strip()
        except Exception:
            token = ''
    req = urllib.request.Request(url, headers={'User-Agent': 'Scribe/' + current, 'Accept': 'application/vnd.github+json'})
    if token:
        req.add_header('Authorization', 'Bearer ' + token)
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode('utf-8'))
    except Exception:
        return dict(current=current, latest=current, update=False, url='', message=latest_msg)
    if data.get('draft') or data.get('prerelease'):
        return dict(current=current, latest=current, update=False, url='', message=latest_msg)
    tag = str(data.get('tag_name') or current)
    newer = _version_key(current) < _version_key(tag)
    page = data.get('html_url') or 'https://github.com/placson07/scribe/releases/latest'
    if not newer:
        return dict(current=current, latest=tag.lstrip('vV'), update=False, url='', message=latest_msg)
    return dict(current=current, latest=tag.lstrip('vV'), update=True, url=page, message='Version ' + tag + ' is available.')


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


def stt_status():
    chosen = speech_model()
    if chosen in WHISPER_MODELS:
        from taglish_engine import info as whisper_info, select as select_whisper
        select_whisper(chosen)
        info = whisper_info()
        active = dict(backend=info['backend'], name=info['name'], id=None, threads=info['threads'], model=info['model'])
        return dict(mode=chosen, active=active, hardware=engine.hardware_fn(), devices=[], reason=MODEL_LABELS[chosen], engine_error=None, blocked=False, model=info['name'], calibration=None)
    info = asr.info()
    active = None
    if info['ready']:
        active = dict(backend='cpu', name='TinyASR English', id=None, threads=info['threads'], model='tinyasr', pack=info['pack'])
    return dict(
        mode=info['mode'],
        active=active,
        hardware=engine.hardware_fn(),
        devices=[],
        reason=info['reason'],
        engine_error=info['error'],
        blocked=False,
        model='TinyASR English',
        calibration=None,
    )


def load():
    chosen = speech_model()
    if chosen in WHISPER_MODELS:
        from taglish_engine import prepare, info as whisper_info, select as select_whisper
        select_whisper(chosen)
        prepare()
        info = whisper_info()
        where = 'GPU' if info['backend'] == 'vulkan' else 'CPU'
        return dict(device=info['name'], backend=info['backend'], reason='Taglish. ' + info['name'] + ' on ' + where + '.', threads=info['threads'])
    info = asr.prepare()
    return dict(device='TinyASR English', backend='cpu', reason=asr.reason, threads=info['threads'])


def decode(data):
    return asr.decode(data)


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


def _hot_mic():
    return bool(os.environ.get('NOVA_EXE')) and not os.environ.get('NOVA_TEST') and not os.environ.get('NOVA_REPLAY')


def on_audio(data, frames, when, status):
    """PortAudio callback. The device stays open. Samples are kept only while a take is running."""
    global lastFrame, peak, write_error
    lastFrame = time.monotonic()
    raw = bytes(data)
    if not raw:
        return
    try:
        peak = min(100, max((abs(x) for x in memoryview(raw).cast('h')[::10]), default=0) // 118)
    except (TypeError, ValueError):
        pass
    if capturing:
        audio_q.put(raw)
        if status is not None and getattr(status, 'input_overflow', False):
            write_error = True
        return
    with ring_lock:
        ring.extend(raw)
        extra = len(ring) - RING_MAX
        if extra > 0:
            del ring[:extra]


def clear_audio():
    while True:
        try:
            audio_q.get_nowait()
        except queue.Empty:
            break


def drain_audio():
    """Move queued microphone bytes onto disk. Called only from the worker thread."""
    global write_error
    parts = []
    while True:
        try:
            parts.append(audio_q.get_nowait())
        except queue.Empty:
            break
    if not parts:
        return b''
    blob = b''.join(parts)
    if out is not None:
        try:
            written = out.write(blob)
            if written != len(blob):
                write_error = True
        except Exception:
            write_error = True
    return blob


def _reset_feed():
    global take_pcm, fed_at, heard_speech
    take_pcm = bytearray()
    fed_at = 0
    heard_speech = False


def _pcm_rms(blob):
    count = len(blob) // 2
    if count <= 0:
        return 0.0
    samples = array.array('h')
    samples.frombytes(blob[:count * 2])
    total = 0
    for sample in samples:
        total += sample * sample
    return (total / count) ** 0.5


def flush_live(final=False):
    """Hold the quiet stretch after the key. Send TinyASR the speech, plus the half-second before it.

    A long run of silence at the start makes the recognizer drop the first word.
    """
    global heard_speech, fed_at
    pcm = drain_audio()
    if pcm:
        take_pcm.extend(pcm)
    if not asr.live_active():
        return ''
    if not heard_speech:
        window = 640
        hits = 0
        onset = None
        index = 0
        while index + window <= len(take_pcm):
            if _pcm_rms(take_pcm[index:index + window]) >= 350:
                hits += 1
                if hits >= 2:
                    onset = max(0, index - window)
                    break
            else:
                hits = 0
            index += window
        if onset is None and not final:
            return asr.live_text()
        if onset is None:
            chunk = bytes(take_pcm[fed_at:])
        else:
            heard_speech = True
            start = max(0, onset - 16000)
            chunk = bytes(take_pcm[start:])
        fed_at = len(take_pcm)
        if chunk:
            try:
                return asr.push_live(chunk)
            except EngineError:
                return asr.live_text()
        return asr.live_text()
    if len(take_pcm) > fed_at:
        chunk = bytes(take_pcm[fed_at:])
        fed_at = len(take_pcm)
        try:
            return asr.push_live(chunk)
        except EngineError:
            return asr.live_text()
    return asr.live_text()


def _close_held():
    global held_stream, held_device
    with mic_lock:
        if held_stream is not None:
            try:
                held_stream.close()
            except Exception:
                pass
        held_stream = None
        held_device = object()


def _acquire_mic(chosen, sd):
    """Reuse one already-opened input so the next take does not open the device again."""
    global held_stream, held_device
    with mic_lock:
        if held_stream is not None and held_device == chosen:
            return held_stream
        if held_stream is not None:
            try:
                held_stream.close()
            except Exception:
                pass
            held_stream = None
        held_stream = sd.RawInputStream(
            device=chosen, channels=1, samplerate=16000, dtype='int16',
            latency='low', blocksize=160, callback=on_audio,
        )
        held_device = chosen
        return held_stream


def _prime_mic():
    if not _hot_mic():
        return
    try:
        import sounddevice as sd
        mic = _acquire_mic(controls.selected(), sd)
        if not getattr(mic, 'active', False):
            mic.start()
    except Exception:
        pass


def stop():
    global stream, out, held_stream, capturing
    with capture_lock:
        watch_cancel.set()
        capturing = False
        try:
            if stream and not _hot_mic():
                try:
                    stream.stop()
                    held_stream = stream
                except Exception:
                    try:
                        stream.close()
                    except Exception:
                        pass
                    if held_stream is stream:
                        held_stream = None
        finally:
            stream = None
            _reset_feed()
            asr.end_live()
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
        _cancel_bridge_target()
        keys.tracking = False
        keys.close()
        keys.flush()
        wake_mgr.resume()
        return reason


import keys21 as keys, controls19 as controls
controls.init(profile)
if controls.options.get('review') or controls.options.get('wake_enabled'):
    controls.options['review'] = False
    controls.options['wake_enabled'] = False
    _controls_path = profile / 'controls.json'
    if _controls_path.exists():
        _controls_data = json.loads(_controls_path.read_text('utf8'))
        _controls_data['review'] = False
        _controls_data['wake_enabled'] = False
        _controls_tmp = _controls_path.with_suffix('.tmp')
        _controls_tmp.write_text(json.dumps(_controls_data), 'utf8')
        os.replace(_controls_tmp, _controls_path)
lastFrame = 0
peak = 0
keys.config = profile / 'preferences.json'
keys.talk_mode = 'double' if controls.options.get('mode') in ('double', 'toggle') else 'hold'


def _wake_phrase():
    try:
        if keys.binding and keys.binding.get('phrase'):
            return keys.binding['phrase']
        if keys.config.exists():
            return json.loads(keys.config.read_text('utf8')).get('phrase') or 'Hey Nova'
    except Exception:
        pass
    return 'Hey Nova'


def _wake_decode(pcm_bytes):
    # Skip wake inference if dictation is active or engine is busy.
    if stream or out:
        return {'text': ''}
    if not engine_lock.acquire(blocking=False):
        return {'text': ''}
    try:
        if stream or out:
            return {'text': ''}
        asr.prepare()
        return asr.decode(pcm_bytes, prepared=True)
    finally:
        engine_lock.release()


def _on_wake_capture(pcm_bytes, source, wake_phrase):
    pending_wake_captures.put((pcm_bytes, source, wake_phrase))


def _wake_debug_log(row):
    try:
        with (profile / 'wake-debug.jsonl').open('a', encoding='utf-8') as dbg:
            dbg.write(json.dumps(row) + '\n')
    except Exception:
        pass


wake_mgr = WakeCaptureManager(
    device_fn=controls.selected,
    phrase_fn=_wake_phrase,
    decode_fn=_wake_decode,
    on_capture_complete=_on_wake_capture,
    silence_sec=controls.options.get('wake_silence_sec', 3),
    debug_log_fn=_wake_debug_log,
)
wake_mgr.disable()


def _finalize_capture_pcm(pcm_bytes, source='wake_word', wake_phrase=''):
    """Save raw PCM first as kind='capture', decode, strip wake phrase from cleaned text, classify & drop PCM."""
    global last_wake_error
    uid = new_capture_record(store)
    pcm_path = store.path(uid)
    try:
        with pcm_path.open('xb', buffering=0) as f:
            f.write(pcm_bytes)
            f.flush()
            os.fsync(f.fileno())
        store.queue(uid)
        gen = store.claim(uid)
        with engine_lock:
            asr.prepare()
            result = asr.decode(pcm_bytes, prepared=True)
        raw_text = (result.get('text') or '').strip()
        if not raw_text:
            store.delete(uid)
            return None
        matched, stripped = match_wake_phrase(raw_text, wake_phrase or _wake_phrase())
        note_body = stripped if (matched and stripped) else raw_text
        cleaned = _run_cleanup(note_body)
        final_clean = cleaned.text if isinstance(cleaned.text, str) and cleaned.text.strip() else note_body
        duration_ms = int(len(pcm_bytes) / 32)
        store.commit(
            uid,
            gen,
            raw_text,
            duration_ms,
            engine=result.get('model'),
            cleaned_text=final_clean,
            cleanup_meta=cleaned.metadata(),
        )
        saved = capture_store.save_capture(store, uid, source, final_clean)
        wake_mgr.note_saved_capture(uid)
        last_wake_error = None
        return saved
    except Exception as exc:
        last_wake_error = f'capture_failed:{type(exc).__name__}'
        try:
            pcm_path.unlink(missing_ok=True)
        except OSError:
            pass
        return None


def _drain_pending_wake_captures():
    if stream or out:
        return
    while True:
        try:
            pcm_bytes, source, wake_phrase = pending_wake_captures.get_nowait()
        except queue.Empty:
            break
        _finalize_capture_pcm(pcm_bytes, source=source, wake_phrase=wake_phrase)


def speech_model():
    path = profile / 'speech-model.json'
    try:
        name = json.loads(path.read_text('utf8')).get('model')
    except (OSError, ValueError):
        return 'tinyasr'
    return name if name in ('tinyasr', *WHISPER_MODELS) else 'tinyasr'

def set_speech_model(name):
    if name not in ('tinyasr', *WHISPER_MODELS):
        raise ValueError()
    path = profile / 'speech-model.json'
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps({'model': name}), 'utf8')
    os.replace(tmp, path)
    return dict(model=name, label=MODEL_LABELS[name])

def transcribe_pcm(data):
    chosen = speech_model()
    if chosen in WHISPER_MODELS:
        from taglish_engine import decode, select as select_whisper
        select_whisper(chosen)
        return decode(data)
    return asr.decode(data, prepared=True)

def process_take(uid):
    with engine_lock:
        if speech_model() not in WHISPER_MODELS:
            try:asr.prepare()
            except EngineError as exc:
                store.defer_resource(uid,exc.code)
                raise
        return store.process(uid,transcribe_pcm,_run_cleanup)

def save_diagnostic(uid):
    """Save one explicitly selected take, separately from transcript history."""
    recovery.validate_profile_paths(profile)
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
    global stream, out, current, lastSweep, write_error, lastFrame, peak, lastHeartbeat, watch_cancel, diagnostic_armed, diagnostic_take, diagnostic_last, bridge_server, bridge_broker, bridge_target, bridge_target_record, bridge_quarantine_state, universal_target, universal_target_record, capturing
    try:
        recovery.validate_profile_paths(profile)
    except OSError:
        # Never leave capture running because storage became unavailable.
        if stream: interrupt('Local storage unavailable · Audio may be incomplete')
        elif out:
            try: stop()
            except Exception: pass
        raise
    if cmd in ('diagnostic-arm', 'diagnostic-disarm'):
        if stream or out: raise Conflict()
        diagnostic_armed = cmd == 'diagnostic-arm'
        return dict(armed=diagnostic_armed)
    if cmd == 'diagnostic-status':
        cleanup_pending=recovery.cleanup_discarded_files(store, profile)
        if diagnostic_last and diagnostic_last.get('saved') and not (diagnostic_folder/(diagnostic_last['id']+'.wav')).exists(): diagnostic_last=None
        return dict(armed=diagnostic_armed, active=bool(stream and diagnostic_take == current), result=diagnostic_last,
                    cleanupPending=cleanup_pending)
    if cmd.startswith('diagnostic-delete:'):
        uid = cmd[len('diagnostic-delete:'):]
        store.path(uid)  # Validate the opaque recording identifier.
        state = recovery.status(store, uid).get('state')
        if state in ('reserved', 'sending', 'uncertain'): raise Conflict()
        target = profile / 'diagnostic-recordings' / (uid + '.wav')
        if not recovery._safe_file_for_unlink(profile, target):
            raise OSError('Unsafe diagnostic recording path')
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
        return stt_status()
    if cmd.startswith('engine:'):
        if stream:
            raise Conflict()
        req = cmd[7:]
        try:
            if req == 'recheck':
                asr.close()
                asr.prepare()
            elif req == 'calibrate':
                return dict(**stt_status(), operation_error='calibration_unavailable')
            else:
                asr.set_mode(req)
                asr.prepare()
        except EngineError as exc:
            return dict(**stt_status(), operation_error=exc.code)
        return stt_status()
    if cmd.startswith('capture:'):
        req = json.loads(cmd[8:])
        op = req.get('op')
        if op == 'status':
            _drain_pending_wake_captures()
            st = wake_mgr.status()
            if last_wake_error and not st.get('last_error'):
                st['last_error'] = last_wake_error
            st['counts'] = capture_store.counts()
            return st
        if op == 'wake':
            enabled = bool(req.get('enabled', False))
            sil = int(req.get('silence_sec', controls.options.get('wake_silence_sec', 3)))
            if not (2 <= sil <= 10):
                raise ValueError('silence_sec must be 2..10')
            updated = dict(controls.options)
            updated['wake_enabled'] = False
            enabled = False
            updated['wake_silence_sec'] = sil
            updated['startup'] = controls.autostart()
            controls.save(updated)
            st = wake_mgr.enable(sil) if enabled else wake_mgr.disable()
            st['counts'] = capture_store.counts()
            return st
        if op == 'cancel':
            return dict(cancelled=wake_mgr.cancel_active())
        if op == 'list':
            _drain_pending_wake_captures()
            rows = capture_store.list_captures(
                status=req.get('status'),
                intent=req.get('intent'),
                q=req.get('q', ''),
            )
            return dict(rows=rows, counts=capture_store.counts())
        if op == 'read':
            item = capture_store.get_capture(store, str(req.get('id', '')))
            if item is None:
                return dict(error='not_found')
            return item
        if op == 'update':
            item = capture_store.update_capture(
                store,
                str(req.get('id', '')),
                title=req.get('title'),
                intent=req.get('intent'),
                status=req.get('status'),
                text=req.get('text'),
            )
            if item is None:
                return dict(error='not_found')
            return item
        if op == 'delete':
            ok = capture_store.delete_capture(store, str(req.get('id', '')))
            return dict(deleted=ok, counts=capture_store.counts())
        if op == 'save-text':
            raw = str(req.get('text', '')).strip()
            src = str(req.get('source', 'manual'))
            phrase = _wake_phrase()
            matched, stripped = match_wake_phrase(raw, phrase) if src == 'wake_word' else (False, raw)
            body = stripped if (matched and stripped) else raw
            cleaned = _run_cleanup(body)
            item = capture_store.save_text_capture(store, cleaned.text, source=src, raw_text=raw)
            wake_mgr.note_saved_capture(item['id'])
            return item
        raise ValueError('unknown capture op')
    if cmd == 'controls' or cmd == 'refresh-devices' or cmd.startswith('controls:'):
        if stream:
            raise Conflict()
        if cmd.startswith('controls:'):
            _close_held()
            controls.save(json.loads(cmd[9:]))
            keys.talk_mode = 'double' if controls.options.get('mode') in ('double', 'toggle') else 'hold'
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
        if action == 'delivery-status':
            return recovery.status(store, uid)
        if action == 'delivery-confirm':
            if not recovery.confirm_delivered(store, ledger, uid, req.get('request'), req.get('revision'), req.get('acknowledged')): raise Conflict()
            if bridge_broker is not None:
                if bridge_broker.release_quarantine_after_resolution(req.get('request')):
                    bridge_quarantine_state = None
            elif bridge_quarantine_state and bridge_quarantine_state[2] == req.get('request'):
                bridge_quarantine_state = None
            if uid == current: current = None
            return {}
        if action == 'delivery-discard':
            if not recovery.discard_local(store, ledger, uid, req.get('request'), req.get('revision'), req.get('current_revision'), req.get('acknowledged')): raise Conflict()
            if bridge_broker is not None:
                if bridge_broker.release_quarantine_after_resolution(req.get('request')):
                    bridge_quarantine_state = None
            elif bridge_quarantine_state and bridge_quarantine_state[2] == req.get('request'):
                bridge_quarantine_state = None
            if uid == current: current = None
            cleanup_pending=recovery.cleanup_discarded_files(store, profile)
            if diagnostic_last and diagnostic_last.get('id') == uid and not (diagnostic_folder/(uid+'.wav')).exists(): diagnostic_last = None
            return dict(cleanupPending=cleanup_pending)
        if action == 'list':
            return store.listing()
        if action == 'read':
            return dict(versions=store.read(uid))
        if action == 'edit':
            versions = store.read(uid)
            previous = versions[0]['body'] if versions else ''
            store.edit(uid, req['rev'], req['text'])
            added = lexicon.learn(previous, req['text'])
            if added:
                asr.set_bias(lexicon.context())
            return dict(added=added, terms=lexicon.list())
        elif action == 'delete':
            if not recovery.delete_record(store,uid):raise Conflict()
            if uid == current: current=None
            return dict(cleanupPending=recovery.cleanup_discarded_files(store,profile))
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
        elif action == 'synthetic-held':
            syn_text = str(req.get('text', ''))
            if not syn_text.startswith('Nova synthetic'):
                raise ValueError('Synthetic test text must start with Nova synthetic')
            uid = store.new()
            store.queue(uid)
            gen = store.claim(uid)
            store.commit(uid, gen, syn_text, 10)
            return dict(id=uid)
        else:
            raise ValueError()
        if uid and uid == current and action in ('ack', 'delete'):
            current = None
        return {}
    if cmd in ('receipt:ready', 'receipt:held'):
        (root / 'work' / 'demo-status.log').write_text(cmd)
        return {}
    if cmd == 'taglish-offer' or cmd.startswith('taglish-offer:'):
        from taglish_engine import offer
        offered = cmd.split(':', 1)[1] if ':' in cmd else 'taglish'
        if offered not in WHISPER_MODELS:
            raise ValueError()
        return offer(offered)
    if cmd == 'speech-model':
        from taglish_engine import weight_path as whisper_path
        name = speech_model()
        return dict(model=name, label=MODEL_LABELS[name], available={k: whisper_path(k).is_file() for k in WHISPER_MODELS})
    if cmd == 'speech-download' or cmd.startswith('speech-download:'):
        if stream:
            raise Conflict()
        from taglish_engine import download
        offered = cmd.split(':', 1)[1] if ':' in cmd else 'taglish'
        if offered not in WHISPER_MODELS:
            raise ValueError()
        return download(offered)
    if cmd == 'speech-download-status':
        from taglish_engine import download_state
        return download_state()
    if cmd.startswith('speech-model:'):
        if stream:
            raise Conflict()
        chosen_name = cmd.split(':', 1)[1]
        if chosen_name in WHISPER_MODELS:
            from taglish_engine import prepare, select as select_whisper
            select_whisper(chosen_name)
            prepare()
        elif chosen_name == 'tinyasr':
            from taglish_engine import close
            close()
        else:
            raise ValueError()
        return set_speech_model(chosen_name)
    if cmd == 'settings':
        return keys.configure()
    if cmd.startswith('save:'):
        return keys.configure(json.loads(cmd[5:]))
    if cmd in ('poll', 'draft-poll'):
        time.sleep(.001)
        if stream:
            lastHeartbeat = time.monotonic()
            try:
                lost = not stream.active or time.monotonic() - lastFrame > 2.5
            except Exception:
                lost = True
            if lost or write_error:
                interrupt('Mic interrupted · Audio may be incomplete')
                return dict(event='lost', reason=reconcile_interrupt())
        keys.talk_mode = 'double' if controls.options['mode'] in ('double', 'toggle') else 'hold'
        r = keys.poll(cmd == 'draft-poll', False, keys.talk_mode == 'double') if keys.binding or keys.paused or keys.tracking else dict(event='unbound')
        if r.get('event') == 'lost':
            if stream:
                interrupt('Shortcut interrupted · Audio may be incomplete')
                r['reason'] = reconcile_interrupt()
            _cancel_bridge_target()
            keys.flush()
        elif r.get('event') == 'cancel':
            _cancel_bridge_target()
        elif r.get('event') in ('press', 'double') and not r.get('external') and not keys.tracking and not stream and cmd != 'draft-poll':
            ut = capture_universal()
            if ut is not None:
                universal_target = ut
                universal_target_record = None
                r['external'] = True
            elif _try_capture_bridge_target() is not None:
                r['external'] = True
        if stream:
            r['live'] = flush_live()
        r['level'] = peak if stream else 0
        if not stream:
            if ctypes.windll.user32.GetAsyncKeyState(27) & 32768:
                wake_mgr.cancel_active()
            _drain_pending_wake_captures()
        scheduler.tick(recording=bool(stream),event=r.get('event') in ('press','release','cancel','lost'))
        return r
    if cmd == 'defer':
        current = None
        return {}
    if cmd == 'reset':
        if stream or out:raise Conflict()
        _cancel_bridge_target()
        keys.tracking = False
        keys.close()
        keys.flush()
        wake_mgr.resume()
        return {}
    if cmd.startswith('bridge:'):
        if stream:
            raise Conflict()
        req = json.loads(cmd[7:])
        op = req.get('op')
        if op == 'status':
            return dict(
                enabled=bridge_server is not None,
                connected=bool(bridge_server and bridge_server.is_connected()),
                browser=(bridge_server.connection_info or {}).get('browser_exe') if bridge_server and bridge_server.is_connected() else None,
                browsers=bridge_server.connected_browsers() if bridge_server else [],
                quarantined=bool(bridge_broker and bridge_broker.is_quarantined),
                origins=sorted(bridge_allowed_origins),
                hasTarget=bridge_target is not None,
            )
        if op == 'enable':
            origins = set(req.get('origins') or DEFAULT_BRIDGE_ORIGINS)
            host_exe = Path(req.get('host_exe') or (Path(__file__).resolve().parent.parent / 'bridge' / 'native-host' / 'target' / 'release' / 'nova-native-host.exe'))
            ext_id = str(req.get('extension_id') or PINNED_EXTENSION_ID)
            if BridgePipeServer is None:
                return dict(enabled=False, reason='bridge_unavailable')
            if bridge_server is None:
                env_session = os.environ.get('NOVA_BRIDGE_PROFILE_DIR')
                if env_session:
                    session_dir = Path(env_session)
                else:
                    local_app = os.environ.get('LOCALAPPDATA')
                    session_dir = (Path(local_app) / 'NovaCrossAppBridge' / 'profile') if local_app else profile
                session_dir.mkdir(parents=True, exist_ok=True)
                recovery.ensure_plain_directory(session_dir)
                candidate = BridgePipeServer(
                    profile_dir=profile,
                    allowed_host_exe=host_exe,
                    pinned_extension_id=ext_id,
                    allow_test_browser=bool(req.get('allow_test_browser', False)),
                    server_exe_pin=Path(sys.executable),
                    session_dir=session_dir,
                )
                try:
                    candidate.start()
                except BaseException:
                    try:
                        candidate.close()
                    except Exception:
                        pass
                    raise
                bridge_server = candidate
            bridge_allowed_origins.clear()
            bridge_allowed_origins.update(origins)
            if bridge_broker is None:
                bridge_broker = BridgeBroker(ledger, store, bridge_server, allowed_origins=bridge_allowed_origins)
                if bridge_quarantine_state is not None:
                    bridge_broker._quarantined_connection, bridge_broker._quarantined_ticket, bridge_broker._quarantined_request_id = bridge_quarantine_state
            else:
                bridge_broker.set_allowed_origins(bridge_allowed_origins)
            return dict(enabled=True, pipe=bridge_server.pipe_name, sessionDir=str(bridge_server.session_dir), origins=sorted(bridge_allowed_origins))
        if op == 'revoke-origin':
            origin = str(req.get('origin', ''))
            bridge_allowed_origins.discard(origin)
            if bridge_broker:
                bridge_broker.revoke_origin(origin)
            if bridge_target and bridge_target.origin == origin:
                _cancel_bridge_target()
            return dict(origins=sorted(bridge_allowed_origins))
        if op == 'disable':
            _cancel_bridge_target()
            if bridge_broker is not None and bridge_broker.is_quarantined:
                bridge_quarantine_state = (
                    bridge_broker._quarantined_connection,
                    bridge_broker._quarantined_ticket,
                    bridge_broker._quarantined_request_id,
                )
            if bridge_server:
                bridge_server.close()
                bridge_server = None
            bridge_broker = None
            return dict(enabled=False)
        if op == 'resolve-quarantine':
            req_id = str(req.get('request_id', ''))
            ok = bool(bridge_broker and bridge_broker.release_quarantine_after_resolution(req_id))
            if ok:
                bridge_quarantine_state = None
            return dict(released=ok)
        if op == 'capture':
            if not bridge_server or not bridge_server.is_connected() or not bridge_broker:
                return dict(result='blocked', reason='bridge_not_connected')
            sess = bridge_server._pick_session(None)
            if sess is None or sess.closed:
                return dict(result='blocked', reason='bridge_not_connected')
            cid = sess.connection_info['connection_id']
            res = bridge_server.rpc('capture', {'frame_id': int(req.get('frame_id', 0))}, timeout=2.0, connection_id=cid)
            if res.get('result') != 'captured':
                return res
            live_sess = bridge_server._sessions.get(cid)
            if live_sess is None or live_sess.closed:
                return dict(result='blocked', reason='bridge_disconnected_during_capture')
            t = res['target']
            conn = live_sess.connection_info
            bridge_target = BridgeTarget(
                connection_id=conn['connection_id'],
                extension_id=conn.get('extension_id', ''),
                origin=t['origin'],
                app_policy=t['app_policy'],
                tab_id=t['tab_id'],
                frame_id=t['frame_id'],
                document_id=t['document_id'],
                editor_fingerprint=t['editor_fingerprint'],
                recipient_hash=t['recipient_hash'],
                window_id=t['window_id'],
                generation=t['generation'],
                ticket=t['ticket'],
                deadline=time.time() + float(req.get('ttl', 30)),
            )
            bridge_target_record = None
            return dict(result='captured', app_policy=bridge_target.app_policy, origin=bridge_target.origin)
        if op == 'deliver':
            if not bridge_broker or not bridge_target:
                return dict(state='blocked', reason='no_bridge_target')
            uid = req['id']
            row = store.read(uid)
            text = row[-1]['body'] if row else ''
            tgt = bridge_target
            bridge_target = None
            bridge_target_record = None
            delivery_result = bridge_broker.deliver(tgt, uid, text)
            if bridge_broker.is_quarantined:
                bridge_quarantine_state = (
                    bridge_broker._quarantined_connection,
                    bridge_broker._quarantined_ticket,
                    bridge_broker._quarantined_request_id,
                )
            return delivery_result
        raise ValueError('unknown bridge op')
    if cmd == 'external':
        if universal_target is None and bridge_target is None and (not keys.dest or keys.capture() != keys.dest):
            raise RuntimeError()
        res = command('start')
        if universal_target is not None:
            universal_target_record = res.get('id')
        elif bridge_target is not None:
            bridge_target_record = res.get('id')
        return res
    if cmd == 'outside':
        keys.close()
        if universal_target is not None:
            ut = universal_target
            bound_record = universal_target_record
            universal_target = None
            universal_target_record = None
            result = command('finish')
            if not bound_record or result.get('id') != bound_record:
                result['delivery_state'] = 'blocked'
                result['delivery_reason'] = 'record_target_mismatch'
                return result
            t_deliv = time.monotonic()
            state, reason = deliver_universal(ledger, store, ut, result['id'], result['text'])
            ms_deliv = int((time.monotonic() - t_deliv) * 1000)
            try:
                with (profile / 'delivery-debug.jsonl').open('a', encoding='utf-8') as dbg:
                    dbg.write(json.dumps({
                        'ts': time.time(),
                        'exe': ut.exe_name,
                        'cls': ut.class_name,
                        'chars': len(result.get('text') or ''),
                        'state': state,
                        'reason': reason,
                        'ms': ms_deliv,
                    }) + '\n')
            except Exception:
                pass
            result['delivery_state'] = state
            result['delivery_reason'] = reason
            if state == 'delivered':
                result['delivered'] = True
                try:
                    store.note_usage(result.get('id'), ut.exe_name)
                except Exception:
                    pass
            return result
        if bridge_target is not None:
            tgt = bridge_target
            bound_record = bridge_target_record
            bridge_target = None
            bridge_target_record = None
            result = command('finish')
            if bound_record is not None and result.get('id') != bound_record:
                result['delivery_state'] = 'blocked'
                result['delivery_reason'] = 'record_target_mismatch'
                return result
            if bridge_broker is None:
                result['delivery_state'] = 'blocked'
                result['delivery_reason'] = 'bridge_disabled'
                return result
            final_tgt = dc_replace(tgt, deadline=min(tgt.deadline, time.time() + 5.0))
            delivery_result = bridge_broker.deliver(final_tgt, result['id'], result['text'])
            if bridge_broker.is_quarantined:
                bridge_quarantine_state = (
                    bridge_broker._quarantined_connection,
                    bridge_broker._quarantined_ticket,
                    bridge_broker._quarantined_request_id,
                )
            result['delivery_state'] = delivery_result.get('state', 'blocked')
            result['delivery_reason'] = delivery_result.get('reason', '')
            return result
        monitor = FocusMonitor(keys).start()
        try:
            result = command('finish')
            result['delivery_state'] = deliver_notepad(ledger, store, keys, keys.dest, result['id'], result['text'])
            return result
        finally:
            monitor.close()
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
        wake_mgr.suspend()
        keys.manual_start()
        diagnostic_take = None
        save_this_take, diagnostic_armed = diagnostic_armed, False
        if save_this_take: diagnostic_last = None
        import sounddevice as sd
        mic_fallback = False
        try:
            chosen = controls.selected()
        except OSError:
            # The saved input is unplugged. Fall back to the Windows default so a take can start.
            chosen = None
            mic_fallback = True
        current = store.new()
        if save_this_take: diagnostic_take = current
        write_error = False
        lastFrame = time.monotonic()
        lastHeartbeat = lastFrame
        peak = 0
        watch_cancel = threading.Event()
        clear_audio()
        _reset_feed()
        with ring_lock:
            preroll = bytes(ring)[-16000:]
            ring.clear()
        if preroll:
            audio_q.put(preroll)
        capturing = True
        try:
            asr.set_bias(lexicon.context())
            out = store.path(current).open('xb', buffering=0)
            stream = _acquire_mic(chosen, sd)
            if not _hot_mic() or not getattr(stream, 'active', False):
                stream.start()
            if speech_model() not in WHISPER_MODELS:
                asr.begin_live()
                flush_live()
            keys.tracking = True
            lastHeartbeat = time.monotonic()
            controls.sound(True)
            threading.Thread(target=monitor_capture, args=(watch_cancel,), daemon=True).start()
        except Exception:
            diagnostic_take = None
            _cancel_bridge_target()
            keys.flush()
            stop()
            if current and store.path(current).exists() and store.path(current).stat().st_size:
                store.fail_recording(current, 'Microphone start interrupted')
            else:
                store.delete(current)
                current = None
            wake_mgr.resume()
            raise
        return dict(recording=True, id=current, diagnostic=diagnostic_take == current, micFallback=mic_fallback)
    if cmd == 'finish':
        keys.tracking = False
        keys.close()
        keys.flush()
        try:
            capturing = False
            drain_audio()
            drain_audio()
            asr.end_live()
        finally:
            stop()
        controls.sound(False)
        try:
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
            # The live words are only the Scribe draft. The saved take is decoded again for the text that is inserted.
            return process_take(current)
        finally:
            wake_mgr.resume()
    if cmd == 'discard':
        diagnostic_take = None
        _cancel_bridge_target()
        keys.tracking = False
        keys.close()
        keys.flush()
        stop()
        controls.sound(False)
        if current:
            if not recovery.delete_record(store,current):raise Conflict()
            current = None
            recovery.cleanup_discarded_files(store,profile)
        wake_mgr.resume()
        return {}
    if cmd == 'dictionary':
        return dict(terms=lexicon.list())
    if cmd.startswith('dictionary-add:'):
        added = lexicon.add_manual(json.loads(cmd[len('dictionary-add:'):]).get('text', ''))
        asr.set_bias(lexicon.context())
        return dict(added=added, terms=lexicon.list())
    if cmd.startswith('dictionary-remove:'):
        lexicon.remove(json.loads(cmd[len('dictionary-remove:'):]).get('text', ''))
        asr.set_bias(lexicon.context())
        return dict(terms=lexicon.list())
    if cmd.startswith('dictionary-learn:'):
        req = json.loads(cmd[len('dictionary-learn:'):])
        added = lexicon.learn(req.get('original', ''), req.get('edited', ''))
        if added:
            asr.set_bias(lexicon.context())
        return dict(added=added, terms=lexicon.list())
    if cmd == 'seq':
        return dict(seq=ctypes.windll.user32.GetClipboardSequenceNumber())
    if cmd == 'update-check':
        return _update_check()
    raise ValueError()


if __name__ == '__main__':
    # The microphone opens when a take starts. Do not prime it at startup.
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
        if bridge_server:
            try: bridge_server.close()
            except Exception: pass
        keys.uninstall_hook()
        scheduler.close()
        asr.close()
        engine.close()
        stack.close()
        store.db.close()
        owner_fence.close()
        instance_gate.close()
