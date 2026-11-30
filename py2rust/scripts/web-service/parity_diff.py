#!/usr/bin/env python3
# 用途：解析 scripts/parity.sh 产出的 curl -i 原始响应，做 status + body 逐字段 diff。
# 不做：不打印任何凭据值；不自行发请求；不修改任何服务或数据。
# 判定口径：A/B/C 差异分类，见 references/web-service/methodology.md §3。

import json
import sys
from pathlib import Path

from _config import crate_root

# 传输层头一律忽略（验证文档 §5 允许忽略项）。
IGNORED_HEADERS = {"date", "server", "content-length", "connection", "keep-alive"}


def sort_orderless_arrays(v) -> None:
    """递归排序 template_ids/template_names 数组（D-008：两侧 array_agg 均无 ORDER BY，
    顺序由 PG 执行计划决定、无契约意义 → 集合语义比较，验证文档 §5）。"""
    if isinstance(v, dict):
        for key, child in v.items():
            if key in ("template_ids", "template_names") and isinstance(child, list):
                child.sort(key=lambda x: json.dumps(x, ensure_ascii=False))
            else:
                sort_orderless_arrays(child)
    elif isinstance(v, list):
        for child in v:
            sort_orderless_arrays(child)


def load_ignore_fields(cases_dir: Path) -> dict:
    """按 case name 收集 ignore_fields（路径列表，如 body.data.view_count）。

    用于 Python 服务自身有写副作用的字段（如详情接口 view_count 每次访问 +1）：
    两侧请求顺序不同必然造成 ±1 漂移，属 验证文档 §5 已登记的 A 类差异，对比时剔除。
    """
    ignore = {}
    if not cases_dir.exists():
        return ignore
    for f in sorted(cases_dir.glob("*/*.json")):
        try:
            case = json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        fields = case.get("ignore_fields")
        if fields:
            ignore[case.get("name") or f.stem] = list(fields)
    return ignore


def load_unordered_rows(cases_dir: Path) -> dict:
    """按 case name 收集 unordered_rows（路径列表，如 body.data.items）。

    注意：Python 侧 `ORDER BY` 无二级排序的兄弟行，顺序随 PG 执行计划漂移；
    这些数组按集合语义比较（两侧按数值 `id` 升序排序后再 diff）。
    """
    out = {}
    if not cases_dir.exists():
        return out
    for f in sorted(cases_dir.glob("*/*.json")):
        try:
            case = json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        paths = case.get("unordered_rows")
        if paths:
            out[case.get("name") or f.stem] = list(paths)
    return out


def sort_rows_by_id_at(node, parts):
    """按点分路径找到数组容器，把元素按 `id` 升序排序（就地修改）。"""
    if not parts:
        return
    part, rest = parts[0], parts[1:]
    if isinstance(node, dict) and part in node:
        if rest:
            sort_rows_by_id_at(node[part], rest)
        elif isinstance(node[part], list):
            node[part].sort(
                key=lambda row: row.get("id") if isinstance(row, dict)
                and isinstance(row.get("id"), int) else 1 << 62
            )


def _strip_one(node, parts):
    """递归按路径片段剔除；`*` 通配 list 元素 / dict 值。"""
    if not parts:
        return
    part, rest = parts[0], parts[1:]
    if part == "*":
        children = node if isinstance(node, list) else (
            list(node.values()) if isinstance(node, dict) else []
        )
        for child in children:
            _strip_one(child, rest)
        return
    if isinstance(node, dict) and part in node:
        if rest:
            _strip_one(node[part], rest)
        else:
            del node[part]
    elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
        if rest:
            _strip_one(node[int(part)], rest)


def strip_paths(payload, paths):
    """按点分路径从嵌套 dict/list 中删除字段（就地修改）。

    `*` 通配数组元素（列表型响应的易漂移字段，如 `data.items.*.view_count`）；
    原有数字索引 / 纯字典路径行为不变。
    """
    for path in paths:
        _strip_one(payload, path.split("."))


def parse_raw(raw: str):
    head, _, body = raw.replace("\r\n", "\n").partition("\n\n")
    lines = head.splitlines()
    status = int(lines[0].split()[1]) if lines else 0
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            key, value = line.split(":", 1)
            if key.strip().lower() not in IGNORED_HEADERS:
                headers[key.strip().lower()] = value.strip()
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        payload = body
    return status, headers, payload


def diff(a, b, path="") -> list:
    if type(a) is not type(b) and not (
        isinstance(a, (int, float)) and isinstance(b, (int, float))
    ):
        return [f"{path}: 类型 {type(a).__name__} != {type(b).__name__}"]
    if isinstance(a, dict):
        out = []
        for key in sorted(set(a) | set(b)):
            if key not in a or key not in b:
                out.append(f"{path}.{key}: 只在一侧存在")
            else:
                out.extend(diff(a[key], b[key], f"{path}.{key}"))
        return out
    if isinstance(a, list):
        if len(a) != len(b):
            return [f"{path}: 数组长度 {len(a)} != {len(b)}"]
        out = []
        for i, (x, y) in enumerate(zip(a, b)):
            out.extend(diff(x, y, f"{path}[{i}]"))
        return out
    return [] if a == b else [f"{path}: 值不一致"]


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: parity_diff.py <output/parity/<run-dir>>", file=sys.stderr)
        return 2
    out = Path(sys.argv[1])
    py_files = sorted(out.glob("*.py.txt"))
    if not py_files:
        print("ERROR: 未找到任何 *.py.txt 原始响应", file=sys.stderr)
        return 1

    cases_dir = crate_root() / "tests/parity/cases"
    ignore_fields = load_ignore_fields(cases_dir)
    unordered_rows = load_unordered_rows(cases_dir)
    print("# 双跑对照 diff\n")
    print("| case | Python status | Rust status | 差异数 | 判定 |")
    print("|---|---|---|---|---|")
    total_a = 0
    manual = 0
    for py_file in py_files:
        name = py_file.name[: -len(".py.txt")]
        rs_file = out / f"{name}.rs.txt"
        if not rs_file.exists():
            print(f"| {name} | - | - | - | 缺少 Rust 响应 |")
            total_a += 1
            continue
        a_status, _, a_body = parse_raw(py_file.read_text(encoding="utf-8", errors="replace"))
        b_status, _, b_body = parse_raw(rs_file.read_text(encoding="utf-8", errors="replace"))
        # case 级忽略字段（验证文档 §5：Python 写副作用导致的确定性漂移）。
        fields = ignore_fields.get(name, [])
        if fields:
            strip_paths(a_body, fields)
            strip_paths(b_body, fields)
        # D-008 顺序归一化（验证文档 §5）：template_ids/template_names 数组线上契约是集合
        # （两侧 array_agg 均无 ORDER BY，顺序由 PG 执行计划决定）→ 对比前排序。
        sort_orderless_arrays(a_body)
        sort_orderless_arrays(b_body)
        # 契约上无序的兄弟行按 id 集合语义比较。
        for path in unordered_rows.get(name, []):
            parts = path.split(".")
            if parts and parts[0] == "body":
                parts = parts[1:]
            sort_rows_by_id_at(a_body, parts)
            sort_rows_by_id_at(b_body, parts)
        issues = diff(a_body, b_body, "body")
        # 数组顺序差异按 验证文档 §5 单独标注（Python 的 ORDER BY 无二级排序）。
        order_only = all("值不一致" in x and "[" in x for x in issues) and issues
        if a_status != b_status:
            issues.insert(0, f"status: {a_status} != {b_status}")
        verdict = "PASS (A=0)" if not issues else "需人工分类 (A/B/C)"
        if issues and not order_only:
            total_a += 1
        elif issues:
            manual += 1
        print(f"| {name} | {a_status} | {b_status} | {len(issues)} | {verdict} |")
        for issue in issues[:20]:
            print(f"  - {issue}")

    tail = "" if manual == 0 else (
        f"；另有 {manual} 个 case 仅有数组顺序差异（未计 A）——"
        "须确认该数组契约上无序并登记，否则就是漏判"
    )
    print(f"\n结论：{'全部 case A=0，契约对齐' if total_a == 0 else '存在待分类差异，见 roadmap 差异表'}{tail}")
    return 0 if total_a == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
