# SPDX-License-Identifier: Apache-2.0
"""Run the web-service parity_diff.py against synthetic run directories."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1] / "py2rust" / "scripts" / "web-service" / "parity_diff.py"
)
OK_JSON = 'HTTP/1.1 200 OK\ncontent-type: application/json\n\n{"data":{"id":1}}'


class ParityDiffCoverageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.cases = self.root / "rs" / "crates" / "app" / "tests" / "parity" / "cases"
        self.cases.mkdir(parents=True)
        self.run_dir = self.root / "run"
        self.run_dir.mkdir()

    def case(self, name):
        case = {"name": name, "path": "/x", "expected_status": 200}
        (self.cases / f"{name}.json").write_text(json.dumps(case), encoding="utf-8")

    def response(self, name, side, raw=OK_JSON):
        (self.run_dir / f"{name}.{side}.txt").write_text(raw, encoding="utf-8")

    def run_diff(self):
        env = {
            **os.environ,
            "FSC_RS_ROOT": str(self.root / "rs"),
            "PYTHONUTF8": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        env.pop("FSC_CASES_DIR", None)
        env.pop("FSC_CRATE", None)
        return subprocess.run(
            [sys.executable, str(SCRIPT), str(self.run_dir)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            check=False,
        )

    def test_matching_responses_pass(self):
        self.case("c1")
        self.response("c1", "py")
        self.response("c1", "rs")
        result = self.run_diff()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("| c1 | 200 | 200 | 0 | PASS (A=0) |", result.stdout)

    def test_missing_rust_response_fails(self):
        for name in ("c1", "c2"):
            self.case(name)
            self.response(name, "py")
        self.response("c1", "rs")
        result = self.run_diff()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("| c2 | - | - | - | 缺少 Rust 响应 |", result.stdout)
        self.assertNotIn("契约对齐", result.stdout)

    def test_missing_python_response_fails(self):
        for name in ("c1", "c2"):
            self.case(name)
            self.response(name, "rs")
        self.response("c1", "py")
        result = self.run_diff()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("| c2 | - | - | - | 缺少 Python 响应 |", result.stdout)

    def test_case_without_any_response_fails(self):
        for name in ("c1", "c2"):
            self.case(name)
        self.response("c1", "py")
        self.response("c1", "rs")
        result = self.run_diff()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("| c2 | - | - | - | 缺少响应 |", result.stdout)

    def test_empty_run_directory_lists_every_case(self):
        self.case("c1")
        result = self.run_diff()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("| c1 | - | - | - | 缺少响应 |", result.stdout)

    def test_rust_only_run_lists_missing_python_responses(self):
        self.case("c1")
        self.response("c1", "rs")
        result = self.run_diff()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("| c1 | - | - | - | 缺少 Python 响应 |", result.stdout)

    def test_undefined_response_is_reported_once(self):
        self.case("c1")
        self.response("c1", "py")
        self.response("c1", "rs")
        self.response("stale", "rs")
        result = self.run_diff()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(result.stdout.count("| stale |"), 1, result.stdout)
        self.assertIn("有响应但缺少 case 定义", result.stdout)


if __name__ == "__main__":
    unittest.main()
