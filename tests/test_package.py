# SPDX-License-Identifier: Apache-2.0
"""Exercise the actual package builder and the zip files consumed by users."""

import hashlib
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from scripts.package import build_packages


class DistributionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.skill = self.root / "example-skill"
        self.skill.mkdir()
        (self.root / "LICENSE").write_text("Apache License\n", encoding="utf-8")
        (self.skill / "LICENSE").write_bytes((self.root / "LICENSE").read_bytes())
        (self.skill / "NOTICE").write_text("Example contributors\n", encoding="utf-8")
        (self.skill / "SKILL.md").write_text(
            "---\nname: example-skill\ndescription: Example skill\nlicense: Apache-2.0\n---\n"
            "\nRead [reference](references/example.md).\n",
            encoding="utf-8",
        )
        (self.skill / "references").mkdir()
        (self.skill / "references/example.md").write_text("# Example\n中文参考\n", encoding="utf-8")

    def make_output(self, name):
        """An output directory outside the source tree, so validation never sees it."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return Path(temp.name) / name

    def test_archive_preserves_resources_and_has_verifiable_checksum(self):
        output = self.root / "dist"
        archives = build_packages(self.root, output)
        self.assertEqual(["example-skill.zip"], [path.name for path in archives])
        with zipfile.ZipFile(archives[0]) as archive:
            self.assertEqual(
                (self.skill / "references/example.md").read_bytes(),
                archive.read("example-skill/references/example.md"),
            )
            self.assertEqual(
                (self.root / "LICENSE").read_bytes(), archive.read("example-skill/LICENSE")
            )
            self.assertIn("example-skill/NOTICE", archive.namelist())
            self.assertFalse(
                any(name.startswith("/") or ".." in Path(name).parts for name in archive.namelist())
            )
        checksum, name = (output / "SHA256SUMS").read_text(encoding="utf-8").strip().split()
        self.assertEqual(archives[0].name, name)
        self.assertEqual(hashlib.sha256(archives[0].read_bytes()).hexdigest(), checksum)

    def test_broken_reference_prevents_distribution(self):
        (self.skill / "references/example.md").unlink()
        output = self.root / "dist"
        with self.assertRaises(ValueError):
            build_packages(self.root, output)
        self.assertFalse(list(output.glob("*.zip")))

    def test_checksum_manifest_uses_unix_newlines(self):
        # A CRLF manifest makes `sha256sum -c` look for "example-skill.zip\r" and fail.
        output = self.make_output("dist")
        build_packages(self.root, output)
        self.assertNotIn(b"\r", (output / "SHA256SUMS").read_bytes())

    def test_archive_bytes_ignore_source_timestamps(self):
        # Two builds on one machine already agree when the mtimes never move, so the rebuild
        # must be separated by a source timestamp change: only fixed archive metadata keeps
        # the bytes identical then.
        first = self.make_output("first")
        second = self.make_output("second")
        build_packages(self.root, first)
        for index, path in enumerate(sorted(self.root.rglob("*"))):
            if path.is_file():
                # A 2001 timestamp: distinct per file and still inside the range ZIP can store.
                os.utime(path, (1_000_000_000 + index, 1_000_000_000 + index))
        build_packages(self.root, second)
        archive_one = first / "example-skill.zip"
        archive_two = second / "example-skill.zip"
        self.assertEqual(archive_one.read_bytes(), archive_two.read_bytes())
        recorded, name = (first / "SHA256SUMS").read_text(encoding="utf-8").strip().split()
        self.assertEqual("example-skill.zip", name)
        self.assertEqual(hashlib.sha256(archive_one.read_bytes()).hexdigest(), recorded)

    def test_archive_entries_carry_fixed_unix_metadata(self):
        output = self.make_output("dist")
        archives = build_packages(self.root, output)
        with zipfile.ZipFile(archives[0]) as archive:
            self.assertTrue(archive.namelist())
            for info in archive.infolist():
                with self.subTest(name=info.filename):
                    self.assertEqual(0o100644, info.external_attr >> 16)
                    self.assertEqual((1980, 1, 1, 0, 0, 0), info.date_time)
                    self.assertEqual(3, info.create_system)
            self.assertEqual(
                (self.skill / "references/example.md").read_bytes(),
                archive.read("example-skill/references/example.md"),
            )


if __name__ == "__main__":
    unittest.main()
