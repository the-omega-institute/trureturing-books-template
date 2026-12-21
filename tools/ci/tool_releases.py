"""Refresh direct release downloads used by the book compiler and its maintenance tools."""
from __future__ import annotations

import argparse
import base64
import functools
import gzip
import hashlib
import json
import re
import subprocess
import tarfile
import tempfile
import tomllib
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

SEMVER = r"[0-9]+\.[0-9]+\.[0-9]+"
CONFIG = ".config/mise/conf.d/chrono-harness.toml"
PINS = ".chrono-harness/installer/request.json"


@functools.cache
def api(endpoint):
    return json.loads(subprocess.check_output(["gh", "api", endpoint]))


def stable(repo, prefix="v", pattern=SEMVER):
    info = api(f"repos/{repo}/releases/latest")
    match = re.fullmatch(re.escape(prefix) + f"({pattern})", info["tag_name"])
    if not match or info["draft"] or info["prerelease"]:
        raise ValueError(f"{repo}: unexpected stable release {info['tag_name']}")
    return match[1], info


def asset_hash(info, name):
    digest = next((a["digest"] for a in info["assets"] if a["name"] == name), None)
    if not digest or not re.fullmatch("sha256:[a-f0-9]{64}", digest):
        raise ValueError(f"{info['tag_name']}: missing published SHA-256 for {name}")
    return digest[7:]


class Changes:
    """Resolve a whole dependency group before writing any of its files."""
    def __init__(self, root=Path(".")):
        self.root = root
        self.files = {}

    def read(self, name):
        if name not in self.files:
            self.files[name] = (self.root / name).read_bytes()
        return self.files[name].decode()

    def replace(self, name, old, new):
        text = self.read(name)
        if old not in text:
            raise ValueError(f"{name}: expected {old!r}")
        self.files[name] = text.replace(old, new).encode()

    def match(self, name, pattern):
        found = re.search(pattern, self.read(name), re.MULTILINE)
        if found is None:
            raise ValueError(f"{name}: missing pin matching {pattern}")
        return found[1]

    def save(self):
        for name, data in self.files.items():
            if (self.root / name).read_bytes() != data:
                (self.root / name).write_bytes(data)
                print(name)


def newer(current, candidate):
    return tuple(map(int, candidate.split("."))) > tuple(map(int, current.split(".")))


def publishing(c):
    # CI and the container must use the same compiler version and architecture-specific assets.
    action = ".github/actions/setup/action.yml"
    docker = "tools/container/Dockerfile"
    old = c.match(action, rf"tool: mdbook@({SEMVER})")
    new, release = stable("rust-lang/mdBook")
    if newer(old, new):
        for arch in ("aarch64", "x86_64"):
            digest = c.match(docker, rf"archive={arch}-unknown-linux-musl; sum=([0-9a-f]{{64}})")
            c.replace(docker, digest, asset_hash(release, f"mdbook-v{new}-{arch}-unknown-linux-musl.tar.gz"))
        for file in (action, docker, "tools/tbook/doctor.py", "tools/tbook/html.py", "docs/CONTAINERS.md",
                     "docs/PUBLISHING.md", "skills/book-export/SKILL.md"):
            c.replace(file, old, new)
        c.replace("tools/tbook/doctor.py", ", ".join(old.split(".")), ", ".join(new.split(".")))

    installer = "tools/install-tectonic.sh"
    old = c.match("tools/tbook/academic.py", rf'ENGINE_VERSION = "({SEMVER})"')
    new, release = stable("tectonic-typesetting/tectonic", "tectonic@")
    if newer(old, new):
        for arch in ("aarch64", "x86_64"):
            digest = c.match(installer, rf"tectonic_arch={arch}; tectonic_sum=([0-9a-f]{{64}})")
            c.replace(installer, digest, asset_hash(release, f"tectonic-{new}-{arch}-unknown-linux-musl.tar.gz"))
        for file in (installer, "tools/tbook/academic.py", "docs/ARCHITECTURE.md", "docs/PUBLISHING.md",
                     "theme/beamer/README.md", "skills/book-slides/SKILL.md"):
            c.replace(file, old, new)


def verification(c):
    current = tomllib.loads(c.read(CONFIG))["tools"]
    old = current["http:verus"]["version"]
    new, info = stable("verus-lang/verus", "release/", r"[0-9]+\.[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[a-f0-9]+")
    if new == old or tuple(map(int, new.split(".")[:4])) < tuple(map(int, old.split(".")[:4])):
        return
    for platform, arch in (("linux-x64", "x86-linux"), ("macos-arm64", "arm64-macos")):
        old_sum = current["http:verus"]["platforms"][platform]["checksum"][7:]
        c.replace(CONFIG, old_sum, asset_hash(info, f"verus-{new}-{arch}.zip"))
    raw = subprocess.check_output(["gh", "api", "-H", "Accept: application/vnd.github.raw+json",
                                   "repos/verus-lang/verus/contents/rust-toolchain.toml?ref=" + quote(info["tag_name"])])
    rust = tomllib.loads(raw.decode())["toolchain"]["channel"]
    if not re.fullmatch(SEMVER, rust):
        raise ValueError("Verus did not prescribe a stable Rust compiler")
    c.replace(CONFIG, old, new)
    c.replace(CONFIG, f'[tools.rust]\nversion = "{current["rust"]["version"]}"',
              f'[tools.rust]\nversion = "{rust}"')


def harness_tools(c):
    tools = tomllib.loads(c.read(CONFIG))["tools"]
    rows = json.loads(c.read(PINS))["tools"]
    commands = {k[5:] for k in tools if k.startswith("http:chrono-")}
    if (len(rows) != len(commands) or {row["command"] for row in rows} != commands
            or any(row["selector"] != "stable" or not re.fullmatch(r"chrono-harness/[\w-]+", row["repository"])
                   for row in rows)):
        raise ValueError("Harness stable selections and installed tools differ")
    for row in rows:
        command, repo = row["command"], row["repository"]
        entry = tools["http:" + command]
        new, info = stable(repo)
        for platform, arch in (("linux-x64", "linux-x86_64"), ("macos-arm64", "macos-aarch64")):
            data = entry["platforms"][platform]
            old_url = data["url"]
            new_url = f"https://github.com/{repo}/releases/download/v{new}/{command}-{arch}"
            digest = asset_hash(info, f"{command}-{arch}")
            c.replace(CONFIG, f'url = "{old_url}", checksum = "{data["checksum"]}"',
                      f'url = "{new_url}", checksum = "sha256:{digest}"')
        c.replace(CONFIG, f'[tools."http:{command}"]\nversion = "{entry["version"]}"',
                  f'[tools."http:{command}"]\nversion = "{new}"')
    sync_native_tools(c)


def sync_native_tools(c):
    tools = tomllib.loads(c.read(CONFIG))["tools"]
    commands = [name[5:] for name in tools if name.startswith("http:chrono-")]
    for platform, recipe in (("linux-x86_64", "linux-x64"), ("macos-aarch64", "macos-arm64")):
        update_native_tools(c, platform, {
            f".chrono-harness/bin/{name}": {
                "version": tools[f"http:{name}"]["version"],
                "sha256": tools[f"http:{name}"]["platforms"][recipe]["checksum"].removeprefix("sha256:"),
            } for name in commands
        })


def update_native_tools(c, platform, pins):
    config_path = f".chrono-harness/config-{platform}.json"
    config = json.loads(c.read(config_path))
    judges_path = f".chrono-harness/judges-{platform}.json"
    if config["registries"]["judges"] != judges_path:
        raise ValueError(f"{config_path}: expected judge registry {judges_path}")
    judges = json.loads(c.read(judges_path))
    config["runner"].update(pins[config["runner"]["path"]])
    for judge in judges["judges"]:
        judge.update(pins[judge["executable"]])
    for tool in config["tools"]:
        if tool["program"] in pins:
            tool["expected_version"] = f'{tool["id"]} {pins[tool["program"]]["version"]}'
    for item in config["environment"]["inputs"]:
        if item["location"] in pins:
            item["sha256"] = pins[item["location"]]["sha256"]
    for path, data in ((config_path, config), (judges_path, judges)):
        c.files[path] = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()


def release_series(repo, pattern):
    pages = json.loads(subprocess.check_output(["gh", "api", "--paginate", "--slurp", f"repos/{repo}/releases?per_page=100"]))
    eligible = []
    for page in pages:
        for info in page:
            match = re.fullmatch(pattern, info["tag_name"])
            if match and not info["draft"] and not info["prerelease"]:
                eligible.append((tuple(map(int, match[1].split("."))), info))
    if not eligible:
        raise ValueError(f"{repo}: no stable release matching {pattern}")
    return max(eligible, key=lambda item: item[0])[1]


def media(c):
    repo = "thewh1teagle/kokoro-onnx"
    info = release_series(repo, r"model-files-v([0-9]+\.[0-9]+)")
    old = c.match("theme/film/setup.sh", r'^KOKORO_RELEASE="model-files-v([0-9.]+)"')
    tag = info["tag_name"]
    if newer(old, tag.removeprefix("model-files-v")):
        names = {a["name"] for a in info["assets"]}
        if not {"kokoro-v1.0.onnx", "voices-v1.0.bin"} <= names:
            raise ValueError("Kokoro release no longer ships the model and voices used by this pipeline")
        for file in ("theme/film/setup.sh", "tools/tbook/film.py"):
            c.replace(file, "model-files-v" + old, tag)
    file = "theme/mdbook/nyx-reader.js"
    old = c.match(file, rf"nyx-assistant-sdk@v({SEMVER})/")
    new, _ = stable("ChronoAIProject/nyx-assistant-sdk")
    if newer(old, new):
        before = c.match(file, r'script.src = "(https://cdn\.jsdelivr\.net/gh/ChronoAIProject/nyx-assistant-sdk@[^"]+)"')
        after = before.replace("@v" + old + "/", "@v" + new + "/")
        # SRI and the loader URL form a single pin. Compare the exact CDN
        # response with the source file at the named release before publishing.
        source = f"https://raw.githubusercontent.com/ChronoAIProject/nyx-assistant-sdk/v{new}/browser/nyx-widget.js"
        with urlopen(source, timeout=60) as response:
            released = response.read()
        with urlopen(after, timeout=60) as response:
            if response.read() != released:
                raise ValueError(f"{after}: CDN content differs from the tagged widget")
        digest = base64.b64encode(hashlib.sha384(released).digest()).decode()
        integrity = c.match(file, r'script.integrity = "(sha384-[A-Za-z0-9+/=]+)"')
        c.replace(file, before, after)
        c.replace(file, integrity, "sha384-" + digest)


def refresh_font_hashes(c, repo, ref, folder, family):
    script, sums = "tools/fetch-fonts.sh", "theme/typst/fonts.sha256"
    names = re.findall(rf'^[ \t]+"({family}[-\w]+\.[ot]tf) ', c.read(script), re.MULTILINE)
    if not names:
        raise ValueError(f"{script}: no font downloads for {family}")
    for name in names:
        digest = c.match(sums, rf"^([0-9a-f]{{64}})  {re.escape(name)}$")
        with urlopen(f"https://raw.githubusercontent.com/{repo}/{ref}/{folder}/{name}", timeout=60) as response:
            data = response.read()
        if data[:4] not in (b"OTTO", b"\x00\x01\x00\x00", b"true"):
            raise ValueError(f"{name}: not a font")
        c.replace(sums, f"{digest}  {name}", f"{hashlib.sha256(data).hexdigest()}  {name}")


def chakra_petch(c):
    repo, folder = "google/fonts", "ofl/chakrapetch"
    script = "tools/fetch-fonts.sh"
    old = c.match(script, r'^GOOGLE_FONTS_REF="\$\{GOOGLE_FONTS_REF:-([a-f0-9]{40})\}"$')
    commits = api(f"repos/{repo}/commits?sha=main&path={folder}&per_page=1")
    if not commits or not re.fullmatch(r"[a-f0-9]{40}", commits[0]["sha"]):
        raise ValueError(f"{repo}: missing commit for {folder}")
    ref = commits[0]["sha"]
    if ref != old:
        refresh_font_hashes(c, repo, ref, folder, "ChakraPetch")
        c.replace(script, old, ref)


def fonts(c):
    script, sums = "tools/fetch-fonts.sh", "theme/typst/fonts.sha256"
    chakra_petch(c)
    for var, repo, prefix, folder, family in (
        ("JETBRAINS_MONO_REF", "JetBrains/JetBrainsMono", "v", "fonts/ttf", "JetBrainsMono"),
        ("NOTO_CJK_SANS_REF", "notofonts/noto-cjk", "Sans", "Sans/SubsetOTF/SC", "NotoSansSC"),
        ("NOTO_CJK_SERIF_REF", "notofonts/noto-cjk", "Serif", "Serif/SubsetOTF/SC", "NotoSerifSC"),
    ):
        old = c.match(script, rf"^{var}=.*:-{prefix}([0-9.]+)\}}")
        info = release_series(repo, prefix + r"([0-9]+(?:\.[0-9]+)+)")
        tag = info["tag_name"]
        if not newer(old, tag.removeprefix(prefix)):
            continue
        refresh_font_hashes(c, repo, tag, folder, family)
        c.replace(script, prefix + old, tag)
        if prefix + old in c.read(sums):
            c.replace(sums, prefix + old, tag)


def minify_module(archive, name, tmp, version):
    # Modern three releases ship uncompressed ES modules. Keep the two public
    # paths used by both the film engine and the visualization runtime.
    source = "package/build/" + name.replace(".min.js", ".js")
    js = archive.extractfile(source).read()
    license = re.match(rb"/\*\*.*?\*/", js, re.DOTALL)
    if not license or b"SPDX-License-Identifier: MIT" not in license[0]:
        raise ValueError(f"{source}: missing MIT licence header")
    src = Path(tmp) / name.replace(".min.js", ".js")
    src.write_bytes(js.replace(b"'./three.core.js'", b"'./three.core.min.js'"))
    dest = Path(tmp) / name
    subprocess.run(["npm", "exec", "--yes", "--ignore-scripts", "--package", "rolldown@" + version,
                    "--", "rolldown", src.name, "--external", "./three.core.min.js", "--format", "esm",
                    "--minify", "--no-comments", "--file", dest.name],
                   cwd=tmp, check=True)
    return license[0] + b"\n" + dest.read_bytes()


def three(c):
    readme = "theme/viz/vendor/README.md"
    old = c.match(readme, rf"包 package \| three@({SEMVER})")
    version = json.loads(subprocess.check_output(["npm", "view", "three@latest", "version", "--json"]))
    if not re.fullmatch(SEMVER, version) or not newer(old, version):
        return
    with tempfile.TemporaryDirectory() as tmp:
        packed = json.loads(subprocess.check_output(["npm", "pack", "--ignore-scripts", "--json", "three@" + version], cwd=tmp))
        with tarfile.open(Path(tmp) / packed[0]["filename"]) as archive:
            for name in ("three.module.min.js", "three.core.min.js", "LICENSE"):
                source = "package/" + ("" if name == "LICENSE" else "build/") + name
                if source in archive.getnames():
                    member = archive.getmember(source)
                    if not member.isfile():
                        raise ValueError(f"Expected a regular file: {source}")
                    data = archive.extractfile(member).read()
                else:
                    lock = json.loads(c.read("package-lock.json"))
                    data = minify_module(archive, name, tmp, lock["packages"]["node_modules/rolldown"]["version"])
                target = "theme/viz/vendor/" + ("three.LICENSE" if name == "LICENSE" else name)
                if name != "LICENSE":
                    c.replace(readme, hashlib.sha256(Path(target).read_bytes()).hexdigest(), hashlib.sha256(data).hexdigest())
                c.files[target] = data
    c.replace(readme, "three@" + old, "three@" + version)
    # Sizes and publication dates in this document describe the bytes in Git.
    sizes = [c.files["theme/viz/vendor/" + name] for name in ("three.module.min.js", "three.core.min.js")]
    c.replace(readme, c.match(readme, r"^\| 体积 size \| (.+?) \|$"),
              f"{len(gzip.compress(sizes[0], mtime=0))} + {len(gzip.compress(sizes[1], mtime=0))} 字节（gzip -9），未压缩 {len(sizes[0])} + {len(sizes[1])} 字节")
    dates = json.loads(subprocess.check_output(["npm", "view", "three", "time", "--json"]))
    c.replace(readme, c.match(readme, r"（npm，([0-9-]+) 发布）"), dates[version][:10])


GROUPS = {"publishing": publishing, "verification": verification, "harness-tools": harness_tools,
          "media": media, "fonts": fonts, "three": three}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=GROUPS)
    changes = Changes()
    GROUPS[parser.parse_args().group](changes)
    changes.save()
