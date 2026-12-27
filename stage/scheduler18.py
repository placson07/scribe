"""One explicitly queued maintenance job. Foreground capture owns priority."""
import json, os, subprocess, sys, time
from pathlib import Path
import psutil
from engine14 import hardware
from calibration18 import atomic

class Scheduler:
    def __init__(self,profile,engine,clock=time.monotonic,hw=hardware,spawn=None):
        self.root=Path(profile);self.engine=engine;self.clock=clock;self.hw=hw
        self.path=self.root/'scheduler18.json';self.proc=None;self.spawn=spawn or self._spawn
        self.last=self.clock();self.checked=0;self.retry_after=0;self.policy='auto'
        self.job=None;self.reason='Ready'
        try:
            saved=json.loads(self.path.read_text('utf8'))
            if saved['policy'] in ('auto','warm','release'):self.policy=saved['policy']
            job=saved.get('job')
            if job and job.get('kind') in ('calibration','verify') and job.get('state') in ('queued','paused','running','done','failed','cancelled'):
                if job['kind']=='verify' and job.get('model') not in ('turbo','small','buzz'):raise ValueError()
                self.job=job
                if self.job['state']=='running':self.job['state']='paused';self.job['reason']='Interrupted by restart'
        except (OSError,ValueError,KeyError,TypeError):pass
    def save(self):atomic(self.path,dict(policy=self.policy,job=self.job))
    def _spawn(self,job):
        script='calibration18.py' if job['kind']=='calibration' else 'models18.py'
        args=[sys.executable,'-B',str(Path(__file__).with_name(script)),str(self.root)]
        if job['kind']=='verify':args.append(job['model'])
        return subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    def _stop(self):
        if not self.proc:return
        proc=self.proc
        if proc.poll() is None:
            children=[]
            try:children=psutil.Process(proc.pid).children(recursive=True)
            except psutil.Error:pass
            proc.kill()
            for child in reversed(children):
                try:child.kill()
                except psutil.Error:pass
            proc.wait(timeout=5)
            _,survivors=psutil.wait_procs(children,timeout=2)
            if survivors:raise RuntimeError('Background process did not stop')
        self.proc=None
    def settle(self):
        if self.proc and self.proc.poll() is not None:
            code=self.proc.poll();self.proc=None
            self.job['state']='done' if code==0 else 'paused' if code==3 else 'failed'
            self.job['reason']='Completed' if code==0 else 'Resource unavailable; saved checkpoint retained' if code==3 else 'Job stopped; review or retry'
            if code==3:self.retry_after=self.clock()+30
            self.save()
    def foreground(self):
        self.last=self.clock()
        self.settle()
        if self.proc:
            self._stop()
            self.job.update(state='paused',reason='Foreground dictation has priority')
            self.save()
    def queue(self,kind,model=None):
        self.settle()
        if self.job and self.job['state'] in ('queued','paused','running'):
            raise ValueError('Maintenance job already pending')
        if kind not in ('calibration','verify') or (kind=='verify' and model not in ('turbo','small','buzz')):raise ValueError()
        if kind=='calibration':
            for name in ('calibration18-checkpoint.json','calibration18-error.json'):
                (self.root/name).unlink(missing_ok=True)
        self.job=dict(kind=kind,model=model,state='queued',reason='Waiting for idle resources',requested=time.time())
        self.last=self.clock();self.save()
    def cancel(self):
        self.settle()
        if self.job and self.job['state'] in ('queued','paused','running'):
            self._stop();self.job.update(state='cancelled',reason='Cancelled by user');self.save()
    def set_policy(self,policy):
        if policy not in ('auto','warm','release'):raise ValueError()
        self.policy=policy;self.save()
    def progress(self):
        if not self.job or self.job['kind']!='calibration':return None
        try:
            data=json.loads((self.root/'calibration18-checkpoint.json').read_text('utf8'))
            return sum(len(v.get('runs',[])) for v in data.get('modes',{}).values())
        except (OSError,ValueError,TypeError):return 0
    def status(self):
        self.settle()
        return dict(policy=self.policy,job=self.job,completed_clips=self.progress(),reason=self.reason)
    def tick(self,recording=False,event=False):
        now=self.clock()
        if recording or event:
            self.foreground();return
        if now-self.checked<.5:return
        self.checked=now;self.settle()
        hw=self.hw();idle=now-self.last
        low=hw['available_mib']<1100
        timeout=30 if self.policy=='release' else (90 if hw['plugged'] is False else 300)
        if self.engine.active and (low or (self.policy!='warm' and idle>=timeout)):
            self.engine.close();self.engine.reason='Idle engine released; reloads on next dictation'
        if not self.job or self.job['state'] not in ('queued','paused','running'):
            self.reason='Engine kept warm' if self.engine.active else 'Engine idle';return
        if not self.proc and idle>=6 and self.engine.active and hw['plugged'] is not False:
            self.engine.close();self.engine.reason='Resources released for background maintenance'
            hw=self.hw()
        if hw['plugged'] is False or hw['available_mib']<(650 if self.proc else 1750) or (not self.proc and hw.get('cpu_percent',0)>=85):
            self._stop()
            reason='Waiting for AC power and available CPU/RAM'
            if self.job['state']!='paused' or self.job['reason']!=reason:
                self.job.update(state='paused',reason=reason);self.save()
            return
        if self.proc:return
        if idle<6 or now<self.retry_after:return
        self.engine.close()
        self.engine.reason='Resources released for background maintenance'
        try:self.proc=self.spawn(self.job)
        except OSError:
            self.job.update(state='failed',reason='Could not start local maintenance');self.save();return
        self.job.update(state='running',reason='Background job running; dictation can interrupt')
        self.save()
    def close(self):
        self.foreground()

