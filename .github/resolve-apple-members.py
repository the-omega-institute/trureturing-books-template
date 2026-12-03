from pathlib import Path
import hashlib,json,os,subprocess
root=Path(os.environ['RUNNER_TEMP'])/'macos-selected-inputs';root.mkdir(exist_ok=True)
def item(p):
 with p.open('rb') as f: digest=hashlib.file_digest(f,'sha256').hexdigest()
 return {'location':str(p),'sha256':digest,'length':p.stat().st_size,'resolved':str(p.resolve())}
def links(input_path):
 p=Path('/'); edges=[]
 for part in input_path.parts[1:]:
  p=p/part
  while p.is_symlink():
   target=os.readlink(p);edges.append({'path':str(p),'target':target})
   p=p.parent/target
 assert p==input_path.resolve()
 return edges
paths=json.loads((Path(__file__).parent/'mac-input-observations.json').read_text())
rows=[]
for raw in paths:
 p=Path(raw);rows.append(dict(item(p),links=links(p)))
sysroot=Path(subprocess.check_output(['rustc','--print','sysroot'],text=True).strip())
other=[]
for p in [sysroot/'lib/libLLVM.dylib',*sorted((sysroot/'lib').glob('libLLVM-*.dylib'))]:
 if p.is_file():other.append(dict(item(p),links=links(p)))
(root/'member-level.json').write_text(json.dumps({'sdk':rows,'llvm':other},indent=2))
print('Apple inputs:',len(rows),'LLVM inputs:',len(other))
