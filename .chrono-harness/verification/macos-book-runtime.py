"""Check the native inputs used by the selected local book tests."""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent


def file_digest(path: Path) -> bytes:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').digest()


def tree_digest(root: Path, *, python: bool = False, local_links: bool = False, browser_cache: Path | None = None) -> str:
    if not root.is_dir():
        raise ValueError(f'missing installed directory {root}')
    result = hashlib.sha256()
    for top, directories, files in os.walk(root):
        directories[:] = sorted(d for d in directories if not (python and d == '__pycache__')
                                and Path(top) / d != browser_cache)
        links = [d for d in directories if (Path(top) / d).is_symlink()]
        for name in sorted(files + links):
            # The registered interpreter disables bytecode caches. Pip rebuilds RECORD
            # for the installation path. The installed package bytes are checked directly.
            if python and (name.endswith(('.pyc', '.pyo')) or (name == 'RECORD' and Path(top).name.endswith('.dist-info'))):
                continue
            path = Path(top) / name
            result.update(os.fsencode(path.relative_to(root)) + b'\0')
            if path.is_symlink():
                if local_links and not path.resolve().is_relative_to(root.resolve()):
                    raise ValueError(f'{path} resolves outside its registered installation')
                result.update(b'L' + os.fsencode(os.readlink(path)) + b'\0')
            elif path.is_file():
                result.update(b'F' + file_digest(path))
            else:
                raise ValueError(f'unreadable installed member {path}')
    return result.hexdigest()


def expected(path: Path, value: str, registered: str) -> None:
    if value != registered:
        raise ValueError(f'{path}: expected SHA-256 {registered}, got {value}')


def java_home() -> Path:
    settings = subprocess.run(['/usr/bin/java', '-XshowSettings:properties', '-version'],
                              capture_output=True, text=True, check=True).stderr
    for line in settings.splitlines():
        key, separator, value = line.strip().partition(' = ')
        if key == 'java.home' and separator and Path(value).is_absolute():
            return Path(value)
    raise ValueError('the selected Java runtime did not report java.home')


def installed_path(name: str, prefix: Path, jdk: Path | None = None) -> Path:
    if name.startswith('java:'):
        if jdk is None:
            raise ValueError('the selected Java runtime is unknown')
        return jdk / name.removeprefix('java:')
    if name.startswith('mise:'):
        return Path(os.environ.get('MISE_DATA_DIR') or Path.home() / '.local/share/mise') / name.removeprefix('mise:')
    return prefix / name


def font_paths() -> set[Path]:
    foundation = ctypes.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
    text = ctypes.CDLL('/System/Library/Frameworks/CoreText.framework/CoreText')
    text.CTFontManagerCopyAvailableFontURLs.restype = ctypes.c_void_p
    foundation.CFArrayGetCount.argtypes = [ctypes.c_void_p]
    foundation.CFArrayGetCount.restype = ctypes.c_long
    foundation.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
    foundation.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
    foundation.CFURLGetFileSystemRepresentation.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_void_p, ctypes.c_long]
    foundation.CFURLGetFileSystemRepresentation.restype = ctypes.c_bool
    foundation.CFRelease.argtypes = [ctypes.c_void_p]
    urls = text.CTFontManagerCopyAvailableFontURLs()
    paths = set()
    try:
        for index in range(foundation.CFArrayGetCount(urls)):
            url = foundation.CFArrayGetValueAtIndex(urls, index)
            buf = ctypes.create_string_buffer(4096)
            if not foundation.CFURLGetFileSystemRepresentation(url, True, buf, len(buf)):
                raise ValueError('Core Text reported a font without a local file path')
            paths.add(Path(os.fsdecode(buf.value)))
    finally:
        foundation.CFRelease(urls)
    return paths


def verify_selected(prefix: Path, *, python_tests, browser_tests: bool, node_tests: bool) -> None:
    if not any((python_tests, browser_tests, node_tests)):
        return
    manifest = json.loads((HERE / 'macos-book-runtime.json').read_text())
    full_python = bool(set(python_tests) - set(manifest['stdlib_only']))
    if not (full_python or browser_tests or node_tests):
        return
    node_modules = Path('node_modules')
    cache_setting = os.environ.get('PLAYWRIGHT_BROWSERS_PATH')
    local_cache = node_modules / 'playwright-core/.local-browsers'
    if cache_setting == '0':
        browsers = local_cache
    elif cache_setting:
        browsers = Path(os.environ.get('INIT_CWD') or os.curdir) / cache_setting
    else:
        browsers = Path.home() / 'Library/Caches/ms-playwright'
    expected(node_modules, tree_digest(node_modules, local_links=True, browser_cache=local_cache), manifest['npm'])
    if browser_tests or node_tests:
        programs = manifest['browser_programs']
        override = os.environ.get('PW_CHROMIUM_PATH')
        if override:
            selected = [name for name in programs.values() if (browsers / name).resolve() == Path(override).resolve()]
            if not selected:
                raise ValueError(f'PW_CHROMIUM_PATH selects an unregistered Chromium at {override}')
        else:
            # Python browser fixtures select the full application; visualization
            # suites use Playwright's default headless shell.
            selected = programs.values() if browser_tests else [programs['headless']]
        for name in selected:
            component = Path(name).parts[0]
            path = browsers / component
            expected(path, tree_digest(path, local_links=True), manifest['browsers'][component])
        difference = font_paths() ^ {Path(name) for name in manifest['fonts']}
        if difference:
            raise ValueError(f'Core Text font registration differs at {min(difference)}')
        for name, value in manifest['fonts'].items():
            path = Path(name)
            expected(path, file_digest(path).hex(), value)
    if full_python or browser_tests:
        if not os.environ.get('TBOOK_MACOS_VERIFIED_WHEELS'):
            raise ValueError('selected Python tests require the registered book wheels in the active virtual environment')
        pandoc = os.environ.get('PANDOC')
        if pandoc:
            env_root = Path(os.environ['TBOOK_MACOS_VERIFIED_WHEELS']).parent.parent
            known = env_root / 'lib/python3.15/site-packages/pypandoc/files/pandoc'
            if Path(pandoc).resolve() != known.resolve():
                raise ValueError(f'PANDOC selects an unregistered publishing binary at {pandoc}')
        jdk = java_home()
        fonts = Path('.cache/fonts')
        expected(fonts, tree_digest(fonts), manifest['book_fonts'])
        for name, wanted in manifest['programs'].items():
            path = shutil.which(name)
            actual = str(Path(path).resolve()) if path else None
            if wanted:
                wanted = str(installed_path(wanted, prefix).resolve())
            if actual != wanted:
                raise ValueError(f'{name} resolves to {actual}, expected {wanted}')
        for name, value in manifest['files'].items():
            path = installed_path(name, prefix, jdk)
            expected(path, file_digest(path).hex(), value)
        for name, value in manifest['trees'].items():
            path = installed_path(name, prefix, jdk)
            expected(path, tree_digest(path), value)


def selected_python(default: Path, system: Path) -> Path | None:
    """Return the verified book interpreter. Pure selectors can run in an empty environment."""
    requested = os.environ.get('TBOOK_PYTHON')
    resolved = shutil.which(requested) if requested else str(default)
    if not resolved:
        raise ValueError(f'cannot resolve selected book Python {requested}')
    executable = Path(resolved).absolute()
    if not executable.is_file() and not requested:
        return None
    if executable.resolve() != system:
        raise ValueError(f'selected book Python {executable} differs from {system}')
    environment = executable.parent.parent
    config = environment / 'pyvenv.cfg'
    if not config.is_file():
        return None
    settings = dict(line.split(' = ', 1) for line in config.read_text().splitlines() if ' = ' in line)
    if settings.get('include-system-site-packages') != 'false':
        raise ValueError(f'{config} includes an unregistered Python site')
    packages = environment / 'lib/python3.15/site-packages'
    manifest = json.loads((HERE / 'macos-book-runtime.json').read_text())
    if tree_digest(packages, python=True, local_links=True) == manifest['python']:
        return executable
    return None
