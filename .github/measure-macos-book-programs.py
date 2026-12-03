from pathlib import Path
import hashlib,json,os,re,shutil,subprocess,time
out=Path(os.environ['RUNNER_TEMP'])/'macos-selected-inputs';out.mkdir(exist_ok=True)
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def tree(root):
    h=hashlib.sha256();count=0;size=0;start=time.monotonic()
    for top,dirs,files in os.walk(root):
        dirs.sort()
        for name in sorted(files+[d for d in dirs if (Path(top)/d).is_symlink()]):
            p=Path(top)/name;h.update(os.fsencode(p.relative_to(root))+b'\0')
            if p.is_symlink():h.update(b'L'+os.fsencode(os.readlink(p))+b'\0')
            elif p.is_file():h.update(b'F'+bytes.fromhex(digest(p)));size+=p.stat().st_size
            else:raise ValueError(p)
            count+=1
    return dict(sha256=h.hexdigest(),files=count,size=size,seconds=round(time.monotonic()-start,3))
result={'programs':{},'files':{},'trees':{}};shared={}
for name,argv in [('java',['-XshowSettings:properties','-version']),('fc-list',['--version']),('fc-match',['sans']),('npm',['--version']),('ffmpeg',['-version']),('ffprobe',['-version']),('mdbook',['--version']),('pandoc',['--version']),('typst',['--version']),('tectonic',['--version'])]:
    program=shutil.which(name);result['programs'][name]=str(Path(program).resolve()) if program else None
    if not program:continue
    p=subprocess.run([program,*argv],env={**os.environ,'DYLD_PRINT_LIBRARIES':'1'},capture_output=True,text=True);(out/(name+'.stderr')).write_text(p.stderr);files={}
    for line in p.stderr.splitlines():
        match=re.match(r'dyld\[\d+\]:\s+<[^>]+>\s+(/.+)$',line)
        if match and Path(match[1]).is_file(): files[match[1]]=digest(Path(match[1]))
    files[program]=digest(Path(program));result['files'][name]=files
    if name=='java':
        home=Path(re.search(r'\n\s*java.home = ([^\n]+)',p.stderr).group(1));result['java_home']=str(home)
        for folder in ('bin','conf','lib'):
            root=home/folder;result['trees']['java-'+folder]=dict(path=str(root),**tree(root))
    if name=='npm':
        root=Path(program).resolve().parents[1];result['trees']['npm-client']=dict(path=str(root),**tree(root))
for folder in ('/opt/homebrew/etc/fonts','/opt/homebrew/etc/openssl@4/certs'):
    if Path(folder).is_dir():result['trees'][folder]=dict(path=folder,**tree(Path(folder)))
(out/'programs.json').write_text(json.dumps(result,indent=2));print(json.dumps(result['programs']));print(result['trees'])
