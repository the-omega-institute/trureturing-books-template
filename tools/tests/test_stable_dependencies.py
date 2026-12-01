"""Stable release selection and safe rendering of dependency PR manifests."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ci import dependabot_manifest, harness_release
from tbook.template import Manifest


class ReleaseTests(unittest.TestCase):
    def test_stable_versions_and_tag_order(self):
        self.assertGreater(harness_release.version("v1.10.0"), harness_release.version("v1.9.12"))
        for tag in ("v1.2.3-rc.1", "main", "v01.2.3", "v1.2.3\n"):
            with self.assertRaises(ValueError):
                harness_release.version(tag)

    def test_no_downgrade_or_changes_at_same_release(self):
        with patch.object(harness_release, "git") as git:
            for target in ("v1.0.0", "v1.2.0"):
                harness_release.apply(Path("."), Path("."), "v1.2.0", target)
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
