# SPDX-License-Identifier: Apache-2.0
"""Keep py2rust scripts importable on interpreters older than the repository's CI matrix.

The scripts run in the target project's environment, which may be macOS's /usr/bin/python3
(3.9). There, an evaluated `X | None` or `list[str]` annotation raises TypeError at import
time, so every script that writes them must defer evaluation with
`from __future__ import annotations`.
"""

import ast
import unittest
from pathlib import Path

PY2RUST = Path(__file__).resolve().parents[1] / "py2rust"
BUILTIN_GENERICS = {"dict", "frozenset", "list", "set", "tuple", "type"}


def needs_deferred_annotations(annotation):
    for node in ast.walk(annotation):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return True
        if (
            isinstance(node, ast.Subscript)
            and isinstance(node.value, ast.Name)
            and node.value.id in BUILTIN_GENERICS
        ):
            return True
    return False


def annotations(tree):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
                if arg is not None and arg.annotation is not None:
                    yield arg.annotation
            if node.returns is not None:
                yield node.returns
        elif isinstance(node, ast.AnnAssign):
            yield node.annotation


def defers_annotations(tree):
    return any(
        isinstance(node, ast.ImportFrom)
        and node.module == "__future__"
        and any(alias.name == "annotations" for alias in node.names)
        for node in tree.body
    )


class DeferredAnnotationsTest(unittest.TestCase):
    def test_new_style_annotations_are_not_evaluated_at_import(self):
        scripts = sorted((PY2RUST / "scripts").rglob("*.py")) + sorted(
            (PY2RUST / "assets").rglob("*.py")
        )
        self.assertTrue(scripts)
        for path in scripts:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            if defers_annotations(tree):
                continue
            with self.subTest(script=path.relative_to(PY2RUST).as_posix()):
                self.assertFalse(
                    any(needs_deferred_annotations(a) for a in annotations(tree)),
                    "add `from __future__ import annotations`",
                )


if __name__ == "__main__":
    unittest.main()
