#!/usr/bin/env python3
# 用途：契约清单导出 —— 从 Python 源码**纯 AST 静态解析** Pydantic 响应模型字段声明序、
#       枚举成员、异常文案，产出 output/contract.json，供 Rust 侧字段序 / 枚举映射 /
#       400-404 文案核对（项目反复踩过「id 末位声明序」「非法枚举文案」的坑）。
# 红线：**零 import、零执行** Python 业务模块（NEVER 导入 app.main，避免 lifespan
#       触发 PGMQ 写副作用 架构决策）；只读源码文本，不改 Python 项目任何文件。
# 命令：
#   python scripts/export_contract.py export    # 生成 output/contract.json
#   python scripts/export_contract.py summary   # 摘要统计
#   python scripts/export_contract.py model <类名>   # 查看某模型字段序
#   python scripts/export_contract.py diff     # 与 Rust domain 同名 struct 字段序比对
import argparse
import ast
import json
import re
from pathlib import Path

from _config import crate_root, py_ref, rs_root

ROOT = rs_root()
PY_APP = py_ref() / "app"
RUST_DOMAIN = crate_root() / "src/domain"
OUT = ROOT / "output/contract.json"

BASE_MODEL_HINTS = ("BaseModel",)
ENUM_HINTS = ("Enum", "StrEnum", "IntEnum")
ERROR_HINTS = ("BusinessError", "ResourceNotFoundError", "HTTPException",
               "ValidationError", "PermissionDeniedError")


def base_names(node: ast.ClassDef) -> set[str]:
    out = set()
    for b in node.bases:
        if isinstance(b, ast.Name):
            out.add(b.id)
        elif isinstance(b, ast.Attribute):
            out.add(b.attr)
    return out


def expr_text(node: ast.AST) -> str:
    try:
        return ast.unparse(node)
    except Exception:
        return "<unparseable>"


def const_value(node: ast.AST):
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, int, float, bool, type(None))):
        return node.value
    return None


def parse_file(path: Path, models: dict, enums: dict, errors: list, enum_map: dict) -> None:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"), filename=str(path))
    except (SyntaxError, ValueError):
        return
    rel = str(path.relative_to(PY_APP)).replace("\\", "/")
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            bases = base_names(node)
            if any(h in b for b in bases for h in BASE_MODEL_HINTS) or any(
                b.endswith("BaseModel") for b in bases
            ):
                fields = []
                for item in node.body:
                    if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                        fields.append({"name": item.target.id, "annotation": expr_text(item.annotation)})
                    elif isinstance(item, ast.Assign) and len(item.targets) == 1 and isinstance(
                        item.targets[0], ast.Name
                    ):
                        fields.append({"name": item.targets[0].id, "annotation": "= " + expr_text(item.value)})
                if fields:
                    models[f"{rel}::{node.name}"] = fields
            elif any(h in b for b in bases for h in ENUM_HINTS):
                members = []
                for item in node.body:
                    if isinstance(item, ast.Assign) and len(item.targets) == 1 and isinstance(
                        item.targets[0], ast.Name
                    ):
                        members.append({"name": item.targets[0].id, "value": const_value(item.value)})
                    elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                        members.append({"name": item.target.id, "value": const_value(item.value)})
                if members:
                    enums[f"{rel}::{node.name}"] = members
                    enum_map.setdefault(node.name, []).extend(m["value"] for m in members)
        elif isinstance(node, ast.Call):
            fn = node.func.id if isinstance(node.func, ast.Name) else (
                node.func.attr if isinstance(node.func, ast.Attribute) else ""
            )
            if any(h in fn for h in ERROR_HINTS):
                texts = [const_value(a) for a in node.args if isinstance(const_value(a), str)]
                texts += [const_value(k.value) for k in node.keywords
                          if k.arg in ("detail", "message") and isinstance(const_value(k.value), str)]
                for t in texts:
                    if t and t not in errors:
                        errors.append(t)


def build() -> dict:
    models, enums, errors, enum_map = {}, {}, [], {}
    files = sorted(p for p in PY_APP.rglob("*.py") if "__pycache__" not in str(p))
    for p in files:
        parse_file(p, models, enums, errors, enum_map)
    return {
        "schema": 1,
        "source_files": len(files),
        "models": models,
        "enums": enums,
        "error_texts": errors,
        "enum_values_by_class": enum_map,
        "stats": {"models": len(models), "enums": len(enums), "error_texts": len(errors)},
    }


def load() -> dict:
    if not OUT.is_file():
        raise SystemExit("ERROR: 无契约清单，先跑 `export`")
    return json.loads(OUT.read_text(encoding="utf-8"))


def rust_structs() -> dict[str, list[str]]:
    out = {}
    for p in sorted(RUST_DOMAIN.rglob("*.rs")):
        text = p.read_text(encoding="utf-8")
        for m in re.finditer(r"pub\s+struct\s+(\w+)\s*\{([^}]*)\}", text, re.S):
            fields = re.findall(r"pub\s+(\w+)\s*:", m.group(2))
            out.setdefault(m.group(1), []).extend(fields)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("export").set_defaults(func=lambda a: cmd_export())
    sub.add_parser("summary").set_defaults(func=lambda a: cmd_summary())
    sub.add_parser("diff").set_defaults(func=lambda a: cmd_diff())
    p = sub.add_parser("model")
    p.add_argument("name")
    p.set_defaults(func=lambda a: cmd_model(a.name))
    args = ap.parse_args()
    return args.func(args)


def cmd_export() -> int:
    data = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    s = data["stats"]
    print(f"OK 契约清单：{s['models']} 模型 / {s['enums']} 枚举 / {s['error_texts']} 异常文案"
          f"（扫描 {data['source_files']} 个 .py） -> {OUT}")
    return 0


def cmd_summary() -> int:
    d = load()
    print("模型字段序样例（前 6 个）:")
    for k, fields in list(d["models"].items())[:6]:
        print(f"  {k.split('::')[-1]:32s} {[f['name'] for f in fields][:8]}")
    print("\n枚举样例（前 8 个）:")
    for k, members in list(d["enums"].items())[:8]:
        print(f"  {k.split('::')[-1]:32s} {[(m['name'], m['value']) for m in members][:6]}")
    print(f"\n异常文案样例（前 10 / 共 {len(d['error_texts'])}）:")
    for t in d["error_texts"][:10]:
        print(f"  {t[:90]}")
    return 0


def cmd_model(name: str) -> int:
    d = load()
    hits = [(k, v) for k, v in d["models"].items() if k.split("::")[-1] == name]
    if not hits:
        # 枚举也查一下
        for k, v in d["enums"].items():
            if k.split("::")[-1] == name:
                print(f"枚举 {name} @ {k}")
                for m in v:
                    print(f"  {m['name']} = {m['value']!r}")
                return 0
        print(f"未找到 {name}")
        return 1
    for k, fields in hits:
        print(f"模型 {name} @ {k}（声明序 {len(fields)} 字段）")
        for i, f in enumerate(fields, 1):
            print(f"  {i:2d}. {f['name']:28s} {f['annotation']}")
    return 0


def cmd_diff() -> int:
    d = load()
    rs = rust_structs()
    matched, ordered_diff, missing = 0, [], []
    for key, fields in d["models"].items():
        cls = key.split("::")[-1]
        if cls not in rs:
            continue
        matched += 1
        py_seq = [f["name"] for f in fields]
        rs_seq = rs[cls]
        if py_seq != rs_seq:
            ordered_diff.append((cls, py_seq, rs_seq))
        only_py = [f for f in py_seq if f not in rs_seq]
        if only_py:
            missing.append((cls, only_py[:6]))
    print(f"# 契约字段序核对：{matched} 个同名 Python 模型 / Rust struct")
    print(f"- 字段序完全一致：{matched - len(ordered_diff)}")
    print(f"- 字段序不同：{len(ordered_diff)}（Rust 侧可有意调整，逐条人工确认）")
    for cls, py_seq, rs_seq in ordered_diff[:12]:
        print(f"  - {cls}: py={py_seq[:8]} / rs={rs_seq[:8]}")
    print(f"- Rust 侧缺少 Python 字段：{len(missing)}")
    for cls, fields in missing[:8]:
        print(f"  - {cls}: {fields}")
    return 0  # 信息性报告，不阻断（两侧命名/字段裁剪本就允许不同）


if __name__ == "__main__":
    raise SystemExit(main())
