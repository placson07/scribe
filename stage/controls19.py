"""Local controls for the 1.5 Windows build. Recognizes 1.3/1.4/1.5 owned startup entries."""
import json, time, os, winreg, winsound, ctypes
from pathlib import Path
defaults = dict(device='', mode='hold', position=0, size=100, sounds=False, review=False, wake_enabled=False, wake_silence_sec=3)
options = dict(defaults)
run_key = r'Software\Microsoft\Windows\CurrentVersion\Run'
name = 'NovaDictation'


def init(root):
    global config, options
    config = root / 'controls.json'
    if config.exists():
        options = validate(json.loads(config.read_text('utf8')))


def validate(o):
    fields = {k: o.get(k, v) for k, v in defaults.items()}
    if any(type(v) != type(defaults[k]) for k, v in fields.items()):
        raise ValueError()
    if fields['mode'] not in ('hold', 'toggle', 'double') or fields['position'] not in (0, 1, 2) or fields['size'] not in (85, 100, 120) or len(fields['device']) > 512 or not (2 <= fields['wake_silence_sec'] <= 10):
        raise ValueError()
    return fields


def _startup_target():
    return '"' + os.environ['NOVA_EXE'] + '" --tray'


def _read_startup():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key) as reg:
            return winreg.QueryValueEx(reg, name)[0]
    except FileNotFoundError:
        return None


def _owned_startup(prior):
    exe = Path(os.environ['NOVA_EXE'])
    owned = {
        _startup_target(),
        chr(34) + str(exe.with_name('Nova-1.8.1.exe')) + chr(34) + ' --tray',
        chr(34) + str(exe.with_name('Nova-1.8.exe')) + chr(34) + ' --tray',
        chr(34) + str(exe.with_name('Nova-1.5.exe')) + chr(34) + ' --tray',
        '"' + str(exe.with_name('Nova-1.4.exe')) + '" --tray',
        '"' + str(exe.with_name('Nova-1.3.exe')) + '" --tray',
    }
    return prior in owned


def _write_startup(value):
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, run_key, 0, winreg.KEY_SET_VALUE) as reg:
        if value is None:
            try:
                winreg.DeleteValue(reg, name)
            except FileNotFoundError:
                pass
        else:
            winreg.SetValueEx(reg, name, 0, winreg.REG_SZ, value)


def autostart(enable=None):
    if os.environ.get('NOVA_TEST') or os.environ.get('NOVA_REPLAY') or not os.environ.get('NOVA_EXE'):
        return False
    prior = _read_startup()
    if enable is None:
        return _owned_startup(prior)
    if prior is not None and not _owned_startup(prior):
        if not enable:
            return False
        raise ValueError('Startup entry already exists')
    new = _startup_target() if enable else None
    if prior != new:
        _write_startup(new)
    return enable


def save(raw):
    global options
    merged = dict(raw)
    if 'wake_enabled' not in merged:
        merged['wake_enabled'] = options.get('wake_enabled', False)
    if 'wake_silence_sec' not in merged:
        merged['wake_silence_sec'] = options.get('wake_silence_sec', 3)
    fresh = validate(merged)
    enable = raw.get('startup', False)
    if type(enable) != bool:
        raise ValueError()
    tmp = config.with_suffix('.tmp')
    tmp.write_text(json.dumps(fresh), 'utf8')
    test = bool(os.environ.get('NOVA_TEST') or os.environ.get('NOVA_REPLAY') or not os.environ.get('NOVA_EXE'))
    previous = None if test else _read_startup()
    autostart(enable)
    try:
        os.replace(tmp, config)
    except Exception:
        if not test and _read_startup() != previous:
            _write_startup(previous)
        raise
    options = fresh


def devices(refresh=False):
    import sounddevice as sd
    if refresh:
        sd._terminate()
        sd._initialize()
    items = {}
    hosts = sd.query_hostapis()
    for i, d in enumerate(sd.query_devices()):
        api = hosts[d['hostapi']]['name']
        if not d['max_input_channels'] or api not in ('Windows DirectSound', 'MME'):
            continue
        if d['name'] in ('Microsoft Sound Mapper - Input', 'Primary Sound Capture Driver'):
            continue
        label = d['name'] + ' · ' + ('DirectSound' if api == 'Windows DirectSound' else 'MME')
        items[label] = i if label not in items else None
    return {k: i for k, i in items.items() if i is not None}


def get(refresh=False):
    try:
        available = list(devices(refresh))
    except Exception:
        available = []
    return dict(settings=options, devices=available, startup=autostart())


def selected():
    name = options['device']
    if not name:
        import sounddevice as sd
        return None
    value = devices(False).get(name)
    if value is None:
        raise OSError('Selected microphone unavailable')
    return value


def sound(start):
    if options['sounds']:
        try:
            winsound.PlaySound('SystemAsterisk' if start else 'SystemDefault', winsound.SND_ALIAS | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except RuntimeError:
            pass
