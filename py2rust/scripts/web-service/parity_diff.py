#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0 AND MIT
# 用途：解析 scripts/parity.sh 产出的 curl -i 原始响应，做 status + header + body 逐字段 diff。
# 不做：不打印任何凭据值；不自行发请求；不修改任何服务或数据。
# 判定口径：A/B/C 差异分类，见 references/web-service/methodology.md §3。

from __future__ import annotations

import json
import sys
from pathlib import Path

from _config import load_cases

# 传输层头与契约无关，一律忽略。
IGNORED_HEADERS = {"date", "server", "content-length", "connection", "keep-alive"}
# 有契约意义的响应头：至少覆盖文件下载与跳转。case 可用 ignore_headers 显式剔除。
MEANINGFUL_HEADERS = {"content-type", "content-disposition", "location", "set-cookie"}
# JSON 对象键集合相同、仅顺序不同时的差异文案；结论行据此给出 `ignore_key_order` 提示。
KEY_ORDER_ISSUE = "键顺序不一致"


def _parts(path: str) -> list[str]:
    parts = [p for p in path.split(".") if p]
    if parts and parts[0] == "body":
        parts = parts[1:]
    return parts


def sort_array_at(node, parts: list[str]) -> None:
    """按点分路径找到数组容器，按元素的 canonical JSON 排序（就地修改）。"""
    if not parts:
        return
    part, rest = parts[0], parts[1:]
    if isinstance(node, dict) and part in node:
        if rest:
            sort_array_at(node[part], rest)
        elif isinstance(node[part], list):
            node[part].sort(key=lambda x: json.dumps(x, ensure_ascii=False, sort_keys=True))
    elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
        sort_array_at(node[int(part)], rest)


def sort_rows_by_id_at(node, parts: list[str]) -> None:
    """按点分路径找到数组容器，把元素按 `id` 升序排序（就地修改）。

    `id` 相同的行再用整行 canonical JSON 兜底，保证两侧顺序一致；
    否则稳定排序会保留各自的响应顺序，制造假差异。
    """
    if not parts:
        return
    part, rest = parts[0], parts[1:]
    if isinstance(node, dict) and part in node:
        if rest:
            sort_rows_by_id_at(node[part], rest)
        elif isinstance(node[part], list):
            def key(row):
                rid = row.get("id") if isinstance(row, dict) else None
                has_id = isinstance(rid, int) and not isinstance(rid, bool)
                full = json.dumps(row, ensure_ascii=False, sort_keys=True, default=str)
                return (0, rid, full) if has_id else (1, 0, full)

            node[part].sort(key=key)
    elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
        sort_rows_by_id_at(node[int(part)], rest)


def _strip_one(node, parts: list[str]) -> None:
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


def strip_paths(payload, paths) -> None:
    """按 payload 相对点分路径删除字段（就地修改）。

    `*` 通配数组元素（列表型响应的易漂移字段，如 `data.items.*.view_count`）；
    原有数字索引 / 纯字典路径行为不变。
    """
    for path in paths:
        _strip_one(payload, _parts(path))


def apply_case_normalization(payload, case: dict) -> None:
    """按 case 声明应用 ignore_fields / unordered_arrays / unordered_rows。"""
    strip_paths(payload, case.get("ignore_fields") or [])
    for path in case.get("unordered_arrays") or []:
        sort_array_at(payload, _parts(path))
    for path in case.get("unordered_rows") or []:
        sort_rows_by_id_at(payload, _parts(path))


def canon(v):
    """类型感知的 canonical 形式，用于判断“只剩顺序差异”。

    与 diff 的数值宽容一致：int/float 同值视为相等；bool 与 1 不相等。
    """
    if isinstance(v, bool):
        return ("bool", v)
    if isinstance(v, (int, float)):
        return ("num", v)
    if isinstance(v, str):
        return ("str", v)
    if v is None:
        return ("null",)
    if isinstance(v, list):
        return ("list", tuple(sorted((canon(x) for x in v), key=repr)))
    if isinstance(v, dict):
        return ("dict", tuple(sorted((k, canon(x)) for k, x in v.items())))
    return ("other", repr(v))


def _declared_json(headers: dict) -> bool | None:
    """按响应 Content-Type 判定是否 JSON；缺头时返回 None（兼容旧记录按 JSON 尝试）。

    headers 的值是列表（重复头逐条保留，见 parse_raw）；取最后一条与旧 dict 覆盖语义一致。
    """
    values = headers.get("content-type")
    if not values:
        return None
    ct = values[-1]
    base = ct.split(";", 1)[0].strip().lower()
    return base in {"application/json", "text/json"} or base.endswith("+json")


def parse_raw(raw: str | bytes):
    """解析 curl -i 原始响应，返回 status / headers / payload / json_error。

    headers 为 ``dict[str, list[str]]``：重复头（如多条 Set-Cookie）逐条保留，
    不再用 dict 覆盖成「只留最后一条」——那会把 A 侧多发的会话 cookie 判成 PASS。
    非 JSON body 保留原始字节（bytes），保证非法字节序列的差异也能被比较到。
    """
    if isinstance(raw, bytes):
        head_b, _, body = raw.replace(b"\r\n", b"\n").partition(b"\n\n")
        head = head_b.decode("utf-8", "replace")
    else:
        head, _, body = raw.replace("\r\n", "\n").partition("\n\n")
    lines = head.splitlines()
    status = int(lines[0].split()[1]) if lines else 0
    headers: dict[str, list[str]] = {}
    for line in lines[1:]:
        if ":" in line:
            key, value = line.split(":", 1)
            if key.strip().lower() not in IGNORED_HEADERS:
                headers.setdefault(key.strip().lower(), []).append(value.strip())
    declared = _declared_json(headers)
    json_error = None
    if declared is False:
        # 明确不是 JSON：保留原始内容（bytes），避免 `"ok"` 与 `ok` 都被当成同一个字符串。
        payload = body
    else:
        try:
            text = body.decode("utf-8") if isinstance(body, bytes) else body
            payload = json.loads(text)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            payload = body
            if declared:
                json_error = str(exc)
    return status, headers, payload, json_error


def diff(a, b, path="", check_key_order=True) -> list:
    """逐字段比较；`check_key_order=False` 时跳过 JSON 对象的键顺序检查。

    键顺序差异单独成条（键集合相同时才检查，键集合不同由「只在一侧存在」覆盖）：
    methodology.md 承诺 golden 逐字段对比能发现键顺序，而旧实现按排序后的键比较，
    `{"id":1,"name":"x"}` 与 `{"name":"x","id":1}` 会被判成 PASS。
    """

    def numeric(x) -> bool:
        return isinstance(x, (int, float)) and not isinstance(x, bool)

    if type(a) is not type(b) and not (numeric(a) and numeric(b)):
        return [f"{path}: 类型 {type(a).__name__} != {type(b).__name__}"]
    if isinstance(a, dict):
        out = []
        if check_key_order and set(a) == set(b) and list(a) != list(b):
            out.append(f"{path}: {KEY_ORDER_ISSUE}")
        for key in sorted(set(a) | set(b)):
            if key not in a or key not in b:
                out.append(f"{path}.{key}: 只在一侧存在")
            else:
                out.extend(diff(a[key], b[key], f"{path}.{key}", check_key_order))
        return out
    if isinstance(a, list):
        if len(a) != len(b):
            return [f"{path}: 数组长度 {len(a)} != {len(b)}"]
        out = []
        for i, (x, y) in enumerate(zip(a, b)):
            out.extend(diff(x, y, f"{path}[{i}]", check_key_order))
        return out
    return [] if a == b else [f"{path}: 值不一致"]


def _joined_by_recorder(left, right) -> bool:
    """A 侧（Python 侧或基线）只有一行、且等于 B 侧各行用 ", " 拼接的结果。

    Python 侧录制可能经过 httpx 的 `headers.items()`（旧基线、golden 模板的早期
    写法），重复头在那里已被拼成一行，原始分行信息丢失；这种差异来自录制方式，
    不是服务行为。只放过 A 侧拼接：B 侧（Rust 侧或本次录制）由 curl -i 或
    `multi_items()` 逐行记录，它把多条头合成一行是真实差异（浏览器不会按逗号
    拆分 Set-Cookie）。
    """
    return bool(left) and bool(right) and len(left) == 1 and len(right) > 1 and (
        left[0] == ", ".join(right)
    )


def compare_headers(a_headers: dict, b_headers: dict, ignored: set[str]) -> list:
    """比较有意义响应头；值是列表（重复头逐条保留），逐条相等才算一致。

    a_headers 是 Python 侧或基线，b_headers 是 Rust 侧或本次录制；A 侧被录制方式
    拼成一行的重复头按 `_joined_by_recorder` 视为一致。
    """
    out = []
    for name in sorted(MEANINGFUL_HEADERS - ignored):
        left, right = a_headers.get(name), b_headers.get(name)
        if left != right and not _joined_by_recorder(left, right):
            if name == "set-cookie":
                # 会话凭据不能进报告（diff.md 会随证据提交）。
                out.append("header set-cookie: 值不一致（不打印 cookie 值）")
            else:
                out.append(f"header {name}: {left!r} != {right!r}")
    return out


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: parity_diff.py <output/parity/<run-dir>>", file=sys.stderr)
        return 2
    out = Path(sys.argv[1])
    py_files = sorted(out.glob("*.py.txt"))
    if not py_files:
        # 继续往下逐 case 报缺失；每个已定义 case 都会计入 A，退出码仍为非 0。
        print("ERROR: 未找到任何 *.py.txt 原始响应", file=sys.stderr)

    cases = load_cases()
    if not cases:
        print("ERROR: 未找到任何 case 定义（cases/*.json）", file=sys.stderr)
        return 1
    py_names = {f.name[: -len(".py.txt")] for f in py_files}
    rs_names = {f.name[: -len(".rs.txt")] for f in out.glob("*.rs.txt")}
    defined = set(cases)
    print("# 双跑对照 diff\n")
    print("| case | Python status | Rust status | 差异数 | 判定 |")
    print("|---|---|---|---|---|")
    total_a = 0
    manual = 0
    manual_key_order = 0
    manual_array_order = 0
    for name in sorted((py_names | rs_names) - defined):
        print(f"| {name} | - | - | - | 有响应但缺少 case 定义 |")
        total_a += 1
    for name in sorted((rs_names - py_names) & defined):
        print(f"| {name} | - | - | - | 缺少 Python 响应 |")
        total_a += 1
    for name in sorted((py_names - rs_names) & defined):
        print(f"| {name} | - | - | - | 缺少 Rust 响应 |")
        total_a += 1
    for name in sorted(defined - py_names - rs_names):
        print(f"| {name} | - | - | - | 缺少响应 |")
        total_a += 1
    for name in sorted(py_names & rs_names):
        py_file = out / f"{name}.py.txt"
        rs_file = out / f"{name}.rs.txt"
        case = cases.get(name, {})
        # 按字节读：非 JSON body 要按原始字节比较，解码替换会把不同的非法字节都变成 U+FFFD。
        a_status, a_headers, a_body, a_json_err = parse_raw(py_file.read_bytes())
        b_status, b_headers, b_body, b_json_err = parse_raw(rs_file.read_bytes())
        apply_case_normalization(a_body, case)
        apply_case_normalization(b_body, case)

        expected = case.get("expected_status")
        if expected is None:
            print(f"| {name} | {a_status} | {b_status} | 1 | case 缺少 expected_status |")
            total_a += 1
            continue
        status_bad = a_status != b_status or (
            a_status != expected or b_status != expected
        )
        ignored_headers = {h.strip().lower() for h in (case.get("ignore_headers") or [])}
        header_issues = compare_headers(a_headers, b_headers, ignored_headers)
        body_issues = diff(
            a_body, b_body, "body", check_key_order=not case.get("ignore_key_order")
        )
        permutation_only = bool(body_issues) and canon(a_body) == canon(b_body)
        json_issues = []
        if a_json_err:
            json_issues.append("body: Python 侧声明 JSON 但无法解析")
        if b_json_err:
            json_issues.append("body: Rust 侧声明 JSON 但无法解析")
        if json_issues:
            permutation_only = False
        issues = list(header_issues) + json_issues
        if status_bad:
            issues.insert(0, f"status: py={a_status} rs={b_status} 期望={expected}")
        issues.extend(body_issues)

        is_a = (status_bad or bool(header_issues) or bool(json_issues)
                or bool(body_issues and not permutation_only))
        verdict = "PASS (A=0)" if not issues else ("A 类差异" if is_a else "需人工分类 (A/B/C)")
        if is_a:
            total_a += 1
        elif issues:
            manual += 1
            if any(issue.endswith(KEY_ORDER_ISSUE) for issue in body_issues):
                manual_key_order += 1
            if any(not issue.endswith(KEY_ORDER_ISSUE) for issue in body_issues):
                manual_array_order += 1
        print(f"| {name} | {a_status} | {b_status} | {len(issues)} | {verdict} |")
        for issue in issues[:20]:
            print(f"  - {issue}")

    tail = ""
    if manual_array_order:
        tail += (
            f"；另有 {manual_array_order} 个 case 含数组顺序差异（未计 A）——"
            "须确认该数组契约上无序并登记 `unordered_arrays` / `unordered_rows`，否则就是漏判"
        )
    if manual_key_order:
        tail += (
            f"；另有 {manual_key_order} 个 case 含 JSON 键顺序差异（未计 A）——"
            "键顺序默认属于契约，先按 DTO 字段声明序修 Rust 侧；"
            "确认调用方不依赖键顺序时才登记 `ignore_key_order`"
        )
    if total_a:
        concl = "存在 A 类差异，见 roadmap 差异表"
    elif manual:
        concl = "A=0，但仍有「需人工分类」的顺序差异，确认并登记前不算对齐"
    else:
        concl = "全部 case A=0，契约对齐"
    print(f"\n结论：{concl}{tail}")
    # 只有 total_a == 0 且 manual == 0 才是可引用的对齐证据；顺序差异未登记前
    # 退出码必须非 0，避免 CI 把 exit 0 单独当成 parity 通过。
    return 0 if total_a == 0 and manual == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
