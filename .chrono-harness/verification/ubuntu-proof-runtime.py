"""Verify the installed Ubuntu software selected by a registered proof operation."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


def file_digest(path: Path) -> str:
    with path.open('rb') as contents:
        return hashlib.file_digest(contents, 'sha256').hexdigest()


def group_digest(root: Path, members: list[str]) -> str:
    """Bind each installed name and its contents independently of installation location."""
    result = hashlib.sha256()
    for member in sorted(set(members)):
        result.update(os.fsencode(member) + b'\0')
        result.update(bytes.fromhex(file_digest(root / member)))
    return result.hexdigest()


def ubuntu_package(name: str) -> str:
    # dpkg's manifest lists the regular files shipped by this binary package.
    # The historical MD5 column is ignored. Hash the actual installed bytes.
    manifest = Path('/var/lib/dpkg/info') / (name + '.md5sums')
    members = [line.split('  ', 1)[1] for line in manifest.read_text().splitlines()]
    runtime = [p for p in members if not p.startswith(('usr/share/doc/', 'usr/share/man/'))]
    return group_digest(Path('/'), runtime)


def rust_component(name: str, toolchain: str) -> str:
    rustup = Path(os.environ.get('RUSTUP_HOME', Path.home() / '.rustup'))
    root = rustup / 'toolchains' / toolchain
    manifest = root / 'lib/rustlib' / ('manifest-' + name + '-x86_64-unknown-linux-gnu')
    members = [line.removeprefix('file:') for line in manifest.read_text().splitlines()
               if line.startswith(('file:bin/', 'file:lib/', 'file:libexec/'))]
    return group_digest(root, members)


def installed_file(name: str) -> str:
    cargo = Path(os.environ.get('CARGO_HOME', Path.home() / '.cargo'))
    path = cargo / name.removeprefix('cargo:') if name.startswith('cargo:') else Path(name)
    return file_digest(path)


def verify(group: str, manifest: dict) -> None:
    observed = {'packages': ubuntu_package, 'rust': lambda name: rust_component(name, manifest['rust_toolchain']), 'files': installed_file}
    for kind, names in manifest['operations'][group].items():
        for name in names:
            try:
                actual = observed[kind](name)
            except (KeyError, OSError, ValueError) as error:
                raise SystemExit(f'{group}: cannot read {name}: {error}') from error
            expected = manifest[kind][name]
            if actual != expected:
                raise SystemExit(f'{group}: {name}: expected SHA-256 {expected}, got {actual}')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('usage: ubuntu-proof-runtime.py TEST')
    verify(sys.argv[1], json.loads((HERE / 'ubuntu-proof-runtime.json').read_text()))
