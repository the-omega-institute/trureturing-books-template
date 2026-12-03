"""Record native compiler and Python files used by the isolated registered actions."""
import hashlib, json, os, shlex, shutil, subprocess, sys
from pathlib import Path

out = Path(os.environ["RUNNER_TEMP"]) / "macos-selected-inputs"
out.mkdir(exist_ok=True)
def identity(filename):
    p=Path(filename)
    with p.open('rb') as f: digest=hashlib.file_digest(f,'sha256').hexdigest()
    return dict(path=str(p),resolved=str(p.resolve()),length=p.stat().st_size,sha256=digest)
def read(argv):
    return subprocess.check_output(argv,text=True).strip()
sysroot=Path(read(['rustc','--print','sysroot']))
compiler=Path(read(['mise','which','verus'])).resolve()
bins={}
for filename in [sysroot/'bin/rustc',*sorted((sysroot/'lib').glob('librustc_driver-*.dylib')),
    compiler,compiler.with_name('rust_verify'),compiler.with_name('z3'),Path(read(['xcrun','--find','clang'])),Path(read(['xcrun','--find','ld'])),
    *map(Path,['/bin/sh','/bin/bash','/usr/bin/dirname','/usr/bin/mktemp','/bin/rm','/bin/mkdir','/usr/bin/readlink'])]:
    bins[str(filename)]=identity(filename)
    if filename in [compiler,compiler.with_name('rust_verify'),compiler.with_name('z3'),sysroot/'bin/rustc']:
        bins[str(filename)]['dylibs']=read(['otool','-L',str(filename)]).splitlines()[1:]
(out/'mac-executable-files.json').write_text(json.dumps({'sysroot':str(sysroot),'sdkroot':read(['xcrun','--show-sdk-path']),'files':bins},indent=2))
# Keep the declared project commands intact. This observational import hook records
# imported modules and reads from the actual Python interpreter and its children.
hook=out/'instrument';hook.mkdir()
(hook/'sitecustomize.py').write_text('''import atexit, json, os, sys
from pathlib import Path
records=set()
def observe(event,args):
    if event=="open" and isinstance(args[0],str):records.add(args[0])
sys.addaudithook(observe)
@atexit.register
def save():
    names=[str(getattr(m,"__file__","")) for m in tuple(sys.modules.values()) if getattr(m,"__file__",None)]
    out=Path(os.environ["BOOK_OBSERVATION"])
    (out/(str(os.getpid())+".json")).write_text(json.dumps(dict(executable=sys.executable,prefix=sys.prefix,base_prefix=sys.base_prefix,modules=names,opened=sorted(records))))
''')
candidate=read(['git','rev-parse','HEAD']);base=read(['git','rev-parse','HEAD^'])
selected=json.loads(Path('.chrono-harness/projects.json').read_text())
actions={a['operation']:a for entry in selected['projects']+selected['scripts'] for a in entry.get('actions',{}).values()}
plans=json.loads(Path('.chrono-harness/FILEMAP.json').read_text())['execution_plans']
status={}
def record(name,argv):
    dest=out/name;dest.mkdir()
    env={**os.environ,'BOOK_OBSERVATION':str(dest),'PYTHONPATH':str(hook),'PYTHONDONTWRITEBYTECODE':'1'}
    cp=subprocess.run(argv,env=env,capture_output=True)
    (out/(name+'.stdout')).write_bytes(cp.stdout);(out/(name+'.stderr')).write_bytes(cp.stderr)
    status[name]=cp.returncode;print(name,cp.returncode,flush=True)
    rows={}
    for receipt in dest.glob('*.json'):
        item=json.loads(receipt.read_text())
        for raw in set(item['modules']+item['opened']+[item['executable']]):
            path=Path(raw)
            if path.is_absolute() and path.is_file() and not str(path).startswith((str(out),os.getcwd())):
                if str(path) not in rows: rows[str(path)]=identity(path)
    (out/(name+'.files.json')).write_text(json.dumps(rows))
record('inspect',['mise','run','harness-check','--base',base,'--head',candidate,'--book-action','inspect'])
for key in ('test:harness-projections','test:filemap-inventory'):
    for op in plans[key]['operations']:
        a=actions[op];record(op,[a['tool'],*a['argv']])
(out/'status.json').write_text(json.dumps(status))
sys.exit(int(any(status.values())))
