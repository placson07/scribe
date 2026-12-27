from pathlib import Path
p=Path('work/cross_app_stage/speech21.py')
s=p.read_text(encoding='utf-8-sig')
s=s.replace('from notepad_delivery import deliver as deliver_notepad','from notepad_delivery import deliver as deliver_notepad\nfrom instance_gate import InstanceGate')
s=s.replace("owner_fence = OwnerFence(profile / 'delivery.lock')", "instance_gate = InstanceGate()\ntry:\n    owner_fence = OwnerFence(profile / 'delivery.lock')\nexcept BaseException:\n    instance_gate.close()\n    raise")
s=s.replace('    owner_fence.close()\n    raise\ndiagnostic_folder', '    owner_fence.close()\n    instance_gate.close()\n    raise\ndiagnostic_folder')
s=s.replace('        owner_fence.close()\n', '        owner_fence.close()\n        instance_gate.close()\n')
p.write_text(s,encoding='utf-8')
