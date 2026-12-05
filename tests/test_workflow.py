# SPDX-License-Identifier: Apache-2.0
"""Guard the Git whitespace check used by the push workflow."""

import hashlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

ZERO_SHA = "0" * 40
WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "validate.yml"


def load_workflow():
    """Parse the workflow; the top-level `on` key arrives as the boolean True from YAML 1.1."""
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return workflow, workflow.get(True, workflow.get("on"))


def find_bash():
    """Locate a usable POSIX bash;  on PATH may be the WSL stub on Windows.

    The System32  is the WSL launcher: without a distribution it prints a
    UTF-16 help text and exits, which would fail every script-execution test on a
    runner that has Git for Windows installed. Prefer the Git Bash executable then.
    """
    exe = shutil.which("bash")
    if exe and "system32" not in exe.lower().replace("\\", "/"):
        return exe
    for candidate in (
        Path("C:/Program Files/Git/bin/bash.exe"),
        Path("C:/Program Files/Git/usr/bin/bash.exe"),
        Path("C:/Program Files (x86)/Git/bin/bash.exe"),
    ):
        if candidate.is_file():
            return str(candidate)
    return exe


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


def check_reachable_whitespace(root):
    """Check every commit reachable from HEAD, the way the workflow fallback does."""
    commits = run_git(root, "rev-list", "HEAD").stdout.split()
    reports = [
        subprocess.run(
            ["git", "diff-tree", "--no-commit-id", "-m", "--check", "--root", "-r", commit],
            cwd=root,
            capture_output=True,
            text=True,
        )
        for commit in commits
    ]
    return subprocess.CompletedProcess(
        args=["git", "diff-tree"],
        returncode=0 if all(report.returncode == 0 for report in reports) else 1,
        stdout="".join(report.stdout for report in reports),
        stderr="".join(report.stderr for report in reports),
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
        # New branch or force push: no trustworthy base, so check every commit of the push.
        return check_reachable_whitespace(root)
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
        # Whitespace introduced by an early commit of the push, untouched by later ones, is
        # invisible to `diff-tree ... HEAD`; only the per-commit scan of history finds it.
        root = self.create_repo()
        self.commit_file(root, "base.txt", "base\n", "root")
        self.commit_file(root, "a.txt", "trailing   \n", "introduces whitespace")
        self.commit_file(root, "b.txt", "b\n", "later commit")
        self.assertEqual(0, check_tip_whitespace(root).returncode)
        for base in ("", ZERO_SHA, "0123456789abcdef0123456789abcdef01234567"):
            with self.subTest(base=base):
                result = check_pushed_whitespace(root, base)
                self.assertNotEqual(0, result.returncode)
                self.assertIn("a.txt", result.stdout)


class TriggerDefinitionTests(unittest.TestCase):
    """Every update of a PR branch already runs `pull_request`; a second run per update is waste."""

    def test_push_runs_for_main_only_and_pull_requests_still_run(self):
        _, trigger = load_workflow()
        self.assertEqual({"branches": ["main"]}, trigger["push"])
        self.assertIn("pull_request", trigger)


class CheckoutDefinitionTests(unittest.TestCase):
    def test_checkout_defaults_to_the_merge_ref_without_a_ref_override(self):
        # Without `ref`, `pull_request` events check out refs/pull/<n>/merge: the result of
        # merging the PR into the base, which is what a required check must cover. A `push`
        # event still checks out github.sha. fetch-depth stays 0 for the range checks.
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        steps = workflow["jobs"]["validate"]["steps"]
        step = next(s for s in steps if str(s.get("uses", "")).startswith("actions/checkout@"))
        self.assertNotIn("ref", step)
        self.assertNotIn("ref", step["with"])
        self.assertEqual(0, step["with"]["fetch-depth"])


class ReproducibilityJobTests(unittest.TestCase):
    def test_summary_job_compares_every_matrix_leg(self):
        # Fixed metadata only pays off if CI proves it: one job must collect the four legs'
        # SHA256SUMS and diff them, which needs `actions: read` to list the run's artifacts.
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        job = workflow["jobs"]["identical"]
        self.assertEqual({"actions": "read"}, job["permissions"])
        self.assertEqual("validate", job["needs"])
        steps = job["steps"]
        compare = next(s for s in steps if "SHA256SUMS" in s.get("run", ""))
        download = next(
            s for s in steps if str(s.get("uses", "")).startswith("actions/download-artifact@")
        )
        self.assertEqual("skills-*", download["with"]["pattern"])
        # The exact command, not the word "diff": the error text "differs" would satisfy that.
        self.assertIn('diff -u "${legs[0]}/SHA256SUMS" "$leg/SHA256SUMS"', compare["run"])

    def run_compare_step(self, legs):
        """Execute the summary step's own script against fake downloaded artifacts."""
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        script = next(s for s in workflow["jobs"]["identical"]["steps"] if "run" in s)["run"]
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for name, (archive, sums) in legs.items():
            leg = root / "artifacts" / name
            leg.mkdir(parents=True)
            (leg / "a.zip").write_bytes(archive)
            (leg / "SHA256SUMS").write_text(sums, encoding="utf-8", newline="\n")
        (root / "_step.sh").write_text(script, encoding="utf-8", newline="\n")
        return subprocess.run([find_bash(), "_step.sh"], cwd=root, capture_output=True, text=True)

    def test_summary_step_checks_archives_against_their_manifest(self):
        # Four identical manifests are not enough: a leg whose archive no longer matches
        # the manifest beside it must fail the job too.
        if shutil.which("sha256sum") is None:
            self.skipTest("sha256sum is not available")
        good = b"archive"
        sums = f"{hashlib.sha256(good).hexdigest()}  a.zip\n"
        legs = {f"skills-{i}": (good, sums) for i in range(4)}
        result = self.run_compare_step(legs)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

        legs["skills-3"] = (b"tampered", sums)
        result = self.run_compare_step(legs)
        self.assertNotEqual(0, result.returncode, result.stdout)
        self.assertIn("skills-3/ archives do not match its SHA256SUMS", result.stdout)


class PermissionDefinitionTests(unittest.TestCase):
    def test_jobs_receive_only_the_permissions_they_use(self):
        # Nothing at the workflow level: a new job starts with no token scopes, and a
        # compromised step in one job cannot use a scope only another job needed.
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        self.assertEqual({}, workflow["permissions"])
        self.assertEqual({"contents": "read"}, workflow["jobs"]["validate"]["permissions"])
        self.assertEqual({"actions": "read"}, workflow["jobs"]["identical"]["permissions"])
        for name, job in workflow["jobs"].items():
            with self.subTest(job=name):
                self.assertIn("timeout-minutes", job)

    def test_checkout_does_not_persist_the_token(self):
        # The validate job installs packages and runs PR code after checkout; a token left
        # in .git/config would be readable by every one of those steps.
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        for name, job in workflow["jobs"].items():
            for step in job["steps"]:
                if str(step.get("uses", "")).startswith("actions/checkout@"):
                    with self.subTest(job=name):
                        self.assertIs(False, step["with"]["persist-credentials"])


class PushStepDefinitionTests(unittest.TestCase):
    """Read the workflow itself, so a regression cannot hide behind a copied shell script."""

    def test_push_step_checks_the_pushed_range(self):
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        steps = workflow["jobs"]["validate"]["steps"]
        step = next(s for s in steps if s.get("name") == "Check pushed diff whitespace")
        self.assertEqual("bash", step["shell"])
        script = step["run"]
        self.assertIn("github.event.before", script)
        self.assertIn('git diff --check "$base...HEAD"', script)
        self.assertIn("git rev-list HEAD", script)
        self.assertNotIn("git diff-tree -m --check --root -r HEAD", script)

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

    def step_by_name(self, name):
        workflow, _ = load_workflow()
        steps = workflow["jobs"]["validate"]["steps"]
        return next(s for s in steps if s.get("name") == name)

    def run_yaml_script(self, root, name, base_sha):
        """Execute the workflow step's own `run` script, with expressions substituted.

        Running the YAML text (not a Python re-implementation) means disabling a step
        with `if:` or replacing its script with a stub fails these tests: what is under
        test is exactly what CI will execute.
        """
        script = self.step_by_name(name)["run"]
        script = script.replace("${{ github.event.pull_request.base.sha }}", base_sha)
        script = script.replace("${{ github.event.before }}", base_sha)
        script_file = Path(root) / "_workflow_step.sh"
        # newline="\n": the default Windows translation would turn the script's `\`
        # continuations into `\<CR>`, a syntax error for bash.
        script_file.write_text(script, encoding="utf-8", newline="\n")
        # 相对文件名 + cwd：Windows 绝对路径传给 bash 会吃掉反斜杠。
        # Windows 上裸  可能解析到 System32 的 WSL 占位程序（无发行版时直接退出），
        # 所以先显式定位 Git Bash 的 bash。
        return subprocess.run(
            [find_bash(), "_workflow_step.sh"],
            cwd=root,
            capture_output=True,
            text=True,
        )

    def test_pull_request_step_executes_the_real_script(self):
        root = self.create_repo()
        self.commit_file(root, "base.txt", "base\n", "base")
        base = run_git(root, "rev-parse", "HEAD").stdout.strip()
        self.commit_file(root, "pr.txt", "trailing   \n", "pr whitespace")
        result = self.run_yaml_script(root, "Check pull request diff whitespace", base)
        self.assertNotEqual(0, result.returncode, result.stdout)
        self.assertIn("pr.txt", result.stdout)

        self.commit_file(root, "pr.txt", "trailing\n", "fix whitespace")
        result = self.run_yaml_script(root, "Check pull request diff whitespace", base)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_push_step_executes_the_real_script(self):
        root = self.create_repo()
        self.commit_file(root, "base.txt", "base\n", "base")
        base = run_git(root, "rev-parse", "HEAD").stdout.strip()
        self.commit_file(root, "a.txt", "trailing   \n", "introduces whitespace")
        self.commit_file(root, "b.txt", "b\n", "later commit")
        # The tip commit is clean: only the full-range script finds the earlier damage.
        result = self.run_yaml_script(root, "Check pushed diff whitespace", base)
        self.assertNotEqual(0, result.returncode, result.stdout)
        self.assertIn("a.txt", result.stdout)

    def test_whitespace_steps_keep_their_event_conditions(self):
        # Replacing a step's `if:` with `false` (or dropping the condition) silently
        # disables the check in CI; the conditions are part of the contract.
        pr = self.step_by_name("Check pull request diff whitespace")
        push = self.step_by_name("Check pushed diff whitespace")
        self.assertEqual("github.event_name == 'pull_request'", pr["if"])
        self.assertEqual("github.event_name == 'push'", push["if"])


class ConcurrencyDefinitionTests(unittest.TestCase):
    def test_cancel_in_progress_only_applies_to_pull_requests(self):
        # Cancelling an earlier direct push to main would skip the whitespace scan of
        # its range; only PR re-runs are safe to cancel.
        workflow, _ = load_workflow()
        concurrency = workflow.get("concurrency", {})
        self.assertEqual(
            "${{ github.event_name == 'pull_request' }}",
            concurrency.get("cancel-in-progress"),
        )


if __name__ == "__main__":
    unittest.main()
