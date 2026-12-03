# SPDX-License-Identifier: Apache-2.0
"""Run the web-service shell scripts against temporary projects and stand-in binaries."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "py2rust" / "scripts" / "web-service"
FAKE_DOCKER = '#!/bin/sh\nprintf "%s\\n" "$@" > "$FAKE_DOCKER_ARGS"\n'
# Health probes ask for the status code only; case requests ask for the full response.
FAKE_CURL = """#!/bin/sh
for arg in "$@"; do
  if [ "$arg" = "%{http_code}" ]; then printf 200; exit 0; fi
done
printf 'HTTP/1.1 200 OK\\r\\ncontent-type: application/json\\r\\n\\r\\n{"ok":true}'
"""


def write_executable(path, text):
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def base_env(bin_dir):
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "FSC_PYTHON": sys.executable,
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUTF8": "1",
    }
    for name in (
        "FSC_RS_ROOT",
        "FSC_CRATE",
        "FSC_CASES_DIR",
        "FSC_RECORDED_DIR",
        "FSC_ENV_FILE",
        "FSC_PRE_BUILD_HOOK",
        "FSC_BIND",
        "FSC_PORT",
        "FSC_EXEMPT",
        "FSC_MAX_LINES",
        "FSC_RUSTUP_VOLUME",
        "PWD",
    ):
        env.pop(name, None)
    return env


@unittest.skipIf(os.name == "nt" or shutil.which("bash") is None, "needs a POSIX bash")
class ParityShellTest(unittest.TestCase):
    def test_runs_every_step_with_fsc_rs_root_unset(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            write_executable(bin_dir / "curl", FAKE_CURL)
            project = root / "rs"
            shutil.copytree(SCRIPTS, project / "scripts")
            cases = project / "crates" / "app" / "tests" / "parity" / "cases"
            cases.mkdir(parents=True)
            (cases / "c1.json").write_text(
                json.dumps({"name": "c1", "path": "/x", "expected_status": 200}), "utf-8"
            )
            result = subprocess.run(
                ["bash", str(project / "scripts" / "parity.sh")],
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=base_env(bin_dir),
                cwd=project,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("c1 (expect 200) saved", result.stdout)
            self.assertIn("契约对齐", result.stdout)


@unittest.skipIf(os.name == "nt" or shutil.which("bash") is None, "needs a POSIX bash")
class VerifyDockerShellTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        write_executable(bin_dir / "docker", FAKE_DOCKER)
        (self.root / "rs").mkdir()
        self.args_file = self.root / "docker-args"
        self.env = base_env(bin_dir)
        self.env.update(
            {
                "FAKE_DOCKER_ARGS": str(self.args_file),
                "FSC_RS_ROOT": str(self.root / "rs"),
                "FSC_DOCKER_IMAGE": "rust:1.82-slim",
                "FSC_MIN_FREE_GB": "0",
            }
        )

    def run_script(self, action="check", **extra_env):
        return subprocess.run(
            ["bash", str(SCRIPTS / "verify-docker.sh"), action],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**self.env, **extra_env},
            cwd=self.root,
            check=False,
        )

    def docker_args(self):
        return self.args_file.read_text(encoding="utf-8").splitlines()

    def env_mount(self):
        args = self.docker_args()
        mounts = [args[i + 1] for i, arg in enumerate(args) if arg == "-v"]
        return next(m for m in mounts if m.endswith(":/tmp/app.env:ro"))

    def write_env_file(self, relative):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("DATABASE_URI=postgres://u:p@localhost:5432/db\n", encoding="utf-8")
        return path

    def test_hook_failure_reports_the_hook_exit_code(self):
        env_file = self.write_env_file("app.env")
        result = self.run_script(FSC_ENV_FILE=str(env_file), FSC_PRE_BUILD_HOOK="sh -c 'exit 3'")
        self.assertEqual(result.returncode, 1)
        self.assertIn("FSC_PRE_BUILD_HOOK 退出码 3", result.stderr)
        self.assertFalse(self.args_file.exists())

    def test_relative_env_file_is_mounted_by_absolute_path(self):
        env_file = self.write_env_file("py/app.env")
        result = self.run_script(FSC_ENV_FILE="py/app.env")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.env_mount(), f"{env_file}:/tmp/app.env:ro")

    def test_backslash_drive_path_is_normalised(self):
        # A directory literally named `C:` stands in for the drive, so the
        # backslash form resolves on any POSIX shell.
        env_file = self.write_env_file("C:/proj/app.env")
        result = self.run_script(FSC_ENV_FILE="C:\\proj\\app.env")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.env_mount(), f"{env_file}:/tmp/app.env:ro")

    def test_missing_env_file_fails_before_docker(self):
        result = self.run_script(FSC_ENV_FILE=str(self.root / "missing.env"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("FSC_ENV_FILE 不存在", result.stderr)
        self.assertFalse(self.args_file.exists())

    def test_serve_uses_fsc_bind_when_set(self):
        env_file = self.write_env_file("app.env")
        result = self.run_script("serve", FSC_ENV_FILE=str(env_file))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("FSC_BIND=0.0.0.0:18080 cargo run", self.docker_args()[-1])

        result = self.run_script("serve", FSC_ENV_FILE=str(env_file), FSC_BIND="127.0.0.1:18080")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("FSC_BIND=127.0.0.1:18080 cargo run", self.docker_args()[-1])


@unittest.skipIf(os.name == "nt" or shutil.which("bash") is None, "needs a POSIX bash")
class LintStructureShellTest(unittest.TestCase):
    def run_lint(self, files, exempt):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "crates" / "app" / "src"
            for relative, lines in files.items():
                path = src / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("// x\n" * lines, encoding="utf-8")
            env = base_env(root)
            env["FSC_EXEMPT"] = exempt
            return subprocess.run(
                ["bash", str(SCRIPTS / "lint_structure.sh")],
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env,
                cwd=root,
                check=False,
            )

    def test_line_limit_keeps_paths_with_spaces_whole(self):
        files = {"my dir/big file.rs": 900, "my other.rs": 900}
        # A path with spaces is registered on its own line.
        result = self.run_lint(files, exempt="my dir/big file.rs\n")
        self.assertIn("WARN: 已登记豁免 900 行 crates/app/src/my dir/big file.rs", result.stdout)
        self.assertIn("FAIL: 超线 900 行 crates/app/src/my other.rs", result.stdout)
        self.assertEqual(result.returncode, 1)

        # Space-separated, the same value names three paths, none of which exists.
        result = self.run_lint(files, exempt="my dir/big file.rs")
        self.assertIn("FAIL: 超线 900 行 crates/app/src/my dir/big file.rs", result.stdout)
        self.assertNotIn("已登记豁免", result.stdout)

    def test_space_separated_exemptions_match_whole_paths(self):
        result = self.run_lint({"a.rs": 900, "big/a.rs": 900, "b.rs": 900}, exempt="big/a.rs b.rs")
        self.assertIn("WARN: 已登记豁免 900 行 crates/app/src/big/a.rs", result.stdout)
        self.assertIn("WARN: 已登记豁免 900 行 crates/app/src/b.rs", result.stdout)
        self.assertIn("FAIL: 超线 900 行 crates/app/src/a.rs", result.stdout)


if __name__ == "__main__":
    unittest.main()
