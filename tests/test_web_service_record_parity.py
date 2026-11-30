# SPDX-License-Identifier: Apache-2.0
"""Freeze and check a parity baseline the way `parity.sh --replay` does, without FSC_PY_REF."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "py2rust"
    / "scripts"
    / "web-service"
    / "record_parity_py.py"
)


class RecordParityWithoutPythonSideTest(unittest.TestCase):
    def run_script(self, root, *args):
        env = {
            **os.environ,
            "FSC_RS_ROOT": str(root),
            "PYTHONUTF8": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        for name in ("FSC_PY_REF", "FSC_ENV_FILE", "FSC_CRATE", "FSC_CASES_DIR"):
            env.pop(name, None)
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            check=False,
        )

    def test_record_and_check_need_only_the_rust_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "rs"
            cases = root / "crates" / "app" / "tests" / "parity" / "cases"
            cases.mkdir(parents=True)
            (cases / "c1.json").write_text(
                json.dumps({"name": "c1", "path": "/x", "expected_status": 200}), "utf-8"
            )
            fingerprint = self.run_script(root, "fingerprint")
            self.assertEqual(fingerprint.returncode, 0, fingerprint.stderr)

            run = root / "output" / "parity" / "20260101-000000"
            run.mkdir(parents=True)
            (run / "run.json").write_text(fingerprint.stdout, encoding="utf-8")
            (run / "c1.py.txt").write_text("HTTP/1.1 200 OK\n\n{}", encoding="utf-8")

            record = self.run_script(root, "record", "--from-run", str(run))
            self.assertEqual(record.returncode, 0, record.stdout + record.stderr)
            manifest = json.loads(
                (root / "output" / "parity" / "recordings" / "manifest.json").read_text("utf-8")
            )
            self.assertTrue(manifest["db_fingerprint"].startswith("unavailable:"))

            check = self.run_script(root, "check")
            self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
            self.assertIn("OK 基线有效", check.stdout)


if __name__ == "__main__":
    unittest.main()
