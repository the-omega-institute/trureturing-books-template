from pathlib import Path
import hashlib,json,os,subprocess
root=Path.cwd()
out=Path(os.environ['RUNNER_TEMP'])/'mac-python-runtime'
out.mkdir(exist_ok=True)
state=Path('.chrono-harness/state/mac-assembly')
state.mkdir(parents=True)
env={**os.environ,'PATH':str(root/'.chrono-harness/bin')+':'+os.environ['PATH'],'SDKROOT':subprocess.check_output(['/usr/bin/xcrun','--no-cache','--sdk','macosx','--show-sdk-path'],text=True).strip()}
def git(*args):
    return subprocess.check_output(['git','-c','user.name=Fixture','-c','user.email=fixture@localhost',*args],text=True).strip()
def call(label,args):
    result=subprocess.run(['chrono-inputs',*map(str,args)],env=env,capture_output=True)
    (out/(label+'.stdout')).write_bytes(result.stdout)
    (out/(label+'.stderr')).write_bytes(result.stderr)
    print('::notice::'+label+' exit='+str(result.returncode)+' '+result.stderr.decode(errors='replace').strip()[-300:],flush=True)
    return result
def take(prefix,sha):
    outputs={}
    for unit in ['book','publication','setup']:
        path=state/(prefix+'-'+unit+'.json')
        r=call(prefix+'-'+unit,['capture','--host-root',root,'--config','.chrono-harness/config.json','--unit',unit,'--commit',sha,'--output',path])
        r.check_returncode()
        outputs[unit]=path
    return outputs
head=git('rev-parse','HEAD')
cfg=Path('.chrono-harness/config-macos-aarch64.json')
original=cfg.read_bytes()
first_parent='e5763c5da428138c8dfd83eba1500e35562ef2eb'
delta=call('selected-range-needs-unit-originals',['capture-delta','--host-root',root,'--config','.chrono-harness/config.json','--base',first_parent,'--candidate',head,'--commit',head,'--output',state/'delta.json'])
(out/'delta-result.json').write_text(json.dumps({'base':first_parent,'candidate':head,'exit':delta.returncode}))
base=take('base',head)
success=(delta.returncode==2 and b'selected tests require unit originals' in delta.stderr)
for mode,member in [('positive',''),('manifest','macos-publication-runtime')]:
    git('switch','--detach',head)
    if member:
        data=json.loads(original)
        row=next(v for v in data['environment']['inputs'] if v['id']==member)
        row['sha256']='0'*64
        cfg.write_text(json.dumps(data,indent=2)+'\n')
    else:
        cfg.write_bytes(original+b'\n')
    git('add',str(cfg))
    git('commit','-m','Select the observed macOS unit inputs for '+mode)
    end=git('rev-parse','HEAD')
    cand=take(mode,end)
    sources=[]
    for unit,path in cand.items():
        pair=state/(mode+'-'+unit+'.pair.json')
        call(mode+'-pair-'+unit,['pair','--host-root',root,'--base-snapshot',base[unit],'--candidate-snapshot',path,'--output',pair]).check_returncode()
        sources.append({'pair':{'path':str(pair),'sha256':hashlib.sha256(pair.read_bytes()).hexdigest()}})
    manifest=state/(mode+'-manifest.json')
    manifest.write_text(json.dumps({'schema':'chrono-input-composition/v1','sources':sources}))
    r=call(mode+'-compose',['compose','--host-root',root,'--config','.chrono-harness/config.json','--base',head,'--candidate',end,'--manifest',manifest,'--output',state/(mode+'-composed.json'),'--receipt',state/(mode+'-receipt.json')])
    ok=(r.returncode==0 if not member else r.returncode==2 and b'E_COMPOSE_INPUT' in r.stderr and member.encode() in r.stderr)
    (out/(mode+'-result.json')).write_text(json.dumps({'accepted':bool(ok),'exit':r.returncode,'base':head,'candidate':end,'member':member}))
    success &= ok
git('switch','--detach',head)
raise SystemExit(0 if success else 1)
