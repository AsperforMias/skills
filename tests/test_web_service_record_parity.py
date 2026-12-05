# SPDX-License-Identifier: Apache-2.0
"""Freeze and check a parity baseline the way `parity.sh --replay` does, without FSC_PY_REF."""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "py2rust" / "scripts" / "web-service"
SCRIPT = SCRIPTS / "record_parity_py.py"

# Stand-ins for FastAPI and SQLAlchemy: `testclient` imports both, and the fakes record the
# engine URL and answer every request with a fixed response, so no database is needed.
FAKE_MODULES = {
    "fastapi/__init__.py": "",
    "fastapi/testclient.py": """
class _Response:
    status_code = 200
    headers = [
        ("content-type", "application/json"),
        ("content-disposition", "attachment; filename=new.txt"),
    ]
    text = "{}"
    content = b"{}"


class TestClient:
    def __init__(self, app, raise_server_exceptions=False):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def request(self, method, path, **kwargs):
        return _Response()
""",
    "sqlalchemy/__init__.py": "",
    "sqlalchemy/ext/__init__.py": "",
    "sqlalchemy/ext/asyncio.py": """
import os
from pathlib import Path


def create_async_engine(url, **kwargs):
    Path(os.environ["FAKE_ENGINE_URL_FILE"]).write_text(url, encoding="utf-8")
    return object()


def async_sessionmaker(engine, **kwargs):
    return None
""",
}


def load_config_module():
    spec = importlib.util.spec_from_file_location("ws_config", SCRIPTS / "_config.py")
    module = importlib.util.module_from_spec(spec)
    # Loading writes no bytecode next to the script: a stray `__pycache__` in the skill
    # package would end up in the archive, with a name that differs per Python version.
    previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


class RecordParityWithoutPythonSideTest(unittest.TestCase):
    def run_script(self, root, *args, extra_env=None):
        env = {
            **os.environ,
            "FSC_RS_ROOT": str(root),
            "PYTHONUTF8": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        for name in (
            "FSC_PY_REF",
            "FSC_ENV_FILE",
            "FSC_CRATE",
            "FSC_CASES_DIR",
            "FSC_RECORDED_DIR",
        ):
            env.pop(name, None)
        env.update(extra_env or {})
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

    def test_record_and_check_use_fsc_recorded_dir(self):
        # parity.sh --replay copies the baseline from FSC_RECORDED_DIR, so `record` must
        # write there and the `check` it runs first must read the same directory.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "rs"
            recorded = Path(tmp) / "shared-baseline"
            extra = {"FSC_RECORDED_DIR": str(recorded)}
            cases = root / "crates" / "app" / "tests" / "parity" / "cases"
            cases.mkdir(parents=True)
            (cases / "c1.json").write_text(
                json.dumps({"name": "c1", "path": "/x", "expected_status": 200}), "utf-8"
            )
            fingerprint = self.run_script(root, "fingerprint", extra_env=extra)
            self.assertEqual(fingerprint.returncode, 0, fingerprint.stderr)

            run = root / "output" / "parity" / "20260101-000000"
            run.mkdir(parents=True)
            (run / "run.json").write_text(fingerprint.stdout, encoding="utf-8")
            (run / "c1.py.txt").write_text("HTTP/1.1 200 OK\n\n{}", encoding="utf-8")

            record = self.run_script(root, "record", "--from-run", str(run), extra_env=extra)
            self.assertEqual(record.returncode, 0, record.stdout + record.stderr)
            self.assertTrue((recorded / "manifest.json").is_file())
            self.assertTrue((recorded / "c1.py.txt").is_file())
            self.assertFalse((root / "output" / "parity" / "recordings").exists())

            check = self.run_script(root, "check", extra_env=extra)
            self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
            self.assertIn("OK 基线有效", check.stdout)

            unset = self.run_script(root, "check")
            self.assertNotEqual(unset.returncode, 0, unset.stdout)

    def test_record_skips_a_baseline_kept_under_output_parity(self):
        # A baseline under output/parity/ holds every case response and is newer than the
        # run it came from; picking it as the source fails because it has no run.json.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "rs"
            parity = root / "output" / "parity"
            extra = {"FSC_RECORDED_DIR": str(parity / "baseline")}
            cases = root / "crates" / "app" / "tests" / "parity" / "cases"
            cases.mkdir(parents=True)
            (cases / "c1.json").write_text(
                json.dumps({"name": "c1", "path": "/x", "expected_status": 200}), "utf-8"
            )
            fingerprint = self.run_script(root, "fingerprint", extra_env=extra)
            self.assertEqual(fingerprint.returncode, 0, fingerprint.stderr)
            run = parity / "20260101-000000"
            run.mkdir(parents=True)
            (run / "run.json").write_text(fingerprint.stdout, encoding="utf-8")
            (run / "c1.py.txt").write_text("HTTP/1.1 200 OK\n\n{}", encoding="utf-8")
            os.utime(run, (1_000_000_000, 1_000_000_000))

            for _ in range(2):
                record = self.run_script(root, "record", extra_env=extra)
                self.assertEqual(record.returncode, 0, record.stdout + record.stderr)
                self.assertIn(str(run), record.stdout)

    def test_recorded_dir_keeps_the_value_parity_sh_uses(self):
        # parity.sh reads ${FSC_RECORDED_DIR:-<default>}: empty means unset, and any other
        # value is used as given, so `check` and the replay copy see the same directory.
        config = load_config_module()
        cases = {
            "": Path("/rs/output/parity/recordings"),
            "/data/base ": Path("/data/base "),
            " rel": Path(" rel"),
        }
        for value, want in cases.items():
            with (
                self.subTest(value=value),
                mock.patch.dict(os.environ, {"FSC_RS_ROOT": "/rs", "FSC_RECORDED_DIR": value}),
            ):
                self.assertEqual(config.recorded_dir(), want)


class AsyncpgEngineUriTest(unittest.TestCase):
    def test_engine_url_keeps_the_asyncpg_dialect(self):
        engine_uri = load_config_module().asyncpg_engine_uri
        for given, expected in (
            ("postgresql+asyncpg://u:p@h:5432/db", "postgresql+asyncpg://u:p@h:5432/db"),
            ("postgres://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
            ("postgresql://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
            (
                "postgresql+asyncpg://u:p@h/db?sslmode=require&application_name=x",
                "postgresql+asyncpg://u:p@h/db?ssl=require&application_name=x",
            ),
            ("not a url", "not a url"),
        ):
            with self.subTest(given=given):
                self.assertEqual(expected, engine_uri(given))


class TestclientTest(unittest.TestCase):
    def test_engine_url_and_ignored_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for relative, text in FAKE_MODULES.items():
                (tmp / "fake" / relative).parent.mkdir(parents=True, exist_ok=True)
                (tmp / "fake" / relative).write_text(text, encoding="utf-8")
            (tmp / "py").mkdir()
            (tmp / "app.env").write_text(
                "DATABASE_URI=postgresql+asyncpg://u:p@h/db?sslmode=require\n", encoding="utf-8"
            )
            (tmp / "hook.py").write_text(
                "def build_app(factory, cfg):\n    return object(), ['r'], []\n", encoding="utf-8"
            )
            root = tmp / "rs"
            cases = root / "crates" / "app" / "tests" / "parity" / "cases"
            cases.mkdir(parents=True)
            (cases / "c1.json").write_text(
                json.dumps(
                    {
                        "name": "c1",
                        "path": "/x",
                        "expected_status": 200,
                        "ignore_headers": ["Content-Disposition"],
                    }
                ),
                encoding="utf-8",
            )
            recordings = root / "output" / "parity" / "recordings"
            recordings.mkdir(parents=True)
            (recordings / "c1.py.txt").write_text(
                "HTTP/1.1 200 OK\ncontent-type: application/json\n"
                "content-disposition: attachment; filename=old.txt\n\n{}",
                encoding="utf-8",
            )
            url_file = tmp / "engine-url.txt"
            env = {
                **os.environ,
                "FSC_RS_ROOT": str(root),
                "FSC_PY_REF": str(tmp / "py"),
                "FSC_ENV_FILE": str(tmp / "app.env"),
                "FSC_TESTCLIENT_HOOK": str(tmp / "hook.py"),
                "FAKE_ENGINE_URL_FILE": str(url_file),
                "PYTHONPATH": str(tmp / "fake"),
                "PYTHONUTF8": "1",
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            for name in ("FSC_CRATE", "FSC_CASES_DIR", "FSC_RECORDED_DIR"):
                env.pop(name, None)
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "testclient"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(
                "postgresql+asyncpg://u:p@h/db?ssl=require", url_file.read_text("utf-8")
            )
            self.assertIn("一致 1 / 契约差异 0", result.stdout)


if __name__ == "__main__":
    unittest.main()
