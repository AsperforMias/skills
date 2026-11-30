# SPDX-License-Identifier: Apache-2.0
"""Run verify-docker.sh with a stand-in `docker` that records its arguments."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1] / "py2rust" / "scripts" / "web-service" / "verify-docker.sh"
)
FAKE_DOCKER = '#!/bin/sh\nprintf "%s\\n" "$@" > "$FAKE_DOCKER_ARGS"\n'


@unittest.skipIf(os.name == "nt" or shutil.which("bash") is None, "needs a POSIX bash")
class VerifyDockerVolumesTest(unittest.TestCase):
    def run_script(self, **extra_env):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            docker = bin_dir / "docker"
            docker.write_text(FAKE_DOCKER, encoding="utf-8")
            docker.chmod(0o755)
            project = root / "rs"
            project.mkdir()
            env_file = root / "app.env"
            env_file.write_text("DATABASE_URI=postgres://u:p@localhost:5432/db\n", "utf-8")
            args_file = root / "docker-args"
            env = {
                **os.environ,
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "FAKE_DOCKER_ARGS": str(args_file),
                "FSC_RS_ROOT": str(project),
                "FSC_ENV_FILE": str(env_file),
                "FSC_DOCKER_IMAGE": "rust:1.82-slim",
                "FSC_MIN_FREE_GB": "0",
                "FSC_PYTHON": sys.executable,
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            for name in ("FSC_RUSTUP_VOLUME", "FSC_CARGO_HOME_IN", "FSC_RUSTUP_HOME_IN"):
                env.pop(name, None)
            env.update(extra_env)
            result = subprocess.run(
                ["bash", str(SCRIPT), "check"],
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            return args_file.read_text(encoding="utf-8").splitlines()

    @staticmethod
    def mounts(args):
        return [args[i + 1] for i, arg in enumerate(args) if arg == "-v"]

    def test_toolchain_directories_stay_with_the_image(self):
        mounts = self.mounts(self.run_script())
        targets = [m.split(":")[1] for m in mounts]
        self.assertIn("/usr/local/cargo/registry", targets)
        self.assertIn("/usr/local/cargo/git", targets)
        self.assertNotIn("/usr/local/cargo", targets)
        self.assertNotIn("/usr/local/rustup", targets)

    def test_rustup_volume_is_opt_in(self):
        mounts = self.mounts(self.run_script(FSC_RUSTUP_VOLUME="pinned-rustup"))
        self.assertIn("pinned-rustup:/usr/local/rustup", mounts)


if __name__ == "__main__":
    unittest.main()
