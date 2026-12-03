from pathlib import Path
import hashlib,json,os,subprocess,time
root=Path.cwd()
out=Path(os.environ['RUNNER_TEMP'])/'mac-python-runtime'
out.mkdir(exist_ok=True)
state=Path('.chrono-harness/state/mac-python-acceptance')
state.mkdir(parents=True)
env={**os.environ,'PATH':str(root/'.chrono-harness/bin')+':'+os.environ['PATH'],'SDKROOT':subprocess.check_output(['/usr/bin/xcrun','--no-cache','--sdk','macosx','--show-sdk-path'],text=True).strip()}
def git(*args):
    return subprocess.check_output(['git','-c','user.name=Fixture','-c','user.email=fixture@localhost',*args],text=True).strip()
head=git('rev-parse','HEAD')
profile=Path('.chrono-harness/config-macos-aarch64.json')
original=profile.read_text()
succeeded=True
for unit,member in [('setup','mac-python-venv-__init__-py'),('book','mac-python-pathlib-__init__-py')]:
    for mode in ['positive','changed']:
        git('switch','--detach',head)
        if mode=='changed':
            cfg=json.loads(original)
            row=next(i for i in cfg['environment']['inputs'] if i['id']==member)
            row['sha256']='0'*64
            profile.write_text(json.dumps(cfg,indent=2)+'\n')
            git('add',str(profile))
            git('commit','-m','Change one required Python input digest')
        rev=git('rev-parse','HEAD')
        target=state/(unit+'-'+mode+'.json')
        start=time.monotonic()
        if mode=='changed':
            args=['chrono-inputs','capture-delta','--host-root',str(root),'--config','.chrono-harness/config.json','--base',head,'--candidate',rev,'--commit',rev,'--output',str(target)]
        else:
            args=['chrono-inputs','capture','--host-root',str(root),'--config','.chrono-harness/config.json','--unit',unit,'--commit',rev,'--output',str(target)]
        p=subprocess.run(args,env=env,capture_output=True)
        label=unit+'-'+mode
        (out/(label+'.stderr')).write_bytes(p.stderr)
        (out/(label+'.stdout')).write_bytes(p.stdout)
        record={'sha':rev,'code':p.returncode,'seconds':round(time.monotonic()-start,2)}
        if target.is_file():
            data=json.loads(target.read_bytes())
            record.update(files=len(data['files']),member=data['files'].get(member),bytes=target.stat().st_size)
        (out/(label+'.json')).write_text(json.dumps(record))
        print(label,record,p.stderr[-260:],flush=True)
        if p.stderr: print('::notice::'+label+' '+p.stderr.decode(errors='replace').strip()[-350:],flush=True)
        ok = p.returncode==0 and record.get('member') if mode=='positive' else p.returncode!=0 and (member.encode() in p.stderr or row['location'].encode() in p.stderr)
        succeeded=bool(succeeded and ok)
git('switch','--detach',head)
raise SystemExit(0 if succeeded else 1)
