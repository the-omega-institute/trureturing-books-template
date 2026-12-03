from pathlib import Path
import json,os,subprocess,time
host=Path.cwd()
out=Path(os.environ['RUNNER_TEMP'])/'mac-python-runtime'
out.mkdir()
environment={**os.environ,'PATH':str(host/'.chrono-harness/bin')+':'+os.environ['PATH'],'SDKROOT':subprocess.check_output(['/usr/bin/xcrun','--no-cache','--sdk','macosx','--show-sdk-path'],text=True).strip()}
candidate=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
base='e5763c5da428138c8dfd83eba1500e35562ef2eb'
projects=json.loads(Path('.chrono-harness/projects.json').read_text())
actions={a['operation']:a for item in projects['projects']+projects['scripts'] for a in item.get('actions',{}).values()}
plans=json.loads(Path('.chrono-harness/FILEMAP.json').read_text())['execution_plans']
results={}
def run(label,cmd,env=environment):
    start=time.monotonic()
    p=subprocess.run(cmd,env=env,capture_output=True)
    (out/(label+'.stderr')).write_bytes(p.stderr)
    (out/(label+'.stdout')).write_bytes(p.stdout)
    results[label]={'exit':p.returncode,'seconds':round(time.monotonic()-start,3)}
    (out/'results.json').write_text(json.dumps({'candidate':candidate,'base':base,'operations':results},indent=2))
    print('::notice::'+label+' exit='+str(p.returncode)+' '+p.stderr.decode(errors='replace').strip()[-240:],flush=True)
    return p
all_ok=True
for test in ('copier-install','template-manifest','harness-projections','filemap-inventory'):
    for name in plans['test:'+test]['operations']:
        row=actions[name]
        argv=[row['tool'],*[s.replace('{base}',base).replace('{candidate}',candidate) for s in row['argv']]]
        if run(test+'--'+name,argv).returncode:
            all_ok=False
            break
cfg=Path('.chrono-harness/verification/macos-runtime.json')
original=cfg.read_bytes()
meta=json.loads(original)
selected='/bin/bash'
assert selected in meta['operations']['template-manifest']['files']
meta['files'][selected]='0'*64
try:
    cfg.write_text(json.dumps(meta))
    action=actions['inspect.installed-templates']
    argv=[action['tool'],*[s.replace('{base}',base).replace('{candidate}',candidate) for s in action['argv']]]
    p=run('changed-manifest-input',argv)
    if p.returncode==0 or ('template-manifest: '+selected+': expected SHA-256').encode() not in p.stderr:
        all_ok=False
finally:
    cfg.write_bytes(original)
action=actions['verify.copier-install']
p=run('caller-python-is-isolated',[action['tool'],*action['argv']],{**environment,'TBOOK_PYTHON':'/bin/false'})
if p.returncode:
    all_ok=False
raise SystemExit(0 if all_ok else 1)
