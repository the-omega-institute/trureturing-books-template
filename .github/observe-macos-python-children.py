"""Measure interpreter and loaded library inputs for the actual projection subprocesses."""
from pathlib import Path
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys

root = Path.cwd()
out = Path(os.environ['RUNNER_TEMP']) / 'macos-selected-inputs'
out.mkdir()
hook = out / 'observer'
hook.mkdir()
(hook / 'macbookobserve.py').write_text('''import atexit, os, sys
reads = set()
commands = set()
def record(event,args):
    if event == 'open' and isinstance(args[0],str): reads.add(args[0])
    if event == 'subprocess.Popen': commands.add(str(args[0]))
sys.addaudithook(record)
@atexit.register
def report():
    destination = os.environ.get('BOOK_OBSERVATION')
    if not destination: return
    mods = [str(module.__file__) for module in tuple(sys.modules.values()) if getattr(module,'__file__',None)]
    opened = sorted(reads)
    import ctypes,json
    dyld = ctypes.CDLL(None)
    dyld._dyld_get_image_name.restype = ctypes.c_char_p
    libraries = [os.fsdecode(dyld._dyld_get_image_name(i)) for i in range(dyld._dyld_image_count())]
    with open(os.path.join(destination,str(os.getpid())+'.json'),'w') as result:
        json.dump(dict(executable=sys.executable,base_prefix=sys.base_prefix,prefix=sys.prefix,argv=sys.argv,modules=mods,reads=opened,commands=sorted(commands),libraries=libraries),result)
''')
venv = '.venv/bin/python'
site_dirs = [subprocess.check_output([venv,'-c','import site; print(site.getsitepackages()[0])'],text=True).strip(),
             subprocess.check_output(['python3','-c','import site; print(site.getusersitepackages())'],text=True).strip()]
for path in set(map(Path,site_dirs)):
    path.mkdir(parents=True,exist_ok=True)
    (path/'macbookobserve.pth').write_text(str(hook)+'\nimport macbookobserve\n')
projects = json.loads(Path('.chrono-harness/projects.json').read_text())
actions = {a['operation']:a for unit in projects['projects']+projects['scripts'] for a in unit.get('actions',{}).values()}
plans = json.loads(Path('.chrono-harness/FILEMAP.json').read_text())['execution_plans']
base = subprocess.check_output(['git','rev-parse','HEAD^'],text=True).strip()
head = subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
selected = {'template-inspect':['mise','run','harness-check','--base',base,'--head',head,'--book-action','inspect']}
for role in ('test:harness-projections','test:filemap-inventory','test:copier-install'):
    for op in plans[role]['operations']:
        a=actions[op];selected[op]=[a['tool'],*a['argv']]
status={}
for operation,argv in selected.items():
    dest=out/operation;dest.mkdir()
    result=subprocess.run(argv,env={**os.environ,'BOOK_OBSERVATION':str(dest)},capture_output=True)
    (out/(operation+'.stdout')).write_bytes(result.stdout)
    (out/(operation+'.stderr')).write_bytes(result.stderr)
    status[operation]=result.returncode
    print(operation,result.returncode,flush=True)
(out/'status.json').write_text(json.dumps(status))
files={}
for records in out.glob('*/*.json'):
    if records.parent==hook:continue
    receipt=json.loads(records.read_text())
    for raw in set(receipt['modules']+receipt['reads']+receipt['libraries']+[receipt['executable']]):
        path=Path(raw)
        if not path.is_absolute() or not path.is_file() or path.is_relative_to(out) or path.is_relative_to(root) or raw in files:continue
        with path.open('rb') as f: digest=hashlib.file_digest(f,'sha256').hexdigest()
        files[raw]=dict(sha256=digest,physical=str(path.resolve()),size=path.stat().st_size)
(out/'external-files.json').write_text(json.dumps(files))
print('External physical file count',len(files),flush=True)
sys.exit(int(any(status.values())))
