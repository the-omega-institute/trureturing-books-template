"""Read the Apple, Python, Git and Node installations used by the native book actions."""
from pathlib import Path
import ctypes
import ensurepip
import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import sysconfig
import time

out=Path(os.environ['RUNNER_TEMP'])/'macos-selected-inputs';out.mkdir()
cache={}
def digest(path):
    physical=path.resolve()
    if physical not in cache:
        with physical.open('rb') as data: cache[physical]=hashlib.file_digest(data,'sha256').hexdigest()
    return cache[physical]
def tree(root,exclusions):
    start=time.monotonic();h=hashlib.sha256();size=0;count=0
    for top,dirs,names in os.walk(root):
        dirs[:]=sorted(d for d in dirs if d not in exclusions)
        for n in sorted(names):
            p=Path(top)/n
            if not p.is_file() or n.endswith(('.pyc','.pyo')):continue
            rel=p.relative_to(root);h.update(os.fsencode(rel)+b'\0'+bytes.fromhex(digest(p)));size+=p.stat().st_size;count+=1
    return dict(path=str(root),sha256=h.hexdigest(),files=count,bytes=size,seconds=round(time.monotonic()-start,3))
def launch(argv):
    env={**os.environ,'DYLD_PRINT_LIBRARIES':'1'}
    proc=subprocess.run(argv,env=env,capture_output=True,text=True)
    (out/(Path(argv[0]).name+'.stderr')).write_text(proc.stderr)
    if proc.returncode: raise SystemExit(proc.stderr)
    paths=[]
    for line in proc.stderr.splitlines():
        m=re.match(r'dyld\[\d+\]:\s+<[^>]+>\s+(/.+)$',line)
        if m:paths.append(m[1])
    return list(dict.fromkeys(paths))
profiles={}
for name,argv in {'python3':['python3','-I','-S','-c','import ctypes,ssl,sqlite3,hashlib,lzma,bz2,readline,dbm.gnu,zlib,sys;print(sys.version)'], 'node':['node','-p','JSON.stringify(process.versions)'],'git':['git','--version']}.items():
    rows=launch(argv)
    profiles[name]={'program':str(Path(shutil.which(name)).resolve()),'dyld':rows,'standalone':{path:digest(Path(path)) for path in rows if Path(path).is_file()}}
root=Path(sysconfig.get_path('stdlib'))
dyld=ctypes.CDLL(None);uuid=(ctypes.c_ubyte*16)();fn=dyld._dyld_get_shared_cache_uuid;fn.argtypes=[ctypes.c_void_p];fn.restype=ctypes.c_bool
openssl=ssl.get_default_verify_paths()
details={'profiles':profiles,'darwin_shared_cache':bytes(uuid).hex() if fn(uuid) else None,'python':{'stdlib':tree(root,{'__pycache__','site-packages'}),'base_prefix':sys.base_prefix,'executable':str(Path(sys.executable).resolve()),'wheel_package':str(getattr(ensurepip,'_WHEEL_PKG_DIR',None)),'ensurepip_version':ensurepip.version()},'tls':{k:str(getattr(openssl,k)) for k in openssl._fields},'files':{}}
for p in [Path(sys.base_prefix)/'Python',Path('/System/Library/CoreServices/SystemVersion.plist'),Path(sys.executable),Path(shutil.which('node')),Path(shutil.which('git')),Path('/bin/bash'),Path('/bin/sh')]+[Path(str(s)) for s in [openssl.cafile,openssl.openssl_cafile] if s]:
    if p.is_file():details['files'][str(p)]={'sha256':digest(p),'resolved':str(p.resolve()),'size':p.stat().st_size}
for role in ('core','extra'):
    name='get_pip_wheel' if role=='core' else '_get_pip_whl_path_ctx'
    ctx=getattr(ensurepip,name,None)
    if ctx:
        try:
            with ctx() as wheel: details['python']['wheel']={'path':str(wheel),'sha256':digest(Path(wheel))}
        except Exception as exc:details['python'][name]=str(exc)
(out/'runtime.json').write_text(json.dumps(details,indent=2));print(json.dumps({k:(len(v['dyld']),len(v['standalone'])) for k,v in profiles.items()}));print(details['python']);print(details['darwin_shared_cache']);
