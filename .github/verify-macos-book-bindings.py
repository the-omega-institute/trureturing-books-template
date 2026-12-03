from pathlib import Path
import hashlib,json,os,subprocess,sys,time
root=Path.cwd();out=Path(os.environ['RUNNER_TEMP'])/'macos-selected-inputs';out.mkdir(exist_ok=True)
def cmd(args,*,check=True,env=None):
 return subprocess.run(args,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,check=check)
def persist(name,p):
 (out/(name+'.stdout')).write_text(p.stdout[-500000:]);(out/(name+'.stderr')).write_text(p.stderr[-100000:]);print(name,p.returncode,p.stderr[-450:],flush=True)
head=cmd(['git','rev-parse','HEAD']).stdout.strip()
cfg='.chrono-harness/config-macos-aarch64.json';path=Path(cfg);original=path.read_bytes();config=json.loads(original)
actual=cmd(['/usr/bin/xcrun','--no-cache','--sdk','macosx','--show-sdk-path']);persist('selected-sdk',actual)
env={**os.environ,'PATH':str(root/'.chrono-harness/bin')+':'+os.environ['PATH']}
conf='.chrono-harness/config.json';unit='setup'
api=['chrono-inputs','capture','--host-root',str(root),'--config',conf,'--unit',unit]
def capture(label,sha):
 dest=f'.chrono-harness/state/mac-verification/{label}.json'
 t=time.monotonic()
 p=cmd([*api,'--commit',sha,'--output',dest],check=False,env=env)
 persist(label,p)
 res={'code':p.returncode,'duration_s':round(time.monotonic()-t,3),'commit':sha}
 if p.returncode==0:
  raw=Path(dest).read_bytes();snap=json.loads(raw)
  res['snapshot_sha256']=hashlib.sha256(raw).hexdigest();res['snapshot_keys']=list(snap)
  for key in ('files','inputs','tools','blobs'):
   if key in snap:res[key]=len(snap[key])
 (out/(label+'.result.json')).write_text(json.dumps(res))
 return p
positive=capture('capture-setup',head)
mutated=json.loads(original)
row=next(i for i in mutated['environment']['inputs'] if i['id']=='sdk-usr-lib-libsystem-tbd')
row['sha256']='0'*64
try:
 path.write_text(json.dumps(mutated,indent=2)+'\n')
 cmd(['git','-c','user.name=Fixture','-c','user.email=fixture@localhost','add',cfg])
 cmd(['git','-c','user.name=Fixture','-c','user.email=fixture@localhost','commit','-m','Isolate a corrupted Apple SDK hash'])
 changed=cmd(['git','rev-parse','HEAD']).stdout.strip()
 negative=capture('corrupt-sdk',changed)
finally:
 cmd(['git','switch','--detach',head])
status={}
projects=json.loads(Path('.chrono-harness/projects.json').read_text());actions={a['operation']:a for item in projects['projects']+projects['scripts'] for a in item.get('actions',{}).values()}
plans=json.loads(Path('.chrono-harness/FILEMAP.json').read_text())['execution_plans']
for op in dict.fromkeys(op for key in ['test:setup-proof','test:harness-projections','test:filemap-inventory','test:copier-install'] for op in plans[key]['operations']):
 a=actions[op];p=cmd([a['tool'],*a['argv']],check=False,env=env);persist(op,p);status[op]=p.returncode
(out/'operations.json').write_text(json.dumps(status))
if positive.returncode or not negative.returncode or any(status.values()):sys.exit(1)
