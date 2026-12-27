from pathlib import Path
p=Path('work/cross_app_stage/speech21.py');s=p.read_text(encoding='utf-8-sig')
s=s.replace('from instance_gate import InstanceGate','from instance_gate import InstanceGate\nimport recovery')
s=s.replace("        store.path(uid)  # Validate the opaque recording identifier.","        store.path(uid)  # Validate the opaque recording identifier.\n        state = recovery.status(store, uid).get('state')\n        if state in ('reserved', 'sending', 'uncertain'): raise Conflict()")
s=s.replace("        if action == 'list':", "        if action == 'delivery-status':\n            return recovery.status(store, uid)\n        if action == 'delivery-confirm':\n            if not recovery.confirm_delivered(store, ledger, uid, req.get('request'), req.get('revision'), req.get('acknowledged')): raise Conflict()\n            if uid == current: current = None\n            return {}\n        if action == 'list':")
p.write_text(s,encoding='utf-8')
