# SPDX-License-Identifier: Apache-2.0
"""Run schema_lint.py check against a snapshot file and a synthetic repo layer."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1] / "py2rust" / "scripts" / "web-service" / "schema_lint.py"
)
COLUMNS = [
    ("users", "id", "uuid", "uuid"),
    ("users", "rank", "smallint", "int2"),
    ("users", "name", "text", "text"),
    ("users", "birthday", "date", "date"),
    ("users", "opens_at", "time without time zone", "time"),
    ("users", "created_at", "timestamp with time zone", "timestamptz"),
    ("users", "seen_at", "timestamp without time zone", "timestamp"),
    ("users", "settings", "jsonb", "jsonb"),
    ("users", "tags", "ARRAY", "_text"),
]
VALID = """
let a = row.try_get::<sqlx::types::Uuid, _>("id")?;
let b = row.try_get::<i16, _>("rank")?;
let c = row.try_get::<chrono::DateTime<chrono::FixedOffset>, _>("created_at")?;
let d: time::Date = row.try_get("birthday")?;
let e = row.try_get::<Option<NaiveTime>, _>("opens_at")?;
let f = row.try_get::<time::PrimitiveDateTime, _>("seen_at")?;
let g = row.try_get::<sqlx::types::Json<Settings>, _>("settings")?;
let h = row.try_get::<Option<Vec<String>>, _>("tags")?;
let i = row.try_get::<time::OffsetDateTime, _>("created_at")?;
"""
INVALID = """
let a = row.try_get::<i32, _>("rank")?;
let b = row.try_get::<String, _>("id")?;
let c = row.try_get::<Json<Settings>, _>("name")?;
let d = row.try_get::<DateTime<Utc>, _>("seen_at")?;
"""


class SchemaLintTypesTest(unittest.TestCase):
    def check(self, source):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "rs"
            repo = root / "crates" / "app" / "src" / "repo"
            repo.mkdir(parents=True)
            (repo / "users.rs").write_text(source, encoding="utf-8")
            snapshot = root / "output" / "schema_snapshot.json"
            snapshot.parent.mkdir()
            columns = [
                {"table": t, "column": c, "type": ty, "nullable": True, "udt": udt}
                for t, c, ty, udt in COLUMNS
            ]
            snapshot.write_text(json.dumps({"columns": columns}), encoding="utf-8")
            env = {
                **os.environ,
                "FSC_RS_ROOT": str(root),
                "PYTHONUTF8": "1",
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            env.pop("FSC_CRATE", None)
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "check", "--json"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env,
                check=False,
            )
        report = json.loads(result.stdout[result.stdout.index("\n{") :])
        return result.returncode, report

    def test_types_sqlx_decodes_pass(self):
        code, report = self.check(VALID)
        self.assertEqual(report["bad"], [])
        self.assertEqual(report["ok"], 9)
        self.assertEqual(code, 0)

    def test_types_sqlx_rejects_fail(self):
        code, report = self.check(INVALID)
        self.assertEqual(code, 1)
        bad = sorted((b["site"]["column"], b["site"]["rust"]) for b in report["bad"])
        self.assertEqual(
            bad,
            [
                ("id", "String"),
                ("name", "Json<Settings>"),
                ("rank", "i32"),
                ("seen_at", "DateTime<Utc>"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
