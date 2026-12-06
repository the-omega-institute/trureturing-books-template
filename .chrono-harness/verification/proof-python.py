"""Run a proof with the selected Python and report the inputs needed to replay it."""
import ctypes
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
import tempfile
import venv


def digest(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').digest()


def stdlib_digest(root):
    result = hashlib.sha256()
    def visit(directory, parents):
        resolved = directory.resolve(strict=True)
        if resolved in parents:
            raise ValueError(f'cyclic standard-library directory at {directory}')
        for entry in sorted(directory.iterdir()):
            if entry.is_dir():
                if entry.name not in ('__pycache__', 'site-packages', 'dist-packages'):
                    visit(entry, parents | {resolved})
            elif not entry.name.endswith(('.pyc', '.pyo')) and entry.is_file():
                result.update(os.fsencode(entry.relative_to(root)) + b'\0' + digest(entry))
    visit(root, set())
    return result.digest()


def python_library():
    # dladdr returns the image that actually provides the CPython runtime,
    # including the executable itself when Python was linked statically.
    class Info(ctypes.Structure):
        _fields_ = [('image', ctypes.c_char_p), ('base', ctypes.c_void_p),
                    ('symbol', ctypes.c_char_p), ('address', ctypes.c_void_p)]
    locate = ctypes.CDLL(None).dladdr
    locate.argtypes = (ctypes.c_void_p, ctypes.POINTER(Info))
    locate.restype = ctypes.c_int
    info = Info()
    if not locate(ctypes.pythonapi.Py_GetVersion, ctypes.byref(info)) or not info.image:
        raise ValueError('cannot locate the loaded CPython runtime')
    image = Path(os.fsdecode(info.image))
    if not image.is_absolute() and os.fsdecode(info.image) == sys.orig_argv[0]:
        return Path(sys.executable).resolve(strict=True)
    return image.resolve(strict=True)


def run(role, command):
    if sys.version_info < (3, 11):
        raise ValueError(f'{sys.executable}: proof requires Python 3.11 or newer')
    executable = Path(sys.executable).resolve(strict=True)
    library = python_library()
    stdlib = Path(sysconfig.get_path('stdlib')).resolve(strict=True)
    core = digest(executable)
    runtime = core if library == executable else digest(library)
    modules = stdlib_digest(stdlib)
    fingerprint = hashlib.sha256(core + runtime + modules).hexdigest()
    print(f'{role}: Python {sys.version.split()[0]} at {executable}, loaded runtime {library}, '
          f'standard library {stdlib}; TBOOK_REPLAY_PYTHON_SHA256={fingerprint}', file=sys.stderr, flush=True)
    expected = os.environ.get('TBOOK_REPLAY_PYTHON_SHA256')
    if expected is not None and fingerprint != expected:
        raise ValueError(f'{role}: Python replay expected SHA-256 {expected}, got {fingerprint}')
    with tempfile.TemporaryDirectory(prefix='tbook-proof-') as temp:
        venv.EnvBuilder(with_pip=False, symlinks=True).create(temp)
        bin_dir = Path(temp) / 'bin'
        env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ['PATH'],
                   TBOOK_PYTHON=str(bin_dir / 'python'), PYTHONNOUSERSITE='1',
                   PYTHONDONTWRITEBYTECODE='1', PYTHONPYCACHEPREFIX='/dev/null', PIP_CONFIG_FILE='/dev/null')
        for name in ('PYTHONHOME', 'PYTHONPATH', 'NODE_OPTIONS', 'NODE_PATH'):
            env.pop(name, None)
        return subprocess.run(command, env=env).returncode


if __name__ == '__main__':
    try:
        sys.exit(run(sys.argv[1], sys.argv[2:]))
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from error
