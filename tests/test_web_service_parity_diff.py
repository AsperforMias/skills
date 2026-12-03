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

    # ---- 差异检测负向覆盖：任何一类差异都必须能被报表发现，退出码非 0 ----

    COOKIE_PY = (
        "HTTP/1.1 200 OK\ncontent-type: application/json\n"
        'set-cookie: a=1\nset-cookie: s=X\n\n{"id":1}'
    )
    COOKIE_RS = (
        "HTTP/1.1 200 OK\ncontent-type: application/json\n"
        'set-cookie: b=2\nset-cookie: s=X\n\n{"id":1}'
    )

    def test_duplicate_set_cookie_difference_detected(self):
        self.case("c1")
        self.response("c1", "py", self.COOKIE_PY)
        self.response("c1", "rs", self.COOKIE_RS)
        result = self.run_diff()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("header set-cookie: 值不一致（不打印 cookie 值）", result.stdout)
        self.assertNotIn("PASS (A=0)", result.stdout)

    def test_identical_duplicate_set_cookie_passes(self):
        self.case("c1")
        self.response("c1", "py", self.COOKIE_PY)
        self.response("c1", "rs", self.COOKIE_PY)
        result = self.run_diff()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("| c1 | 200 | 200 | 0 | PASS (A=0) |", result.stdout)

    def test_key_order_difference_detected(self):
        self.case("c1")
        self.response("c1", "py", OK_JSON.replace('{"data":{"id":1}}', '{"id":1,"name":"x"}'))
        self.response("c1", "rs", OK_JSON.replace('{"data":{"id":1}}', '{"name":"x","id":1}'))
        result = self.run_diff()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("键顺序不一致", result.stdout)
        self.assertNotIn("PASS (A=0)", result.stdout)

    def test_key_order_ignorable_by_case(self):
        case = {"name": "c1", "path": "/x", "expected_status": 200, "ignore_key_order": True}
        (self.cases / "c1.json").write_text(json.dumps(case), encoding="utf-8")
        self.response("c1", "py", OK_JSON.replace('{"data":{"id":1}}', '{"id":1,"name":"x"}'))
        self.response("c1", "rs", OK_JSON.replace('{"data":{"id":1}}', '{"name":"x","id":1}'))
        result = self.run_diff()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("| c1 | 200 | 200 | 0 | PASS (A=0) |", result.stdout)

    def test_body_value_change_detected(self):
        self.case("c1")
        self.response("c1", "py")
        self.response("c1", "rs", OK_JSON.replace('{"id":1}}', '{"id":2}}'))
        result = self.run_diff()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("值不一致", result.stdout)
        self.assertNotIn("PASS (A=0)", result.stdout)

    def test_status_change_detected(self):
        self.case("c1")
        self.response("c1", "py")
        self.response("c1", "rs", OK_JSON.replace("HTTP/1.1 200", "HTTP/1.1 500"))
        result = self.run_diff()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("status: py=200 rs=500 期望=200", result.stdout)

    def test_meaningful_header_change_detected(self):
        self.case("c1")
        self.response("c1", "py")
        self.response(
            "c1",
            "rs",
            OK_JSON.replace(
                "content-type: application/json", "content-type: application/json\nlocation: /a"
            ),
        )
        result = self.run_diff()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("header location:", result.stdout)

    def test_ignore_headers_is_case_insensitive(self):
        case = {"name": "c1", "path": "/x", "expected_status": 200, "ignore_headers": ["Location"]}
        (self.cases / "c1.json").write_text(json.dumps(case), encoding="utf-8")
        self.response("c1", "py")
        self.response(
            "c1",
            "rs",
            OK_JSON.replace(
                "content-type: application/json", "content-type: application/json\nlocation: /a"
            ),
        )
        result = self.run_diff()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("| c1 | 200 | 200 | 0 | PASS (A=0) |", result.stdout)

    def test_non_json_body_bytes_difference_detected(self):
        self.case("c1")
        self.response("c1", "py")
        (self.run_dir / "c1.py.txt").write_bytes(
            b"HTTP/1.1 200 OK\ncontent-type: text/plain\n\nok\xff"
        )
        (self.run_dir / "c1.rs.txt").write_bytes(b"HTTP/1.1 200 OK\ncontent-type: text/plain\n\nok")
        result = self.run_diff()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("值不一致", result.stdout)

    def test_non_json_body_equal_length_bytes_difference_detected(self):
        self.case("c1")
        head = b"HTTP/1.1 200 OK\ncontent-type: application/octet-stream\n\n"
        (self.run_dir / "c1.py.txt").write_bytes(head + b"ok\xff")
        (self.run_dir / "c1.rs.txt").write_bytes(head + b"ok\xfe")
        result = self.run_diff()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("body: 值不一致", result.stdout)
        self.assertNotIn("PASS (A=0)", result.stdout)

    def test_identical_non_utf8_bodies_pass(self):
        self.case("c1")
        raw = b"HTTP/1.1 200 OK\ncontent-type: application/octet-stream\n\nok\xff"
        (self.run_dir / "c1.py.txt").write_bytes(raw)
        (self.run_dir / "c1.rs.txt").write_bytes(raw)
        result = self.run_diff()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("| c1 | 200 | 200 | 0 | PASS (A=0) |", result.stdout)

    COOKIE_JOINED = (
        'HTTP/1.1 200 OK\ncontent-type: application/json\nset-cookie: a=1, s=X\n\n{"id":1}'
    )

    def test_python_side_joined_duplicate_headers_pass(self):
        # httpx `headers.items()` joins repeated headers; older recordings have that shape.
        self.case("c1")
        self.response("c1", "py", self.COOKIE_JOINED)
        self.response("c1", "rs", self.COOKIE_PY)
        result = self.run_diff()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("| c1 | 200 | 200 | 0 | PASS (A=0) |", result.stdout)

    def test_python_side_joined_headers_with_other_values_fail(self):
        self.case("c1")
        self.response("c1", "py", self.COOKIE_JOINED)
        self.response("c1", "rs", self.COOKIE_RS)
        result = self.run_diff()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("header set-cookie: 值不一致（不打印 cookie 值）", result.stdout)

    def test_rust_side_joined_headers_fail(self):
        # A Rust service that merges Set-Cookie lines breaks browsers; that stays a difference.
        self.case("c1")
        self.response("c1", "py", self.COOKIE_PY)
        self.response("c1", "rs", self.COOKIE_JOINED)
        result = self.run_diff()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("header set-cookie: 值不一致（不打印 cookie 值）", result.stdout)

    def test_key_order_hint_points_at_ignore_key_order(self):
        self.case("c1")
        self.response("c1", "py", OK_JSON.replace('{"data":{"id":1}}', '{"id":1,"name":"x"}'))
        self.response("c1", "rs", OK_JSON.replace('{"data":{"id":1}}', '{"name":"x","id":1}'))
        result = self.run_diff()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("`ignore_key_order`", result.stdout)
        self.assertNotIn("`unordered_arrays`", result.stdout)

    def test_array_order_hint_points_at_unordered_arrays(self):
        self.case("c1")
        self.response("c1", "py", OK_JSON.replace('{"data":{"id":1}}', '{"ids":[1,2]}'))
        self.response("c1", "rs", OK_JSON.replace('{"data":{"id":1}}', '{"ids":[2,1]}'))
        result = self.run_diff()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("`unordered_arrays`", result.stdout)
        self.assertNotIn("`ignore_key_order`", result.stdout)


if __name__ == "__main__":
    unittest.main()
