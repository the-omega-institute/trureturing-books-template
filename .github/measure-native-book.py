"""Observe the external asset reads of one selected book command on a hosted macOS runner."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import threading

out = Path(os.environ['RUNNER_TEMP']) / 'macos-selected-inputs'
base, revision = sys.argv[1:]
targets = ('node', 'Python', 'python3', 'python3.15', 'headless_shell', 'chrome-headless-shell',
           'Google Chrome for Testing', 'Chromium', 'Chrome', 'pandoc', 'typst', 'java')
cmd = ['mise', 'run', 'harness-check', '--base', base, '--head', revision, '--book-action', 'test']
selection = subprocess.run(['./tbook', 'test', '--base', base, '--list'], check=True, capture_output=True)
(out/'selection.json').write_bytes(selection.stdout)
fonts = {}
assets = {}
traces = {}
# Restrict tracing to the book processes in this disposable hosted runner.
trace = subprocess.Popen(['sudo', '-n', '/usr/bin/fs_usage', '-w', '-f', 'filesys', *targets],
                         stdout=subprocess.PIPE, stderr=open(out/'trace.stderr','w'),
                         text=True, errors='replace', start_new_session=True)
def collect():
    for line in trace.stdout:
        if '[  2]' in line or '[ 13]' in line:
            continue
        matches = re.search(r'\s((?:/System/|/Library/|/Users/runner/|/opt/homebrew/)[^\n]+?)\s+(?:0\.\d+|\d+\.\d+)\s', line)
        if not matches:
            continue
        file = matches.group(1).strip()
        operation = line.split()[1]
        if operation not in ('open','open_nocancel','mmap','execve','posix_spawn','openat','openat_nocancel'):
            continue
        process = line.split()[-1]
        if not Path(file).is_file():
            continue
        if file.lower().endswith(('.otf','.ttf','.ttc','.woff','.woff2','.dfont')):
            fonts[file] = process
        if ('/ms-playwright/' in file or '/site-packages/' in file or '/node_modules/' in file
            or file.startswith('/opt/homebrew/Cellar/')) and not file.endswith(('.pyc','.log')):
            assets[file] = process
        if len(traces)<32:
            traces.setdefault((operation,process.split('.')[0]),line.strip())
reader = threading.Thread(target=collect)
reader.start()
try:
    with (out/'book.stdout').open('wb') as stdout, (out/'book.stderr').open('wb') as stderr:
        result = subprocess.run(cmd, stdout=stdout, stderr=stderr, env={**os.environ,'DEBUG':'pw:browser'})
finally:
    subprocess.run(['sudo','-n','/bin/kill','-INT','--','-'+str(trace.pid)], capture_output=True)
    try:
        trace.wait(timeout=8)
    except subprocess.TimeoutExpired:
        subprocess.run(['sudo','-n','/bin/kill','-TERM','--','-'+str(trace.pid)],capture_output=True)
        trace.wait(timeout=5)
    reader.join()
def manifest(items):
    records = {}
    for name, process in sorted(items.items()):
        p = Path(name)
        if p.is_file():
            with p.open('rb') as f:
                records[name]={'sha256':hashlib.file_digest(f,'sha256').hexdigest(),'process':process}
    return records
(out/'font-reads.json').write_text(json.dumps(manifest(fonts),indent=2))
(out/'asset-reads.json').write_text(json.dumps(manifest(assets),indent=2))
(out/'trace.samples').write_text('\n'.join(traces.values()))
(out/'identities-result.json').write_text(json.dumps({'base':base,'candidate':revision,'book_exit':result.returncode,'trace_exit':trace.returncode,'fonts':len(fonts),'assets':len(assets)}))
print((out/'identities-result.json').read_text())
sys.exit(result.returncode or (0 if assets else 1))
