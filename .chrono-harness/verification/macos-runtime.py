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
import sysconfig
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


def verify(role: str, manifest: dict) -> Path:
    # The registered executable is a member of a versioned Homebrew bottle.
    # Anchor the other bottle members to this interpreter's actual installation.
    interpreter = Path(sys.executable).resolve(strict=True)
    member = Path(manifest['programs']['python3'])
    if len(member.parts) < 4 or member.parts[0] != 'Cellar' or interpreter.parts[-len(member.parts):] != member.parts:
        raise ValueError(f'running Python {interpreter} is not the registered {member}')
    prefix = interpreter.parents[len(member.parts) - 1]
    selected = manifest['operations'][role]
    if shared_cache() != manifest['dyld_shared_cache']:
        raise ValueError('the loaded Apple dyld shared cache differs')
    for program in selected['programs']:
        actual = shutil.which(program)
        expected = prefix / manifest['programs'][program]
        if not actual or Path(actual).resolve() != expected:
            raise ValueError(f'{program} resolves to {actual}, expected {expected}')
    for name in selected['files']:
        expected = manifest['files'][name]
        path = prefix / name
        actual = digest(path)
        if actual != expected:
            raise ValueError(f'{path}: expected SHA-256 {expected}, got {actual}')
    stdlib = manifest['stdlib']
    path = Path(sysconfig.get_path('stdlib')).resolve(strict=True)
    if path != (prefix / stdlib['path']).resolve(strict=True):
        raise ValueError(f'{interpreter} selected a different standard library at {path}')
    actual = stdlib_digest(path)
    if actual != stdlib['sha256']:
        raise ValueError(f'{path}: expected SHA-256 {stdlib["sha256"]}, got {actual}')
    # These bottle builds also use absolute install names. Their build prefix
    # must lead to this same installation so dyld cannot load a second copy.
    framework = Path(sysconfig.get_config_var('PYTHONFRAMEWORKPREFIX') or '')
    install_roots = (Path(*member.parts[:3]) / 'Frameworks', Path('opt', member.parts[1], 'Frameworks'))
    for suffix in install_roots:
        if framework.is_absolute() and framework.parts[-len(suffix.parts):] == suffix.parts:
            build_prefix = framework.parents[len(suffix.parts) - 1]
            if build_prefix.resolve(strict=True) == prefix:
                break
    else:
        raise ValueError(f'{interpreter}: compiled framework at {framework} uses a different Homebrew installation')
    print(f'{role}: Python {interpreter}, standard library {path}', file=sys.stderr)
    return prefix


def run(role: str, command: list[str]) -> int:
    manifest = json.loads((HERE / 'macos-runtime.json').read_text())
    book = role in ('book', 'node-suite')
    prefix = verify('filemap-inventory' if book else role, manifest)
    book_runtime = runpy.run_path(str(HERE / 'macos-book-runtime.py')) if book else {}
    # The proof and template readers use only the registered standard library.
    # An empty virtual environment keeps caller-installed startup hooks out of them.
    with tempfile.TemporaryDirectory(prefix='tbook-python-') as tmp:
        venv.EnvBuilder(with_pip=False, symlinks=True).create(tmp)
        bin_dir = Path(tmp) / 'bin'
        env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ['PATH'],
                   TBOOK_PYTHON=str(bin_dir / 'python'),
                   PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1', PYTHONPYCACHEPREFIX='/dev/null',
                   PIP_CONFIG_FILE='/dev/null')
        for name in ('PYTHONHOME', 'PYTHONPATH', 'NODE_OPTIONS', 'NODE_PATH'):
            env.pop(name, None)
        if book:
            env['TBOOK_MACOS_RUNTIME_PREFIX'] = str(prefix)
            env.pop('TBOOK_MACOS_VERIFIED_WHEELS', None)
            if role == 'node-suite':
                book_runtime['verify_selected'](prefix, python_tests=(), browser_tests=False, node_tests=True)
            else:
                python = book_runtime['selected_python'](Path('.venv/bin/python'), prefix / manifest['programs']['python3'])
                if python:
                    env['TBOOK_PYTHON'] = str(python)
                    env['TBOOK_MACOS_VERIFIED_WHEELS'] = str(python)
        return subprocess.run(command, env=env).returncode


if __name__ == '__main__':
    if len(sys.argv) < 3:
        raise SystemExit('usage: macos-runtime.py OPERATION COMMAND [ARG ...]')
    try:
        sys.exit(run(sys.argv[1], sys.argv[2:]))
    except (KeyError, OSError, ValueError) as exc:
        raise SystemExit(f'{sys.argv[1]}: {exc}') from exc
