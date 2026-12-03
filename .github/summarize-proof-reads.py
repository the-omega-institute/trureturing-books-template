"""Record successful reads of installed software and retain unclassified locations."""
import hashlib
import json
import os
from pathlib import Path
import re

base = Path(os.environ['RUNNER_TEMP']) / 'proof-environment'
workspace = Path.cwd()
home = Path.home()
software_dirs = [Path('/usr'), Path('/lib'), Path('/lib64'), Path('/bin'), Path('/opt/hostedtoolcache'),
                 home / '.rustup', home / '.cargo/bin', home / '.local/share/mise/installs']
configuration = {Path(p) for p in ['/etc/ld.so.cache', '/etc/locale.alias', '/etc/mime.types',
                                   '/etc/debian_version', '/etc/gitconfig', '/etc/ssl/openssl.cnf',
                                   '/etc/python3.12/sitecustomize.py', '/etc/ssl/certs/ca-certificates.crt', '/etc/gai.conf', '/etc/nsswitch.conf']}
cache = {}
for file in sorted(base.glob('*.strace')):
    paths = set()
    pending = {}
    for line in file.read_text(errors='replace').splitlines():
        pid, _, call = line.partition(' ')
        if '<unfinished ...>' in call:
            pending[pid] = call.split('<unfinished ...>')[0]
            continue
        resumed = re.search(r'<\.\.\. \w+ resumed>', call)
        if resumed and pid in pending:
            line = pending.pop(pid) + call[resumed.end():]
        match = re.search(r'= [0-9]+<(/[^>]+)>', line)
        if match and not any(flag in line for flag in ('O_WRONLY', 'O_RDWR', 'O_DIRECTORY')):
            paths.add(Path(match[1]))
        match = re.search(r'execve\("(/[^"\n]+)".* = 0$', line)
        if match:
            paths.add(Path(match[1]))
    rows = {}
    unclassified = []
    for path in sorted(paths):
        if path.is_dir():
            continue
        if not any(path.is_relative_to(p) for p in software_dirs) and path not in configuration:
            unclassified.append(str(path))
            continue
        if not path.is_file():
            unclassified.append(str(path))
            continue
        resolved = path.resolve()
        if resolved not in cache:
            with resolved.open('rb') as opened:
                cache[resolved] = hashlib.file_digest(opened, 'sha256').hexdigest()
        rows[str(path)] = {'resolved': str(resolved), 'sha256': cache[resolved], 'bytes': resolved.stat().st_size}
    (base / (file.stem + '.identities.json')).write_text(json.dumps(rows, indent=2))
    (base / (file.stem + '.other.json')).write_text(json.dumps(unclassified, indent=2))
    print(file.stem, len(rows), 'software and configuration paths,', len(unclassified), 'other paths')
