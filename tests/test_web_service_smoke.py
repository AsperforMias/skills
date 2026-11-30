# SPDX-License-Identifier: Apache-2.0
"""Smoke-test the scripts shipped with the py2rust web-service profile.

The scripts are copied into a target project and read their paths from FSC_* variables,
so each entrypoint runs against an empty temporary project: an import error, a syntax
error or a broken argument parser fails here instead of in a user's migration.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROFILE = Path(__file__).resolve().parents[1] / "py2rust"
SCRIPTS = PROFILE / "scripts" / "web-service"
ARGPARSE_ENTRYPOINTS = (
    "export_contract.py",
    "preflight.py",
    "record_parity_py.py",
    "schema_lint.py",
    "select_tests.py",
    "track_round.py",
    "verify_artifacts.py",
)


class WebServiceScriptsSmokeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "rs").mkdir()
        (self.root / "py").mkdir()
        self.env = {
            **os.environ,
            "FSC_RS_ROOT": str(self.root / "rs"),
            "FSC_PY_REF": str(self.root / "py"),
            "PYTHONUTF8": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        for name in ("FSC_CRATE", "FSC_CASES_DIR", "FSC_ENV_FILE"):
            self.env.pop(name, None)

    def run_script(self, name, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPTS / name), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=self.env,
            cwd=self.root,
            check=False,
        )

    def test_every_python_file_compiles(self):
        files = sorted(SCRIPTS.glob("*.py")) + sorted((PROFILE / "assets").rglob("*.py"))
        self.assertTrue(files)
        for path in files:
            with self.subTest(path=path.name):
                compile(path.read_text(encoding="utf-8"), str(path), "exec")

    def test_argparse_entrypoints_print_help(self):
        for name in ARGPARSE_ENTRYPOINTS:
            with self.subTest(script=name):
                result = self.run_script(name, "--help")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("usage:", result.stdout)

    def test_parity_diff_requires_a_run_directory(self):
        result = self.run_script("parity_diff.py")
        self.assertEqual(result.returncode, 2)
        self.assertIn("usage: parity_diff.py", result.stderr)

    def test_parity_multipart_builds_a_body(self):
        case = self.root / "case.json"
        case.write_text(
            json.dumps({"multipart": {"fields": {"a": "1"}, "file": {"filename": "x.txt"}}}),
            encoding="utf-8",
        )
        body = self.root / "case.body"
        result = self.run_script("parity_multipart.py", str(case), str(body))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.startswith("multipart/form-data; boundary="))
        self.assertIn(b'name="a"', body.read_bytes())

        case.write_text(json.dumps({"body": {"a": 1}}), encoding="utf-8")
        self.assertEqual(self.run_script("parity_multipart.py", str(case), str(body)).returncode, 3)

    @unittest.skipIf(os.name == "nt" or shutil.which("bash") is None, "needs a POSIX bash")
    def test_shell_scripts_parse(self):
        scripts = sorted(SCRIPTS.glob("*.sh"))
        self.assertTrue(scripts)
        for path in scripts:
            with self.subTest(script=path.name):
                result = subprocess.run(
                    ["bash", "-n", str(path)], capture_output=True, text=True, check=False
                )
                self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
