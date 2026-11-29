# SPDX-License-Identifier: Apache-2.0
"""Guard the Git whitespace check used by the push workflow."""

import subprocess
import tempfile
import unittest
from pathlib import Path

ZERO_SHA = "0" * 40


def run_git(root, *args):
    return subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )


def check_tip_whitespace(root):
    """The retired check: it only compared HEAD with its parent."""
    return subprocess.run(
        ["git", "diff-tree", "-m", "--check", "--root", "-r", "HEAD"],
        cwd=root,
        capture_output=True,
        text=True,
    )


def commit_exists(root, revision):
    return (
        subprocess.run(
            ["git", "cat-file", "-e", f"{revision}^{{commit}}"],
            cwd=root,
            capture_output=True,
            text=True,
        ).returncode
        == 0
    )


def check_pushed_whitespace(root, base):
    """Mirror the workflow: the whole pushed range, not just its tip commit."""
    if not base or base == ZERO_SHA or not commit_exists(root, base):
        # New branch or force push: check the whole history reachable from HEAD.
        return check_tip_whitespace(root)
    return subprocess.run(
        ["git", "diff", "--check", f"{base}...HEAD"],
        cwd=root,
        capture_output=True,
        text=True,
    )


class WorkflowWhitespaceTests(unittest.TestCase):
    def create_repo(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        run_git(root, "init")
        run_git(root, "config", "user.email", "ci@example.invalid")
        run_git(root, "config", "user.name", "CI")
        return root

    def commit_file(self, root, name, content, message):
        (root / name).write_text(content, encoding="utf-8")
        run_git(root, "add", name)
        run_git(root, "commit", "-m", message)

    def test_root_and_normal_commits_are_checked(self):
        root = self.create_repo()
        self.commit_file(root, "root.txt", "root   \n", "root")
        result = check_pushed_whitespace(root, "")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("root.txt", result.stdout)

        self.commit_file(root, "root.txt", "root\n", "clean root")
        self.commit_file(root, "normal.txt", "normal   \n", "normal")
        result = check_pushed_whitespace(root, "")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("normal.txt", result.stdout)

    def test_merge_commits_are_checked_against_each_parent(self):
        root = self.create_repo()
        self.commit_file(root, "root.txt", "root\n", "root")
        run_git(root, "checkout", "-b", "side")
        self.commit_file(root, "side.txt", "side   \n", "side")
        run_git(root, "checkout", "-")
        run_git(root, "merge", "--no-ff", "side", "-m", "merge")

        result = check_pushed_whitespace(root, "")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("side.txt", result.stdout)

    def test_whole_pushed_range_is_checked(self):
        root = self.create_repo()
        self.commit_file(root, "base.txt", "base\n", "base")
        base = run_git(root, "rev-parse", "HEAD").stdout.strip()
        self.commit_file(root, "a.txt", "trailing   \n", "introduces whitespace")
        self.commit_file(root, "b.txt", "b\n", "later commit")

        # The tip commit is clean, so comparing HEAD with its parent saw nothing to report.
        self.assertEqual(0, check_tip_whitespace(root).returncode)
        result = check_pushed_whitespace(root, base)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("a.txt", result.stdout)

    def test_new_branch_and_unknown_base_fall_back_to_the_whole_history(self):
        root = self.create_repo()
        self.commit_file(root, "root.txt", "root   \n", "root")
        for base in ("", ZERO_SHA, "0123456789abcdef0123456789abcdef01234567"):
            with self.subTest(base=base):
                result = check_pushed_whitespace(root, base)
                self.assertNotEqual(0, result.returncode)
                self.assertIn("root.txt", result.stdout)


if __name__ == "__main__":
    unittest.main()
