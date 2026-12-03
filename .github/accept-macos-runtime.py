from pathlib import Path
import json,os,subprocess,sys,time
root=Path.cwd();out=Path(os.environ['RUNNER_TEMP'])/'macos-selected-inputs';out.mkdir();
d=json.loads(Path('.chrono-harness/projects.json').read_text());ops={a['operation']:a for project in d['projects']+d['scripts'] for a in project['actions'].values()};plans=json.loads(Path('.chrono-harness/FILEMAP.json').read_text())['execution_plans'];head=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip();base=subprocess.check_output(['git','rev-parse','HEAD^'],text=True).strip();status={}
def run(name,argv):
    start=time.monotonic();p=subprocess.run(argv,capture_output=True);(out/(name+'.stdout')).write_bytes(p.stdout);(out/(name+'.stderr')).write_bytes(p.stderr);status[name]=dict(code=p.returncode,seconds=round(time.monotonic()-start,3));print(name,status[name],p.stderr[-350:].decode(errors='replace'),flush=True);return p
for op in dict.fromkeys(operation for t in ('test:harness-projections','test:filemap-inventory','test:copier-install') for operation in plans[t]['operations']):
    a=ops[op];run(op,[a['tool'],*a['argv']]);
run('template-manifest',['mise','run','harness-check','--base',base,'--head',head,'--book-action','inspect']);
# The same product command and files are retained while one expected digest differs.
p=Path('.chrono-harness/verification/macos-runtime.json');saved=p.read_bytes();manifest=json.loads(saved);file=manifest['programs']['git'];manifest['files'][file]='0'*64;p.write_text(json.dumps(manifest));
try:
    negative=run('changed-git',['mise','run','harness-check','--base',base,'--head',head,'--book-action','inspect']);
finally:p.write_bytes(saved)
(out/'status.json').write_text(json.dumps(status));success=all(v['code']==0 for k,v in status.items() if k!='changed-git');sys.exit(int(not (success and negative.returncode and str(file).encode() in negative.stderr)))
