import subprocess,sys,uuid
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from instance_gate import InstanceGate
name='Local\\NovaStageTest-'+uuid.uuid4().hex
p=Path(__file__).resolve().parent
code='import sys;sys.path.insert(0,sys.argv[1]);from instance_gate import InstanceGate;g=InstanceGate(sys.argv[2]);g.close()'
with_gate=InstanceGate(name)
try:
    result=subprocess.run([sys.executable,'-B','-c',code,str(p),name],capture_output=True)
    assert result.returncode != 0
finally: with_gate.close()
result=subprocess.run([sys.executable,'-B','-c',code,str(p),name],capture_output=True)
assert result.returncode == 0
print('PASS staged instance gate rejects another process and releases on close')
