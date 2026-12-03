"""Measure the fixed book's local npm, wheel, browser and font installations."""
from pathlib import Path
import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import sysconfig
import time

out=Path(os.environ['RUNNER_TEMP'])/'macos-selected-inputs';out.mkdir(exist_ok=True)
def file_hash(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').digest()
def tree_digest(root,python=False):
    start=time.monotonic();data=hashlib.sha256();count=0;size=0
    for top,dirs,files in os.walk(root):
        dirs[:]=sorted(d for d in dirs if not(python and d=='__pycache__'))
        for name in sorted(files+[d for d in dirs if (Path(top)/d).is_symlink()]):
            path=Path(top)/name
            if python and (name.endswith(('.pyc','.pyo')) or name=='RECORD'):continue
            relative=os.fsencode(path.relative_to(root));data.update(relative+b'\0')
            if path.is_symlink():data.update(b'L'+os.fsencode(os.readlink(path))+b'\0')
            elif path.is_file():data.update(b'F'+file_hash(path));size+=path.stat().st_size
            else:raise ValueError(path)
            count+=1
    return dict(sha256=data.hexdigest(),files=count,bytes=size,seconds=round(time.monotonic()-start,3))
def available_fonts():
    cf=ctypes.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation');ct=ctypes.CDLL('/System/Library/Frameworks/CoreText.framework/CoreText');
    ct.CTFontManagerCopyAvailableFontURLs.restype=ctypes.c_void_p;cf.CFArrayGetCount.argtypes=[ctypes.c_void_p];cf.CFArrayGetCount.restype=ctypes.c_long;cf.CFArrayGetValueAtIndex.argtypes=[ctypes.c_void_p,ctypes.c_long];cf.CFArrayGetValueAtIndex.restype=ctypes.c_void_p;cf.CFURLGetFileSystemRepresentation.argtypes=[ctypes.c_void_p,ctypes.c_bool,ctypes.c_void_p,ctypes.c_long];cf.CFURLGetFileSystemRepresentation.restype=ctypes.c_bool;cf.CFRelease.argtypes=[ctypes.c_void_p];arr=ct.CTFontManagerCopyAvailableFontURLs();paths=set()
    try:
        for i in range(cf.CFArrayGetCount(arr)):
            buf=ctypes.create_string_buffer(4096);url=cf.CFArrayGetValueAtIndex(arr,i)
            if not cf.CFURLGetFileSystemRepresentation(url,True,buf,len(buf)):raise ValueError('unavailable font URL')
            paths.add(Path(os.fsdecode(buf.value)))
    finally:cf.CFRelease(arr)
    return sorted(paths)
book=Path.cwd();modules=book/'node_modules';site=Path(sysconfig.get_path('purelib'));browser=Path(os.environ.get('PLAYWRIGHT_BROWSERS_PATH') or Path.home()/'Library/Caches/ms-playwright');recipe={};sizes={};start=time.monotonic();paths=available_fonts();fonts={str(path):file_hash(path).hex() for path in paths};sizes['fonts']=dict(files=len(paths),bytes=sum(p.stat().st_size for p in paths),seconds=round(time.monotonic()-start,3));
for key,path,python in [('npm',modules,False),('python',site,True),('book_fonts',book/'.cache/fonts',False)]:
    if path.is_dir():item=tree_digest(path,python);recipe[key]=item['sha256'];sizes[key]=item
browser_groups={}
for path in sorted(browser.iterdir()):
    if path.is_dir() and path.name.startswith(('chromium-','chromium_headless_shell-','ffmpeg-')):
        item=tree_digest(path);browser_groups[path.name]=item['sha256'];sizes[path.name]=item
recipe['browsers']=browser_groups;recipe['fonts']=fonts
programs={}
for name in ['git','node','npm','java','tectonic','mdbook','ffmpeg','ffprobe','pandoc','typst','fc-list','fc-match','bash','sh']:
    path=shutil.which(name);programs[name]={'path':path,'real':str(Path(path).resolve()),'sha256':file_hash(Path(path)).hex()} if path else None
(out/'book-runtime.json').write_text(json.dumps({'recipe':recipe,'sizes':sizes,'programs':programs},indent=2));print(json.dumps(sizes,indent=2));
