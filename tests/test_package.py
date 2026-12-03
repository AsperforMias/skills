# SPDX-License-Identifier: Apache-2.0
"""Exercise the actual package builder and the zip files consumed by users."""

import builtins
import hashlib
import importlib.util
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from scripts.package import build_packages
from scripts.validate import validate

REPOSITORY = Path(__file__).resolve().parents[1]


def load_package_module(block):
    """Run scripts/package.py as a fresh module while `block` decides which imports fail.

    `block` receives the dotted module name and returns the ModuleNotFoundError to raise, or
    None to delegate to the real `__import__`. The validator is dropped from `sys.modules`
    first, so loading the module really imports it again instead of reusing the copy the
    test suite already holds.
    """
    real_import = builtins.__import__

    def importing(name, globals=None, locals=None, fromlist=(), level=0):
        failure = block(name)
        if failure is not None:
            raise failure
        return real_import(name, globals, locals, fromlist, level)

    spec = importlib.util.spec_from_file_location(
        "package_under_test", REPOSITORY / "scripts" / "package.py"
    )
    module = importlib.util.module_from_spec(spec)
    with (
        mock.patch.dict(sys.modules),
        mock.patch("builtins.__import__", importing),
    ):
        for name in ("scripts", "scripts.validate", "validate"):
            sys.modules.pop(name, None)
        spec.loader.exec_module(module)
    return module


class ImportFallbackTests(unittest.TestCase):
    def test_missing_dependency_keeps_its_own_name(self):
        # The fallback used to catch every ModuleNotFoundError, so a missing `yaml` surfaced
        # as "No module named 'validate'" and pointed at the wrong module.
        def block(name):
            if name == "yaml":
                return ModuleNotFoundError("No module named 'yaml'", name="yaml")
            return None

        with self.assertRaises(ModuleNotFoundError) as caught:
            load_package_module(block)
        self.assertEqual("yaml", caught.exception.name)

    def test_direct_execution_falls_back_to_the_sibling_validator(self):
        # `python scripts/package.py` cannot import the `scripts` package; the module must
        # then load the validator next to it on disk.
        def block(name):
            if name.startswith("scripts"):
                return ModuleNotFoundError("No module named 'scripts'", name="scripts")
            return None

        scripts = REPOSITORY / "scripts"
        with mock.patch.object(sys, "path", [str(scripts), *sys.path]):
            module = load_package_module(block)
        self.assertTrue(callable(module.build_packages))
        self.assertEqual(
            scripts / "validate.py", Path(module.validate.__code__.co_filename).resolve()
        )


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

    def test_output_directory_keeps_unrelated_files(self):
        output = self.make_output("dist")
        (output / "notes").mkdir(parents=True)
        (output / "keep.txt").write_text("keep\n", encoding="utf-8")
        (output / "notes/a.md").write_text("a\n", encoding="utf-8")
        mode = output.stat().st_mode
        (output / "SHA256SUMS").write_text("stale\n", encoding="utf-8")
        archives = build_packages(self.root, output)
        self.assertEqual("keep\n", (output / "keep.txt").read_text(encoding="utf-8"))
        self.assertTrue((output / "notes/a.md").is_file())
        self.assertEqual(mode, output.stat().st_mode)
        self.assertIn(archives[0].name, (output / "SHA256SUMS").read_text(encoding="utf-8"))
        self.assertEqual(
            sorted(["SHA256SUMS", "example-skill.zip", "keep.txt", "notes"]),
            sorted(path.name for path in output.iterdir()),
        )

    def test_publishing_never_writes_through_existing_entries(self):
        output = self.make_output("dist")
        output.mkdir()
        victim = self.make_output("victim.txt")
        victim.write_text("keep\n", encoding="utf-8")
        planted = output / ".example-skill.zip.partial"
        planted.write_text("unrelated\n", encoding="utf-8")
        link = output / ".SHA256SUMS.partial"
        try:
            link.symlink_to(victim)
        except (OSError, NotImplementedError):
            link = None  # Windows without symlink privilege: the planted file still applies.
        archives = build_packages(self.root, output)
        self.assertEqual("unrelated\n", planted.read_text(encoding="utf-8"))
        self.assertEqual("keep\n", victim.read_text(encoding="utf-8"))
        if link is not None:
            self.assertTrue(link.is_symlink())
        self.assertTrue(zipfile.is_zipfile(archives[0]))
        leftovers = [p.name for p in output.iterdir() if p.name.endswith(".partial")]
        self.assertEqual(
            sorted(leftovers),
            sorted([".example-skill.zip.partial"] + ([".SHA256SUMS.partial"] if link else [])),
        )

    def test_repository_root_and_its_parents_are_refused_as_output(self):
        # Each case runs on a copy nested in its own sandbox, so a regression that deletes
        # the output can only reach the sandbox, never the shared temporary directory.
        for level in (0, 1):
            with self.subTest(level=level):
                sandbox = self.make_output("sandbox")
                repo = sandbox / "repo"
                shutil.copytree(self.root, repo)
                output = repo if level == 0 else sandbox
                with self.assertRaises(ValueError):
                    build_packages(repo, output)
                self.assertTrue((repo / "example-skill/SKILL.md").is_file())
                self.assertFalse(list(output.glob("*.zip")))

    def test_output_path_that_is_a_file_is_refused(self):
        output = self.make_output("dist")
        output.write_text("not a directory\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            build_packages(self.root, output)
        self.assertEqual("not a directory\n", output.read_text(encoding="utf-8"))

    def test_bytecode_caches_stay_out_of_the_archive(self):
        cache = self.skill / "references/__pycache__"
        cache.mkdir()
        (cache / "helper.cpython-313.pyc").write_bytes(b"\x00cache")
        (self.skill / "references/stray.pyc").write_bytes(b"\x00cache")
        archives = build_packages(self.root, self.make_output("dist"))
        with zipfile.ZipFile(archives[0]) as archive:
            self.assertFalse(
                [name for name in archive.namelist() if "pycache" in name or name.endswith(".pyc")]
            )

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

    def test_archive_members_follow_posix_path_order(self):
        # Member order must be the case-sensitive POSIX path order. Comparing Path objects
        # is case-insensitive on Windows, where `agents/openai.yaml` then precedes `LICENSE`
        # and the same tree produces a different archive than on Linux.
        (self.skill / "agents").mkdir()
        (self.skill / "agents/openai.yaml").write_text(
            "interface:\n"
            '  default_prompt: "$example-skill review this package"\n'
            '  short_description: "Validate one example skill package."\n',
            encoding="utf-8",
        )
        output = self.make_output("dist")
        archives = build_packages(self.root, output)
        with zipfile.ZipFile(archives[0]) as archive:
            names = archive.namelist()
        self.assertEqual(sorted(names), names)
        self.assertLess(
            names.index("example-skill/LICENSE"), names.index("example-skill/agents/openai.yaml")
        )
        self.assertEqual("example-skill/LICENSE", names[0])

    def test_archive_members_are_stored(self):
        # Deflate bytes differ between zlib and zlib-ng (the official Windows Python 3.14),
        # so stored members are the only way to get identical archives on every runner.
        output = self.make_output("dist")
        archives = build_packages(self.root, output)
        with zipfile.ZipFile(archives[0]) as archive:
            for info in archive.infolist():
                with self.subTest(name=info.filename):
                    self.assertEqual(zipfile.ZIP_STORED, info.compress_type)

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

    def test_link_to_hidden_entry_prevents_distribution(self):
        # A link into a hidden directory resolves on disk but not in the archive. The build
        # must refuse at the source, not fail later with a misleading missing-target message.
        (self.skill / "references/.internal").mkdir()
        (self.skill / "references/.internal/guide.md").write_text("# Guide\n", encoding="utf-8")
        (self.skill / "SKILL.md").write_text(
            "---\nname: example-skill\ndescription: Example skill\nlicense: Apache-2.0\n---\n"
            "\nRead [guide](references/.internal/guide.md).\n",
            encoding="utf-8",
        )
        (self.skill / "references/example.md").unlink()
        output = self.root / "dist"
        with self.assertRaises(ValueError) as caught:
            build_packages(self.root, output)
        self.assertTrue(
            str(caught.exception).startswith("Invalid source packages"),
            f"unexpected message: {caught.exception}",
        )
        self.assertIn("link target is a hidden entry and is not distributed", str(caught.exception))
        self.assertFalse(list(output.glob("*.zip")))

    def write_package_github_notes(self):
        """A package-local `.github` holding a document with a broken link."""
        (self.skill / ".github").mkdir()
        (self.skill / ".github/notes.md").write_text(
            "Read [g](../references/gone.md).\n", encoding="utf-8"
        )

    def test_package_github_directory_is_not_distributed(self):
        # `.github` is kept for the repository root only. Inside a package it is a hidden
        # directory like any other: its files must not enter the archive, and it must not be
        # reported as unreferenced either. This pins both non-scanning call sites.
        self.write_package_github_notes()
        output = self.root / "dist"
        archives = build_packages(self.root, output)
        self.assertEqual(["example-skill.zip"], [path.name for path in archives])
        with zipfile.ZipFile(archives[0]) as archive:
            names = archive.namelist()
        self.assertFalse([name for name in names if ".github" in name])
        self.assertFalse([name for name in names if "notes.md" in name])
        self.assertFalse(
            any("unreferenced" in error and ".github" in error for error in validate(self.root))
        )

    def test_package_github_documents_are_not_scanned(self):
        # The broken link inside the package-local `.github` is never read, because that
        # directory is not part of the document scan. Pins the depth of the root exception.
        self.write_package_github_notes()
        self.assertEqual([], validate(self.root))

    def test_hidden_files_stay_out_of_the_archive(self):
        (self.skill / ".DS_Store").write_bytes(b"\x00\x01artifact")
        (self.skill / "references/.#details.md").write_bytes(b"lock file\n")
        output = self.root / "dist"
        archives = build_packages(self.root, output)
        with zipfile.ZipFile(archives[0]) as archive:
            names = archive.namelist()
        self.assertIn("example-skill/references/example.md", names)
        self.assertFalse([name for name in names if ".DS_Store" in name or ".#details" in name])

    def test_hidden_skill_directory_is_not_a_package(self):
        # A draft package is not a package: it must neither fail validation because its own
        # links are unfinished nor be silently shipped inside the distribution archive.
        draft = self.root / ".draft"
        (draft / "references").mkdir(parents=True)
        (draft / "SKILL.md").write_text(
            "---\nname: draft\ndescription: Draft skill\nlicense: Apache-2.0\n---\n\n"
            "Read [absent](references/absent.md).\n",
            encoding="utf-8",
        )
        (draft / "references/orphan.md").write_text("# Orphan\n", encoding="utf-8")
        output = self.root / "dist"
        self.assertEqual([], validate(self.root))
        archives = build_packages(self.root, output)
        self.assertEqual(["example-skill.zip"], [path.name for path in archives])
        for archive_path in archives:
            with zipfile.ZipFile(archive_path) as archive:
                self.assertFalse(
                    [name for name in archive.namelist() if name.startswith(".draft/")]
                )
        self.assertFalse((output / "SHA256SUMS").read_text(encoding="utf-8").count("draft"))


if __name__ == "__main__":
    unittest.main()
