# SPDX-License-Identifier: Apache-2.0
"""Run the web-service select_tests.py against a throwaway git repository."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1] / "py2rust" / "scripts" / "web-service" / "select_tests.py"
)
FILES = (
    "crates/app/tests/user_test.rs",
    "crates/app/tests/order_test.rs",
    "crates/app/tests/golden/user_list.json",
    "crates/app/tests/parity/cases/user_list.json",
    "crates/app/migrations/001_init.sql",
    "crates/app/README.md",
    "crates/app/src/routes/user/list.rs",
)


class SelectTestsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "rs"
        for rel in FILES:
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("v1\n", encoding="utf-8")
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "init")
        self.test_map = Path(self.tmp.name) / "map.json"
        self.test_map.write_text(json.dumps({"user": ["user_test"]}), encoding="utf-8")

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)

    def change(self, *rels):
        for rel in rels:
            with open(self.root / rel, "a", encoding="utf-8") as f:
                f.write("v2\n")

    def select(self):
        env = {
            **os.environ,
            "FSC_RS_ROOT": str(self.root),
            "FSC_TEST_MAP": str(self.test_map),
            "PYTHONUTF8": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        env.pop("FSC_CRATE", None)
        result = subprocess.run(
            [sys.executable, str(SCRIPT)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_mapped_domain_selects_its_suite(self):
        self.change("crates/app/src/routes/user/list.rs")
        self.assertEqual(self.select(), "user_test")

    def test_parity_case_and_docs_do_not_widen_the_selection(self):
        self.change(
            "crates/app/src/routes/user/list.rs",
            "crates/app/tests/parity/cases/user_list.json",
            "crates/app/README.md",
        )
        self.assertEqual(self.select(), "user_test")

    def test_golden_change_runs_everything(self):
        self.change("crates/app/src/routes/user/list.rs", "crates/app/tests/golden/user_list.json")
        self.assertEqual(self.select(), "ALL (全量)")

    def test_crate_file_outside_src_and_tests_runs_everything(self):
        self.change("crates/app/src/routes/user/list.rs", "crates/app/migrations/001_init.sql")
        self.assertEqual(self.select(), "ALL (全量)")

    def test_workspace_root_sql_runs_everything(self):
        self.git("add", "-A")  # 保持工作区干净基线，仅新增未跟踪文件
        (self.root / "migrations").mkdir(exist_ok=True)
        (self.root / "migrations" / "0001_init.sql").write_text("v1\n", encoding="utf-8")
        self.assertEqual(self.select(), "ALL (全量)")

    def test_untracked_crate_sql_runs_everything(self):
        (self.root / "crates" / "app" / "migrations").mkdir(parents=True, exist_ok=True)
        (self.root / "crates" / "app" / "migrations" / "0002.sql").write_text(
            "v1\n", encoding="utf-8"
        )
        # 未跟踪文件 git diff 不列出，但必须影响选择：crate 内迁移回落全量。
        self.assertEqual(self.select(), "ALL (全量)")

    def test_non_ascii_untracked_path_selects_normally(self):
        (self.root / "crates" / "app" / "src" / "routes" / "user").mkdir(
            parents=True, exist_ok=True
        )
        # core.quotepath 会把非 ASCII 路径加引号；quotepath=off + -z 下应正常定向。
        (self.root / "crates" / "app" / "src" / "routes" / "user" / "列表.rs").write_text(
            "v1\n", encoding="utf-8"
        )
        self.assertEqual(self.select(), "user_test")

    def test_git_failure_names_the_command_and_its_message(self):
        env = {
            **os.environ,
            "FSC_RS_ROOT": str(self.root),
            "FSC_TEST_MAP": str(self.test_map),
            "PYTHONUTF8": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        env.pop("FSC_CRATE", None)
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--since", "no-such-ref"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            check=False,
        )
        self.assertIn(
            "WARN: git 失败（diff --name-only no-such-ref..HEAD -z）：fatal:", result.stderr
        )
        self.assertNotIn("b'", result.stderr)
        self.assertEqual(result.stdout.strip(), "ALL (全量)")


if __name__ == "__main__":
    unittest.main()
