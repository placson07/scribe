"""Speech backend selection and supervised inference. Only Turbo is eligible for dictation."""
import base64, hashlib, json, os, platform, queue, subprocess, sys, threading, time
from pathlib import Path
import psutil

MIB=1024**2
GIB=1024**3
DIGEST='257aa7ec9121c22c167d5e2c49e3e76b4ba0e6e27ebc13074eba0a80f8190220'
CHOICES=('auto','gpu','cpu','battery')
FALLBACK={'runtime_failure','backend_mismatch','unavailable','child_crash','timeout'}
from engine14 import EngineError

class Child:
    def __init__(self):
        self.p=subprocess.Popen([sys.executable,'-B',str(Path(__file__).with_name('infer14.py'))],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            text=True,encoding='utf8',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.replies=queue.Queue()
        def read():
            try:
                for line in self.p.stdout:
                    try:self.replies.put(json.loads(line))
                    except (ValueError,TypeError):self.replies.put({'error':'runtime_failure'})
            finally:self.replies.put({'error':'child_crash'})
        threading.Thread(target=read,daemon=True).start()
    def call(self,req,timeout=45):
        if self.p.poll() is not None:raise EngineError('child_crash')
        def write():
            try:self.p.stdin.write(json.dumps(req)+'\n');self.p.stdin.flush()
            except (OSError,ValueError):self.replies.put({'error':'child_crash'})
        threading.Thread(target=write,daemon=True).start()
        try:reply=self.replies.get(timeout=timeout)
        except queue.Empty:self.close();raise EngineError('timeout')
        if not isinstance(reply,dict):raise EngineError('runtime_failure')
        if reply.get('error'):raise EngineError(reply['error'])
        return reply
    def close(self):
        if self.p.poll() is None:
            self.p.kill()
            try:self.p.wait(timeout=5)
            except subprocess.TimeoutExpired:pass
        for pipe in (self.p.stdin,self.p.stdout):
            try:pipe.close()
            except OSError:pass

def hardware():
    ram=psutil.virtual_memory()
    battery=psutil.sensors_battery()
    return dict(machine_key=hashlib.sha256(platform.node().encode('utf8')).hexdigest()[:16],cpu=psutil.cpu_count(logical=False) or max(1,(os.cpu_count() or 2)//2),
                logical=psutil.cpu_count() or 2,ram_mib=round(ram.total/MIB),
                available_mib=round(ram.available/MIB),cpu_percent=round(psutil.cpu_percent(interval=None)),
                plugged=battery.power_plugged if battery else None,
                battery=round(battery.percent) if battery else None)

def select(mode,hw,devices,blocked=False,active=None):
    """Return a route and a concise reason, or defer on insufficient resources."""
    available=hw['available_mib']
    active=active or {}
    if available<650:raise EngineError('low_memory')
    cpu_threads=max(1,min(4 if mode=='battery' or hw['plugged'] is False else 6,hw['cpu']-1))
    busy=hw.get('cpu_percent',0)>=80
    if mode=='auto' and busy and not active:cpu_threads=min(cpu_threads,4)
    cpu_ok=available>=1750 or active.get('backend')=='cpu'
    candidates=[d for d in devices if d['type']=='gpu' and d['kind']=='vulkan' and
                (d['free']>=2*GIB or (active.get('backend')=='gpu' and active.get('id')==d['id'] and d['free']>=512*MIB))]
    gpu=max(candidates,key=lambda d:d['free'],default=None)
    gpu_ok=gpu is not None and (available>=750 or active.get('backend')=='gpu') and not blocked
    if mode=='gpu':
        if not gpu_ok:raise EngineError('gpu_unavailable')
        return dict(backend='gpu',id=gpu['id'],name=gpu['name'],threads=cpu_threads,reason='Dedicated GPU selected manually')
    if mode in ('cpu','battery'):
        if not cpu_ok:raise EngineError('low_memory')
        return dict(backend='cpu',id=None,name='CPU',threads=cpu_threads,reason='Battery saver limits CPU threads' if mode=='battery' else 'CPU selected manually')
    if hw['plugged'] is False and hw['battery'] is not None and hw['battery']<=15 and cpu_ok:
        return dict(backend='cpu',id=None,name='CPU',threads=cpu_threads,reason='Low battery; CPU selected with fewer threads')
    if gpu_ok:
        return dict(backend='gpu',id=gpu['id'],name=gpu['name'],threads=cpu_threads,reason='Dedicated GPU has sufficient memory; CPU is under load' if busy else 'Dedicated GPU has sufficient available memory')
    if cpu_ok:
        return dict(backend='cpu',id=None,name='CPU',threads=cpu_threads,reason='GPU unavailable or constrained; same Turbo weights on CPU')
    raise EngineError('low_memory' if available<1750 else 'gpu_unavailable')

class Engine:
    def __init__(self,profile,child_factory=Child,hardware_fn=hardware):
        self.path=Path(profile)/'engine14.json'
        self.calibration_path=Path(profile)/'calibration14.json'
        self.factory=child_factory
        self.hardware_fn=hardware_fn
        self.mode='auto'
        if self.path.exists():
            try:
                mode=json.loads(self.path.read_text('utf8'))['mode']
                if mode in CHOICES:self.mode=mode
            except (OSError,ValueError,KeyError,TypeError):pass
        self.child=None
        self.active=None
        self.devices=[]
        self.blocked=False
        self.reason='Not prepared yet'
        self.error=None
    def close(self):
        if self.child:self.child.close()
        self.child=None;self.active=None
    def _child(self):
        if not self.child:self.child=self.factory()
        return self.child
    def _probe(self):
        self.devices=self._child().call({'op':'probe'},30)['devices']
    def _load(self,route):
        keys=('backend','id','threads')
        if self.active and all(self.active[k]==route[k] for k in keys if k!='id') and (route['backend']=='cpu' or self.active['id']==route['id']):
            self.reason=route['reason'];self.error=None
            return self.active
        self.close()
        reply=self._child().call({'op':'load','model':'turbo','backend':route['backend'],'id':route['id'],'threads':route['threads']},75)
        if reply.get('model')!='turbo' or reply.get('backend')!=route['backend'] or (route['backend']=='gpu' and reply.get('id')!=route['id']):
            self.close();raise EngineError('backend_mismatch')
        self.active=reply
        self.reason=route['reason'];self.error=None
        return reply
    def _fallback(self,hw,code):
        self.close();self.blocked=True
        route=select('auto',self.hardware_fn(),[],True)
        route['reason']='Automatic CPU fallback after GPU '+code.replace('_',' ')
        return self._load(route)
    def prepare(self):
        hw=self.hardware_fn()
        route=None
        try:
            if self.active and self.mode=='cpu':
                route=select(self.mode,hw,self.devices,self.blocked,self.active)
            else:
                if self.mode in ('auto','gpu') and not self.blocked:
                    try:self._probe()
                    except EngineError as exc:
                        if self.mode!='auto' or exc.code not in FALLBACK:raise
                        return self._fallback(self.hardware_fn(),exc.code)
                route=select(self.mode,hw,self.devices,self.blocked,self.active)
            if self.mode=='auto' and self.blocked and route['backend']=='cpu':route['reason']='CPU fallback active for this session · Recheck to retry GPU'
            calibration=self.read_calibration()
            if self.mode=='auto' and route['backend']=='gpu' and calibration and calibration.get('hardware',{}).get('plugged')==hw['plugged']:
                measured={r['mode']:r for r in calibration.get('results',[]) if 'edits' in r}
                cpu=measured.get('cpu');gpu=measured.get('gpu')
                if cpu and gpu and cpu['engine']['threads']==route['threads'] and gpu['engine']['id']==route['id']:
                    edits=lambda row:sum(sum(v) for v in row['edits'].values())
                    if edits(cpu)<=edits(gpu) and all(sum(cpu['edits'][g])<=sum(gpu['edits'][g]) for g in ('en','tl','mix')) and cpu['median_ms']<gpu['median_ms']*.85:
                        try:
                            route=select('cpu',hw,self.devices,False,self.active)
                            route['reason']='Local calibration found CPU equally accurate and faster'
                        except EngineError:pass
            try:return self._load(route)
            except EngineError as exc:
                if self.mode=='auto' and route['backend']=='gpu' and exc.code in FALLBACK:
                    return self._fallback(self.hardware_fn(),exc.code)
                raise
        except EngineError as exc:
            self.error=exc.code
            self.reason='Speech engine unavailable: '+exc.code.replace('_',' ')
            if exc.code in FALLBACK or exc.code in ('integrity','low_memory','gpu_unavailable'):self.close()
            raise
    def decode(self,data,prepared=False):
        # Validate locally before touching a backend, so bad audio never causes fallback.
        if len(data)<6400 or len(data)%2:raise ValueError('invalid audio')
        import array
        if max(map(abs,array.array('h',data)))<120:raise ValueError('no signal')
        if not prepared:self.prepare()
        elif not self.active:raise EngineError('unavailable')
        using=self.active['backend']
        req=dict(op='decode',pcm=base64.b64encode(data).decode('ascii'))
        timeout=max(45,min(480,30+int(len(data)/32000*4)))
        try:result=self._child().call(req,timeout)
        except EngineError as exc:
            if self.mode=='auto' and using=='gpu' and exc.code in FALLBACK:
                try:
                    self._fallback(self.hardware_fn(),exc.code)
                    result=self._child().call(req,timeout)
                except EngineError as fallback:
                    self.error=fallback.code
                    self.reason='CPU fallback could not complete: '+fallback.code.replace('_',' ')
                    self.close()
                    raise
            else:
                self.error=exc.code
                self.reason='Speech processing failed: '+exc.code.replace('_',' ')
                if exc.code in FALLBACK:self.close()
                raise
        actual=result.get('engine',{})
        if actual.get('model')!='turbo' or any(actual.get(k)!=self.active.get(k) for k in ('backend','id','threads')):
            self.close();self.error='backend_mismatch'
            self.reason='Speech processing failed: backend verification mismatch'
            raise EngineError('backend_mismatch')
        result['engine_reason']=self.reason
        return result
    def apply(self,mode):
        if mode not in CHOICES:raise ValueError()
        old=self.mode;old_blocked=self.blocked
        self.mode=mode;self.blocked=False
        # Save only after a usable backend was verified. Restore previous preference on failure.
        try:
            self.prepare()
            tmp=self.path.with_suffix('.tmp')
            tmp.write_text(json.dumps({'mode':mode}),'utf8');os.replace(tmp,self.path)
        except Exception:
            self.mode=old;self.blocked=old_blocked
            self.close()
            raise
    def recheck(self):
        self.blocked=False
        return self.prepare()
    def status(self):
        return dict(mode=self.mode,active=self.active,hardware=self.hardware_fn(),devices=self.devices,
                    reason=self.reason,engine_error=self.error,blocked=self.blocked,model='Whisper Turbo Q8_0',
                    calibration=self.read_calibration())
    def read_calibration(self):
        try:
            source=self.calibration_path if self.calibration_path.exists() else Path(__file__).with_name('calibration-seed14.json')
            data=json.loads(source.read_text('utf8'))
            if data.get('digest')!=DIGEST:return None
            h=self.hardware_fn();stored=data.get('hardware',{})
            if h.get('machine_key')!=stored.get('machine_key') or h['cpu']!=stored.get('cpu') or h['ram_mib']!=stored.get('ram_mib'):return None
            if source!=self.calibration_path:
                if not self.devices:return None
                ids={d['id'] for d in self.devices if d['type']=='gpu'}
                measured={r['engine']['id'] for r in data.get('results',[]) if r.get('mode')=='gpu' and r.get('engine')}
                if not measured or measured!=ids:return None
            return data
        except (OSError,ValueError,TypeError):return None
    def calibrate(self):
        self.close()
        results=[]
        hw=self.hardware_fn()
        try:
            try:self._probe()
            except EngineError:self.devices=[]
            devs=self.devices
            self.close()
            for mode in ('gpu','cpu'):
                try:
                    route=select(mode,self.hardware_fn(),devs,False)
                    loaded=self._load(route)
                    measured=self._child().call({'op':'benchmark','passes':2},360)
                    results.append(dict(mode=mode,load_ms=loaded['load_ms'],**measured))
                except EngineError as exc:results.append(dict(mode=mode,error=exc.code))
                finally:self.close()
        except EngineError as exc:results.append(dict(mode='gpu',error=exc.code))
        finally:self.close()
        report=dict(digest=DIGEST,runtime='transcribe.cpp 0.6.0',hardware=hw,results=results,utc=time.time())
        tmp=self.calibration_path.with_suffix('.tmp')
        tmp.write_text(json.dumps(report),'utf8');os.replace(tmp,self.calibration_path)
        try:self.prepare()
        except EngineError:pass
        return report

