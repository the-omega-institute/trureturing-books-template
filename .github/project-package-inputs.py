"""Identify Ubuntu source packages for the native executables and imported software."""
from collections import defaultdict
import importlib.util
from pathlib import Path
import hashlib
import json
import os

catalog = Path('/var/lib/dpkg/info')
operations = json.loads(Path('.github/native-software-paths.json').read_text())
lookup = {}
for manifest in catalog.glob('*.list'):
    package = manifest.name.removesuffix('.list')
    for item in manifest.read_text(errors='replace').splitlines():
        lookup[item] = package

def owning_package(path):
    names = [path, str(Path(path).resolve())]
    if path.endswith('.pyc'):
        names.append(importlib.util.source_from_cache(path))
    for name in tuple(names):
        if name.startswith(('/usr/bin/', '/usr/sbin/', '/usr/lib/')):
            names.append(name.removeprefix('/usr'))
    return next((lookup[name] for name in names if name in lookup), None)

out = Path(os.environ['RUNNER_TEMP']) / 'proof-environment'
out.mkdir(exist_ok=True)
by_group = {}
for group,paths in sorted(operations.items()):
    packages = defaultdict(list)
    for path in paths:
        packages[owning_package(path) or 'unowned'].append(path)
    by_group[group] = packages
    print(group, len(paths), len(packages), 'packages; unowned', packages.get('unowned',[]))
(out/'ubuntu-package-clusters.json').write_text(json.dumps(by_group,indent=2))
packages = sorted({p for group in by_group.values() for p in group if p!='unowned'})
records={}
for name in packages:
    src=catalog/(name+'.md5sums')
    if not src.exists(): continue
    records[name]={'manifest_sha256':hashlib.sha256(src.read_bytes()).hexdigest(),'members':len(src.read_text().splitlines())}
(out/'ubuntu-package-manifests.json').write_text(json.dumps(records,indent=2))
