from pathlib import Path
p=Path('work/cross_app_stage/speech21.py')
s=p.read_text(encoding='utf-8-sig')
s=s.replace("root = Path(__file__).resolve().parents[1]", "root = Path(__file__).resolve().parents[2]")
start=s.index("profile = Path(os.environ['LOCALAPPDATA'])")
end=s.index("diagnostic_folder = profile",start)
s=s[:start]+'''# This staging worker cannot open the user's normal profile.
from delivery_ledger import Ledger, OwnerFence
from notepad_delivery import deliver as deliver_notepad
stage_profiles = (Path(__file__).resolve().parent / 'profiles').resolve()
profile_name = os.environ.get('NOVA_STAGE_PROFILE', '')
if not re.fullmatch(r'[a-zA-Z0-9_-]{1,60}', profile_name):
    raise RuntimeError('An isolated stage profile name is required')
profile = (stage_profiles / profile_name).resolve()
if profile.parent != stage_profiles:
    raise RuntimeError('Invalid stage profile')
profile.mkdir(parents=True, exist_ok=True)
owner_fence = OwnerFence(profile / 'delivery.lock')
try:
    store = Store(profile)
    ledger = Ledger(store.db, owner_fence)
    ledger.recover()
except BaseException:
    owner_fence.close()
    raise
''' + s[end:]
old="""            if keys.insert(keys.dest, result['text']):
                store.ack(result['id'])
                current = None
                result['delivered'] = True
            return result"""
new="""            result['delivery_state'] = deliver_notepad(ledger, store, keys, keys.dest, result['id'], result['text'])
            return result"""
assert old in s
s=s.replace(old,new)
s=s.replace("            command('diagnostic-delete:' + uid)\n            store.delete(uid)","            store.delete(uid)\n            command('diagnostic-delete:' + uid)")
s=s.replace("            command('diagnostic-delete:' + current)\n            store.delete(current)","            store.delete(current)\n            command('diagnostic-delete:' + current)")
s=s.replace('        stack.close()\n','        stack.close()\n        store.db.close()\n        owner_fence.close()\n')
p.write_text(s,encoding='utf-8')
