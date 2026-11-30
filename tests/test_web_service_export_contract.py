# SPDX-License-Identifier: Apache-2.0
"""Check export_contract.py field order against the order Pydantic 2 serializes.

Each expected list was taken from `list(Model.model_fields)` under Pydantic 2 for the
same class definitions; the script itself only parses source and never imports Pydantic.
"""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "py2rust"
    / "scripts"
    / "web-service"
    / "export_contract.py"
)


class ExportContractFieldOrderTest(unittest.TestCase):
    def export(self, files):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = root / "py" / "app"
            app.mkdir(parents=True)
            for name, source in files.items():
                (app / name).write_text(textwrap.dedent(source), encoding="utf-8")
            (root / "rs").mkdir()
            env = {
                **os.environ,
                "FSC_RS_ROOT": str(root / "rs"),
                "FSC_PY_REF": str(root / "py"),
                "PYTHONUTF8": "1",
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            env.pop("FSC_CRATE", None)
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "export"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            data = json.loads((root / "rs" / "output" / "contract.json").read_text("utf-8"))
        return {key: [f["name"] for f in fields] for key, fields in data["models"].items()}

    def test_multiple_bases_follow_reversed_mro(self):
        models = self.export(
            {
                "s.py": """
                from pydantic import BaseModel
                class UserBase(BaseModel):
                    id: int
                    name: str
                class AuditMixin(BaseModel):
                    created_at: str
                class UserOut(AuditMixin, UserBase):
                    email: str
                """
            }
        )
        self.assertEqual(models["s.py::UserOut"], ["id", "name", "created_at", "email"])

    def test_diamond_lists_shared_base_once_and_first(self):
        models = self.export(
            {
                "s.py": """
                from pydantic import BaseModel
                class Base(BaseModel):
                    id: int
                class A(Base):
                    a: int
                class B(Base):
                    b: int
                class C(A, B):
                    c: int
                class M1(BaseModel):
                    m1: int
                class M2(BaseModel):
                    m2: int
                class D(M1, M2, A):
                    d: int
                """
            }
        )
        self.assertEqual(models["s.py::C"], ["id", "b", "a", "c"])
        self.assertEqual(models["s.py::D"], ["id", "a", "m2", "m1", "d"])

    def test_redeclared_field_keeps_base_position(self):
        models = self.export(
            {
                "s.py": """
                from pydantic import BaseModel
                class P(BaseModel):
                    x: int
                    y: int
                class Q(P):
                    x: str
                    z: int
                """
            }
        )
        self.assertEqual(models["s.py::Q"], ["x", "y", "z"])

    def test_base_from_another_module(self):
        models = self.export(
            {
                "base.py": """
                from pydantic import BaseModel
                class Timestamped(BaseModel):
                    created_at: str
                """,
                "user.py": """
                from .base import Timestamped
                class UserOut(Timestamped):
                    id: int
                """,
            }
        )
        self.assertEqual(models["user.py::UserOut"], ["created_at", "id"])


if __name__ == "__main__":
    unittest.main()
