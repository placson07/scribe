from pathlib import Path
p=Path('work/cross_app_stage/speech21.py');s=p.read_text(encoding='utf-8-sig');s=s.replace('from instance_gate import InstanceGate\n','from instance_gate import InstanceGate\nfrom focus_monitor import FocusMonitor\n')
a=s.index('        done = threading.Event()\n        monitor_lock = threading.Lock()',s.index("    if cmd == 'outside':"));b=s.index('        try:\n            result = command',a)
s=s[:a]+"        monitor = FocusMonitor(keys).start()\n"+s[b:]
s=s.replace('''        finally:
            with monitor_lock:
                done.set()
                keys.dest = None
    if cmd == 'status':''','''        finally:
            monitor.close()
    if cmd == 'status':''')
p.write_text(s,encoding='utf-8')
