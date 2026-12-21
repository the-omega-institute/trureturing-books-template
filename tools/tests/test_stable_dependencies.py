"""Stable release selection and safe rendering of dependency PR manifests."""
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ci import dependabot_manifest, harness_release, tool_releases
from tbook.template import Manifest


class ReleaseTests(unittest.TestCase):
    def test_harness_tools_follow_the_installer_request(self):
        changes = tool_releases.Changes()
        request = json.loads(changes.read(".chrono-harness/installer/request.json"))
        with patch.object(tool_releases, "stable", return_value=("1.2.3", {})) as release, \
                patch.object(tool_releases, "asset_hash", return_value="b" * 64):
            tool_releases.harness_tools(changes)
        self.assertEqual([call.args[0] for call in release.call_args_list],
                         [row["repository"] for row in request["tools"]])
        self.assertIn("v1.2.3/chrono-pr-linux-x86_64", changes.read(tool_releases.CONFIG))
        self.assertIn("v1.2.3/chrono-pr-macos-aarch64", changes.read(tool_releases.CONFIG))
        for platform in ("linux-x86_64", "macos-aarch64"):
            config = json.loads(changes.read(f".chrono-harness/config-{platform}.json"))
            judges = json.loads(changes.read(f".chrono-harness/judges-{platform}.json"))
            self.assertEqual(config["runner"]["version"], "1.2.3")
            self.assertEqual(config["runner"]["sha256"], "b" * 64)
            for judge in judges["judges"]:
                self.assertEqual((judge["version"], judge["sha256"]), ("1.2.3", "b" * 64))
            for tool in config["tools"]:
                if tool["id"].startswith("chrono-"):
                    self.assertEqual(tool["expected_version"], f'{tool["id"]} 1.2.3')
            for item in config["environment"]["inputs"]:
                if item["location"].startswith(".chrono-harness/bin/chrono-"):
                    self.assertEqual(item["sha256"], "b" * 64)
        first = changes.files.copy()
        with patch.object(tool_releases, "stable", return_value=("1.2.3", {})), \
                patch.object(tool_releases, "asset_hash", return_value="b" * 64):
            tool_releases.harness_tools(changes)
        self.assertEqual(changes.files, first)

    def test_native_update_rejects_cross_platform_judge_registry(self):
        changes = tool_releases.Changes()
        name = ".chrono-harness/config-linux-x86_64.json"
        changes.replace(name, "judges-linux-x86_64.json", "judges-macos-aarch64.json")
        with self.assertRaisesRegex(ValueError, "expected judge registry"):
            tool_releases.sync_native_tools(changes)

    def test_incomplete_unstable_or_duplicate_request_stops_before_download(self):
        path = ".chrono-harness/installer/request.json"
        changes = tool_releases.Changes()
        rows = json.loads(changes.read(path))["tools"]
        with patch.object(tool_releases, "stable") as release:
            for invalid in (rows[1:], rows + rows[:1], [dict(rows[0], selector="preview"), *rows[1:]]):
                changes.files[path] = json.dumps({"tools": invalid}).encode()
                with self.assertRaisesRegex(ValueError, "Harness stable selections"):
                    tool_releases.harness_tools(changes)
            release.assert_not_called()

    def test_stable_versions_and_tag_order(self):
        self.assertGreater(harness_release.version("v1.10.0"), harness_release.version("v1.9.12"))
        for tag in ("v1.2.3-rc.1", "main", "v01.2.3", "v1.2.3\n"):
            with self.assertRaises(ValueError):
                harness_release.version(tag)

    def test_installed_copier_preview_promotes_to_its_stable_tag(self):
        preview = harness_release.version("v0.1.68-alpha.346", installed=True)
        self.assertLess(harness_release.version("v0.1.67"), preview)
        self.assertLess(preview, harness_release.version("v0.1.68"))
        with self.assertRaises(ValueError):
            harness_release.version("v0.1.68-alpha.346")
        with patch.object(harness_release, "git") as git:
            harness_release.apply(Path("."), "v0.1.68-alpha.346", "v0.1.67")
            git.assert_not_called()

    def test_no_downgrade_or_changes_at_same_release(self):
        with patch.object(harness_release, "git") as git:
            for target in ("v1.0.0", "v1.2.0"):
                harness_release.apply(Path("."), "v1.2.0", target)
            git.assert_not_called()

    def test_manifest_hashes_blob_data_and_symlink_targets_without_checkout(self):
        rows = b"100755 blob a\ttools/run\x00120000 blob b\ttools/link\x00100644 blob c\tbooks/content\x00"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "template.toml").write_text('[template]\nname="books"\nversion="1.0.0"\nrepo="org/books"\n'
                                               '[managed]\npaths=["tools/"]\n')
            with patch.object(dependabot_manifest.subprocess, "check_output",
                              side_effect=[rows, b"a blob 4\nrun\n\nb blob 3\nrun\n"]) as command:
                data = Manifest.from_bytes(dependabot_manifest.generate(root, "f" * 40))
        self.assertEqual(command.call_args.kwargs["input"], b"a\nb\n")
        self.assertEqual(set(data.files), {"tools/link", "tools/run"})
        self.assertEqual(data.files["tools/link"].mode, "120000")
        self.assertEqual(data.files["tools/run"].sha256, hashlib.sha256(b"run\n").hexdigest())

class DownloadTests(unittest.TestCase):
    def test_chakra_petch_checks_all_downloads_at_one_commit(self):
        changes = tool_releases.Changes()
        commit = "a" * 40
        urls = []

        def download(url, timeout):
            urls.append(url)
            return io.BytesIO(b"\x00\x01\x00\x00" + url.encode())

        with patch.object(tool_releases, "api", return_value=[{"sha": commit}]), \
             patch.object(tool_releases, "urlopen", side_effect=download):
            tool_releases.chakra_petch(changes)
            tool_releases.chakra_petch(changes)

        sums = changes.read("theme/typst/fonts.sha256")
        expected = {f"ChakraPetch-{weight}.ttf" for weight in ("Regular", "Medium", "SemiBold", "Bold")}
        self.assertCountEqual(urls, [f"https://raw.githubusercontent.com/google/fonts/{commit}/ofl/chakrapetch/{name}"
                                     for name in expected])
        for url in urls:
            digest = hashlib.sha256(b"\x00\x01\x00\x00" + url.encode()).hexdigest()
            self.assertIn(f"{digest}  {url.split('/')[-1]}", sums)
        self.assertIn("${GOOGLE_FONTS_REF:-" + commit + "}", changes.read("tools/fetch-fonts.sh"))

    def test_refresh_includes_optional_cjk_downloads(self):
        changes = tool_releases.Changes()
        with patch.object(tool_releases, "urlopen", side_effect=lambda *a, **kw: io.BytesIO(b"OTTOtest")):
            tool_releases.refresh_font_hashes(changes, "notofonts/noto-cjk", "Sans3.0", "Sans/SubsetOTF/SC", "NotoSansSC")
        sums = changes.read("theme/typst/fonts.sha256")
        for weight in ("Regular", "Bold"):
            self.assertIn(f"{hashlib.sha256(b'OTTOtest').hexdigest()}  NotoSansSC-{weight}.otf", sums)

    def test_skip_previews_and_drafts_in_release_series(self):
        data = [[{"tag_name": "Sans2.020", "draft": True, "prerelease": False},
                 {"tag_name": "Sans2.019", "draft": False, "prerelease": True},
                 {"tag_name": "Sans2.018-rc1", "draft": False, "prerelease": False}],
                [{"tag_name": "Serif3.0", "draft": False, "prerelease": False},
                 {"tag_name": "Sans2.011", "draft": False, "prerelease": False},
                 {"tag_name": "Sans2.9", "draft": False, "prerelease": False}]]
        with patch.object(tool_releases.subprocess, "check_output", return_value=json.dumps(data)):
            release = tool_releases.release_series("example/font", r"Sans([0-9]+\.[0-9]+)")
        self.assertEqual(release["tag_name"], "Sans2.011")

    def test_require_a_published_digest_for_the_exact_binary(self):
        info = {"tag_name": "v1.2.0", "assets": [{"name": "arm", "digest": None},
                {"name": "x86", "digest": "sha256:" + "a" * 64}]}
        self.assertEqual(tool_releases.asset_hash(info, "x86"), "a" * 64)
        for name in ("arm", "other"):
            with self.assertRaisesRegex(ValueError, "missing published SHA-256"):
                tool_releases.asset_hash(info, name)
