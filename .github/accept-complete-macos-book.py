from pathlib import Path
import json,os,subprocess,sys,time
root=Path.cwd();out=Path(os.environ['RUNNER_TEMP'])/'macos-selected-inputs';out.mkdir(exist_ok=True);status={};head=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip();base='74db45a5a6f9b2127c25ffea595deb0a4c67d224';env={**os.environ,'PATH':str(root/'.chrono-harness/bin')+':'+os.environ['PATH']};store=Path('.chrono-harness/state/mac-verification');store.mkdir(parents=True,exist_ok=True)
def run(name,argv):
    start=time.monotonic();p=subprocess.run(argv,capture_output=True,env=env);(out/(name+'.stdout')).write_bytes(p.stdout);(out/(name+'.stderr')).write_bytes(p.stderr);status[name]={'code':p.returncode,'seconds':round(time.monotonic()-start,3)};print(name,status[name],p.stderr[-380:].decode(errors='replace'),flush=True)
for unit in ('setup','book','publication'):
    run('capture-'+unit,['chrono-inputs','capture','--host-root',str(root),'--config','.chrono-harness/config.json','--unit',unit,'--commit',head,'--output',str(store/(unit+'.json'))]);
run('template-selection',['./tbook','test','--base',base,'--list']);run('template-book',['mise','run','harness-check','--base',base,'--head',head,'--book-action','test']);# Exercise the publishing selection using a changed historical EPUB regression at both endpoints.
path='tools/tests/test_export_layout.py'; old=subprocess.check_output(['git','log','-2','--format=%H','--',path],text=True).splitlines()[-1]
subprocess.run(['git','restore','--source',old,'--',path],check=True);subprocess.run(['git','add',path],check=True)
def fixture_commit(message):
    subprocess.run(['git','-c','user.name=Book fixture','-c','user.email=fixture@localhost','commit','-qm',message],check=True)
    return subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
prior=fixture_commit('Restore the previous EPUB layout test as an isolated baseline');subprocess.run(['git','restore','--source',head,'--',path],check=True);subprocess.run(['git','add',path],check=True);candidate=fixture_commit('Apply the current registered EPUB layout regression');run('export-selected',['./tbook','test','--base',prior,'--list']);run('export-book',['mise','run','harness-check','--base',prior,'--head',candidate,'--book-action','test']);
(out/'status.json').write_text(json.dumps(status));sys.exit(int(any(v['code'] for v in status.values())))
