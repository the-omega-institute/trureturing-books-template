from pathlib import Path
import json,os,subprocess,sys,time
root=Path.cwd();out=Path(os.environ['RUNNER_TEMP'])/'macos-selected-inputs';out.mkdir(exist_ok=True);status={};head=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip();base=subprocess.check_output(['git','rev-parse','HEAD^'],text=True).strip();env={**os.environ,'PATH':str(root/'.chrono-harness/bin')+':'+os.environ['PATH']};store=root/'.chrono-harness/state/mac-verification';store.mkdir(parents=True,exist_ok=True)
def run(name,argv):
    start=time.monotonic();p=subprocess.run(argv,capture_output=True,env=env);(out/(name+'.stdout')).write_bytes(p.stdout);(out/(name+'.stderr')).write_bytes(p.stderr);status[name]={'code':p.returncode,'seconds':round(time.monotonic()-start,3)};print(name,status[name],p.stderr[-380:].decode(errors='replace'),flush=True)
for unit in ('setup','book','publication'):
    run('capture-'+unit,['chrono-inputs','capture','--host-root',str(root),'--config','.chrono-harness/config.json','--unit',unit,'--commit',head,'--output',str(store/(unit+'.json'))]);
run('template-selection',['./tbook','test','--base',base,'--list']);run('template-book',['mise','run','harness-check','--base',base,'--head',head,'--book-action','test']);(out/'status.json').write_text(json.dumps(status));sys.exit(int(any(v['code'] for v in status.values())))
