"""Verify the native Apple runtime before starting the selected publication operation."""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import runpy
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import venv

HERE = Path(__file__).resolve().parent


def digest(path: Path) -> str:
    with path.open('rb') as content:
        return hashlib.file_digest(content, 'sha256').hexdigest()


def stdlib_digest(root: Path) -> str:
    result = hashlib.sha256()
    for top, directories, names in os.walk(root):
        directories[:] = sorted(name for name in directories if name not in ('site-packages', '__pycache__'))
        for name in sorted(names):
            path = Path(top) / name
            if path.is_file() and not name.endswith(('.pyc', '.pyo')):
                result.update(os.fsencode(path.relative_to(root)) + b'\0')
                result.update(bytes.fromhex(digest(path)))
    return result.hexdigest()


def shared_cache() -> str:
    value = (ctypes.c_ubyte * 16)()
    get_uuid = ctypes.CDLL(None)._dyld_get_shared_cache_uuid
    get_uuid.argtypes = [ctypes.c_void_p]
    get_uuid.restype = ctypes.c_bool
    if not get_uuid(value):
        raise ValueError('Apple dyld did not report a loaded shared cache')
    return bytes(value).hex()


def verify(role: str, manifest: dict) -> None:
    selected = manifest['operations'][role]
    if shared_cache() != manifest['dyld_shared_cache']:
        raise ValueError('the loaded Apple dyld shared cache differs')
    for program in selected['programs']:
        actual = shutil.which(program)
        expected = manifest['programs'][program]
        if not actual or Path(actual).resolve() != Path(expected):
            raise ValueError(f'{program} resolves to {actual}, expected {expected}')
    for name in selected['files']:
        expected = manifest['files'][name]
        actual = digest(Path(name))
        if actual != expected:
            raise ValueError(f'{name}: expected SHA-256 {expected}, got {actual}')
    stdlib = manifest['stdlib']
    actual = stdlib_digest(Path(stdlib['path']))
    if actual != stdlib['sha256']:
        raise ValueError(f'{stdlib["path"]}: expected SHA-256 {stdlib["sha256"]}, got {actual}')


def run(role: str, command: list[str]) -> int:
    manifest = json.loads((HERE / 'macos-runtime.json').read_text())
    book = role in ('book', 'node-suite')
    verify('filemap-inventory' if book else role, manifest)
    book_runtime = runpy.run_path(str(HERE / 'macos-book-runtime.py')) if book else {}
    # The proof and template readers use only the registered standard library.
    # An empty virtual environment keeps caller-installed startup hooks out of them.
    with tempfile.TemporaryDirectory(prefix='tbook-python-') as tmp:
        venv.EnvBuilder(with_pip=False, symlinks=True).create(tmp)
        bin_dir = Path(tmp) / 'bin'
        env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ['PATH'],
                   TBOOK_PYTHON=str(bin_dir / 'python'), TBOOK_PROOF_PYTHON=str(bin_dir / 'python'),
                   PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1', PYTHONPYCACHEPREFIX='/dev/null',
                   PIP_CONFIG_FILE='/dev/null')
        for name in ('PYTHONHOME', 'PYTHONPATH', 'NODE_OPTIONS', 'NODE_PATH'):
            env.pop(name, None)
        if book:
            env['TBOOK_MACOS_REGISTERED'] = '1'
            env.pop('TBOOK_MACOS_VERIFIED_WHEELS', None)
            env.pop('PW_CHROMIUM_PATH', None)
            if role == 'node-suite':
                book_runtime['verify_selected'](python_tests=False, browser_tests=False, node_tests=True)
            else:
                python = book_runtime['selected_python'](Path('.venv/bin/python'), manifest['programs']['python3'])
                if python:
                    env['TBOOK_PYTHON'] = str(python)
                    env['TBOOK_MACOS_VERIFIED_WHEELS'] = '1'
        return subprocess.run(command, env=env).returncode


if __name__ == '__main__':
    if len(sys.argv) < 3:
        raise SystemExit('usage: macos-runtime.py OPERATION COMMAND [ARG ...]')
    try:
        sys.exit(run(sys.argv[1], sys.argv[2:]))
    except (KeyError, OSError, ValueError) as exc:
        raise SystemExit(f'{sys.argv[1]}: {exc}') from exc
