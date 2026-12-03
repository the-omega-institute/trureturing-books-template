"""Check the native inputs used by the selected local book tests."""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent


def file_digest(path: Path) -> bytes:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').digest()


def tree_digest(root: Path, *, python: bool = False) -> str:
    if not root.is_dir():
        raise ValueError(f'missing installed directory {root}')
    result = hashlib.sha256()
    for top, directories, files in os.walk(root):
        directories[:] = sorted(d for d in directories if not (python and d == '__pycache__'))
        links = [d for d in directories if (Path(top) / d).is_symlink()]
        for name in sorted(files + links):
            # The registered interpreter disables bytecode caches. Pip rebuilds RECORD
            # for the installation path. The installed package bytes are checked directly.
            if python and (name.endswith(('.pyc', '.pyo')) or name == 'RECORD'):
                continue
            path = Path(top) / name
            result.update(os.fsencode(path.relative_to(root)) + b'\0')
            if path.is_symlink():
                result.update(b'L' + os.fsencode(os.readlink(path)) + b'\0')
            elif path.is_file():
                result.update(b'F' + file_digest(path))
            else:
                raise ValueError(f'unreadable installed member {path}')
    return result.hexdigest()


def expected(path: Path, value: str, registered: str) -> None:
    if value != registered:
        raise ValueError(f'{path}: expected SHA-256 {registered}, got {value}')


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


def verify_selected(*, python_tests: bool, browser_tests: bool, node_tests: bool) -> None:
    if not any((python_tests, browser_tests, node_tests)):
        return
    manifest = json.loads((HERE / 'macos-book-runtime.json').read_text())
    node_modules = Path('node_modules')
    expected(node_modules, tree_digest(node_modules), manifest['npm'])
    if browser_tests or node_tests:
        browsers = Path(os.environ.get('PLAYWRIGHT_BROWSERS_PATH') or Path.home() / 'Library/Caches/ms-playwright')
        for name, value in manifest['browsers'].items():
            path = browsers / name
            expected(path, tree_digest(path), value)
        difference = font_paths() ^ {Path(name) for name in manifest['fonts']}
        if difference:
            raise ValueError(f'Core Text font registration differs at {min(difference)}')
        for name, value in manifest['fonts'].items():
            path = Path(name)
            expected(path, file_digest(path).hex(), value)
    if python_tests or browser_tests:
        if not os.environ.get('TBOOK_MACOS_VERIFIED_WHEELS'):
            raise ValueError('selected Python tests require the registered book wheels in the active virtual environment')
        if os.environ.get('JAVA_HOME') and Path(os.environ['JAVA_HOME']).resolve() != Path(manifest['java_home']).resolve():
            raise ValueError(f'JAVA_HOME differs from the registered Java installation {manifest["java_home"]}')
        fonts = Path('.cache/fonts')
        expected(fonts, tree_digest(fonts), manifest['book_fonts'])
        for name, wanted in manifest['programs'].items():
            path = shutil.which(name)
            actual = str(Path(path).resolve()) if path else None
            if actual != wanted:
                raise ValueError(f'{name} resolves to {actual}, expected {wanted}')
        for name, value in manifest['files'].items():
            path = Path(name)
            expected(path, file_digest(path).hex(), value)
        for name, value in manifest['trees'].items():
            path = Path(name)
            expected(path, tree_digest(path), value)


def selected_python(default: Path, system: str) -> Path | None:
    """Return the verified book interpreter. Pure selectors can run in an empty environment."""
    requested = os.environ.get('TBOOK_PYTHON')
    resolved = shutil.which(requested) if requested else str(default)
    if not resolved:
        raise ValueError(f'cannot resolve selected book Python {requested}')
    executable = Path(resolved).absolute()
    if not executable.is_file() and not requested:
        return None
    if executable.resolve() != Path(system):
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
    if tree_digest(packages, python=True) == manifest['python']:
        return executable
    return None
