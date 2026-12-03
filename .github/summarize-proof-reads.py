from pathlib import Path
import re,os,hashlib,json
base=Path(os.environ["RUNNER_TEMP"])/"proof-environment"
base.mkdir(exist_ok=True)
def observe(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):
            h.update(block)
    return {"path":str(p),"resolved":str(p.resolve()),"sha256":h.hexdigest(),"bytes":p.stat().st_size}
for file in base.glob("*.strace"):
    rows={}
    for line in file.read_text(errors="replace").splitlines():
        values=[]
        if 'execve(' in line and ' = 0' in line:
            match=re.search(r'execve\("([^"]+)"',line)
            if match: values.append(match.group(1))
        match=re.search(r'= [0-9]+<(/[^>]+)>',line)
        if match: values.append(match.group(1))
        for val in values:
            path=Path(val)
            if not path.is_absolute() or not path.is_file():continue
            if val.startswith(('/usr/lib','/lib','/usr/bin','/bin/','/etc/ld.so','/opt/hostedtoolcache','/home/runner/.rustup/','/home/runner/.local/share/mise/installs/')):
                if val not in rows:
                    try: rows[val]=observe(path)
                    except OSError: pass
    (base/(file.stem+'.identities.json')).write_text(json.dumps(list(rows.values()),indent=2))
