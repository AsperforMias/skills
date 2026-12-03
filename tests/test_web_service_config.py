# SPDX-License-Identifier: Apache-2.0
"""Parse `.env` files and database URLs the way the web-service scripts read them."""

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[1] / "py2rust" / "scripts" / "web-service" / "_config.py"


def load_config():
    spec = importlib.util.spec_from_file_location("ws_config_under_test", CONFIG)
    module = importlib.util.module_from_spec(spec)
    # Loading writes no bytecode next to the script: a stray `__pycache__` in the skill
    # package would end up in the archive, with a name that differs per Python version.
    previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


class ParseEnvFileTest(unittest.TestCase):
    def parse(self, line):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "app.env"
            path.write_text(line + "\n", encoding="utf-8")
            return load_config().parse_env_file(path)

    def test_values(self):
        for line, expected in (
            ("DB=postgres://a/b", {"DB": "postgres://a/b"}),
            ('DB2="postgres://c/d" # local db', {"DB2": "postgres://c/d"}),
            ("DB3='x y' # note", {"DB3": "x y"}),
            ('DB5="x y"#note', {"DB5": "x y"}),
            ("DB4=abc\t# c", {"DB4": "abc"}),
            ("DB6=abc # c", {"DB6": "abc"}),
            ("PASS=a#b", {"PASS": "a#b"}),
            ('Q="a # b"', {"Q": "a # b"}),
            ('Q2="a" b', {"Q2": '"a" b'}),
            ('Q3="unterminated', {"Q3": '"unterminated'}),
            ("export E=1", {"E": "1"}),
            ("E2=", {"E2": ""}),
            ("# comment", {}),
            ("NOEQUALS", {}),
            (
                "DATABASE_URI=postgresql+asyncpg://u:p@h/db?sslmode=require",
                {"DATABASE_URI": "postgresql+asyncpg://u:p@h/db?sslmode=require"},
            ),
        ):
            with self.subTest(line=line):
                self.assertEqual(expected, self.parse(line))


class PostgresUriTest(unittest.TestCase):
    def test_asyncpg_url(self):
        postgres_uri = load_config().postgres_uri
        for given, expected in (
            ("postgresql+asyncpg://u:p@h:5432/db", "postgres://u:p@h:5432/db"),
            (
                "postgresql+asyncpg://u:p@h/db?sslmode=require",
                "postgres://u:p@h/db?sslmode=require",
            ),
            ("postgres://u:p@h/db", "postgres://u:p@h/db"),
            ("not a url", "not a url"),
        ):
            with self.subTest(given=given):
                self.assertEqual(expected, postgres_uri(given))


if __name__ == "__main__":
    unittest.main()
