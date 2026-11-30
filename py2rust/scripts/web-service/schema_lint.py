#!/usr/bin/env python3
# 用途：schema lint —— 把 PG 列类型快照与 Rust repo 层取值点做静态核对，
#       在写码后 1 秒发现 int4/int8 之类类型错（历史批次踩过的坑），
#       不用等到容器 test 报 500。架构决策 禁用 sqlx 编译期宏，此脚本是
#       「用契约测试补偿」的一环；配合阶段 0 的 SQL 预探。
# 红线：只读 information_schema；不连业务表写操作；不打印凭据值。
# 命令：
#   python scripts/schema_lint.py refresh       # 连库刷新 output/schema_snapshot.json
#   python scripts/schema_lint.py check        # 静态核对并输出报告（不连库）
#   python scripts/schema_lint.py column <名>  # 查某列在哪些表、什么类型
import argparse
import asyncio
import json
import re
import sys
from pathlib import Path

from _config import crate_root, env_file, rs_root

ROOT = rs_root()
SNAPSHOT = ROOT / "output/schema_snapshot.json"
REPO = crate_root() / "src/repo"

# PG data_type -> 允许的 Rust 类型（按 sqlx-postgres 的精确兼容性收敛）。
# 类型先经 norm_type 去掉模块路径（`chrono::DateTime<chrono::Utc>` → `DateTime<Utc>`），
# 这里只写裸名；chrono 与 time 两套类型都列出。
ALLOWED = {
    "smallint": {"i16"},
    "integer": {"i32"},
    "bigint": {"i64"},
    "text": {"String"},
    "character varying": {"String"},
    "character": {"String"},
    "uuid": {"Uuid"},
    "boolean": {"bool"},
    "jsonb": {"Value"},
    "json": {"Value"},
    "numeric": {"Decimal", "BigDecimal"},
    "double precision": {"f64"},
    "real": {"f32"},
    "date": {"NaiveDate", "Date"},
    "time without time zone": {"NaiveTime", "Time"},
    "timestamp without time zone": {"NaiveDateTime", "PrimitiveDateTime"},
    "timestamp with time zone": {
        "DateTime<Utc>", "DateTime<FixedOffset>", "DateTime<Local>", "OffsetDateTime",
    },
}
# sqlx 的 `Json<T>` 可解码 json / jsonb，T 任意。
JSON_WRAPPER_TYPES = {"json", "jsonb"}
RE_JSON_WRAPPER = re.compile(r"Json<.+>")
# ARRAY 按 udt_name 收敛到 Vec<T>；serde_json::Value 不能解码 PG 数组。
ARRAY_TYPES_BY_UDT = {
    "_int2": {"Vec<i16>"},
    "_int4": {"Vec<i32>"},
    "_int8": {"Vec<i64>"},
    "_text": {"Vec<String>"},
    "_varchar": {"Vec<String>"},
    "_bpchar": {"Vec<String>"},
    "_uuid": {"Vec<Uuid>"},
    "_bool": {"Vec<bool>"},
    "_numeric": {"Vec<Decimal>", "Vec<BigDecimal>"},
    "_float4": {"Vec<f32>"},
    "_float8": {"Vec<f64>"},
    "_date": {"Vec<NaiveDate>", "Vec<Date>"},
    "_time": {"Vec<NaiveTime>", "Vec<Time>"},
    "_timestamp": {"Vec<NaiveDateTime>", "Vec<PrimitiveDateTime>"},
    "_timestamptz": {
        "Vec<DateTime<Utc>>", "Vec<DateTime<FixedOffset>>", "Vec<DateTime<Local>>",
        "Vec<OffsetDateTime>",
    },
    "_json": {"Vec<Value>"},
    "_jsonb": {"Vec<Value>"},
}
RE_MODULE_PATH = re.compile(r"\b(?:[a-z_][a-z0-9_]*::)+")

# `try_get::<T, _>("col")` / `let x: T = row.try_get("col")` / `get::<T, _>("col")`
RE_TURBO = re.compile(r"(?:try_get|get)\s*::<\s*([A-Za-z0-9_:<>, ]+?)\s*,\s*_\s*>\s*\(\s*\"([a-z_][a-z0-9_]*)\"")
RE_LET = re.compile(
    r"let\s+\w+\s*:\s*([A-Za-z0-9_:<>, ]+?)\s*=\s*\w+\.(?:try_get|get)\s*\(\s*\"([a-z_][a-z0-9_]*)\""
)
RE_SCALAR = re.compile(r"let\s+\w+\s*:\s*([A-Za-z0-9_:<>, ]+?)\s*=\s*sqlx::query_scalar")
RE_TOP_COUNT = re.compile(r"COUNT\s*\(\s*\*\s*\)", re.I)
RE_SELECT_TAIL_ALIAS = re.compile(r"\s+AS\s+[A-Za-z_][A-Za-z0-9_]*\s*$", re.I)


def first_string_literal(text: str, pos: int) -> str | None:
    """从 pos 起取 Rust 第一个字符串字面量（普通 / r"..." / r#"..."#）。

    遇到 `;` 或 `)` 说明这次 query_scalar 的参数不是字面量 SQL，返回 None。
    """
    n = len(text)
    i = pos
    while i < n:
        ch = text[i]
        if ch == '"':
            i += 1
            buf = []
            while i < n:
                if text[i] == "\\" and i + 1 < n:
                    buf.append(text[i:i + 2])
                    i += 2
                    continue
                if text[i] == '"':
                    return "".join(buf)
                buf.append(text[i])
                i += 1
            return "".join(buf)
        if ch == "r" and i + 1 < n and text[i + 1] in '"#':
            j = i + 1
            hashes = 0
            while j < n and text[j] == "#":
                hashes += 1
                j += 1
            if j < n and text[j] == '"':
                end = text.find('"' + "#" * hashes, j + 1)
                return text[j + 1:] if end == -1 else text[j + 1:end]
        if ch in ";)]":
            return None
        i += 1
    return None


def strip_sql_comments(sql: str) -> str:
    """去掉 `--` 行注释与 `/* */` 块注释，跳过单引号字符串。"""
    out = []
    i, n = 0, len(sql)
    while i < n:
        if sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j == -1 else j
        elif sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            i = n if j == -1 else j + 2
        elif sql[i] == "'":
            j = i + 1
            while j < n:
                if sql[j] == "'":
                    if j + 1 < n and sql[j + 1] == "'":
                        j += 2
                        continue
                    j += 1
                    break
                j += 1
            out.append(sql[i:j])
            i = j
        else:
            out.append(sql[i])
            i += 1
    return "".join(out)


def is_top_level_count(sql: str | None) -> bool:
    """最外层 SELECT 的返回表达式是否就是 `COUNT(*)`（子查询里的 COUNT 不算）。"""
    if not sql:
        return False
    s = strip_sql_comments(sql)
    m = re.search(r"\bSELECT\b", s, re.I)
    if not m:
        return False
    depth, i, n = 0, m.end(), len(s)
    while i < n:
        ch = s[i]
        if ch in "'\"":
            j = s.find(ch, i + 1)
            i = n if j == -1 else j + 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            if depth == 0:
                break
            depth -= 1
        elif depth == 0 and (ch == ";" or re.match(r"\bFROM\b", s[i:], re.I)):
            break
        i += 1
    expr = s[m.end():i].strip()
    expr = RE_SELECT_TAIL_ALIAS.sub("", expr)
    while expr.startswith("(") and expr.endswith(")"):
        expr = expr[1:-1].strip()
    return bool(RE_TOP_COUNT.fullmatch(expr))


def allowed_types(column: dict) -> set[str]:
    if column["type"] == "ARRAY":
        return ARRAY_TYPES_BY_UDT.get(column.get("udt", ""), set())
    return ALLOWED.get(column["type"], set())


def type_matches(rust: str, candidates: list[dict], allowed: set[str]) -> bool:
    inner = unwrap_option(rust)
    if inner in allowed:
        return True
    return bool(RE_JSON_WRAPPER.fullmatch(inner)) and any(
        c["type"] in JSON_WRAPPER_TYPES for c in candidates
    )


def norm_type(t: str) -> str:
    """去空白与小写模块路径：`sqlx::types::Json<serde_json::Value>` → `Json<Value>`。"""
    return RE_MODULE_PATH.sub("", t.strip().replace(" ", ""))


def unwrap_option(t: str) -> str:
    """`Option<i32>` / `Option<DateTime<Utc>>` 按内层类型核对（nullable 是另一维度）。"""
    m = re.fullmatch(r"Option<(.+)>", t)
    return unwrap_option(m.group(1)) if m else t


def cmd_refresh() -> int:
    try:
        import asyncpg
    except ImportError:
        print("ERROR: 需要 asyncpg（用 <PY_PROJECT>/.venv/Scripts/python.exe）", file=sys.stderr)
        return 1
    cfg = {}
    for line in env_file().read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip().strip('"').strip("'")
    uri = cfg["DATABASE_URI"].replace("postgresql+asyncpg://", "postgres://").split("?")[0]

    async def go():
        conn = await asyncpg.connect(uri)
        rows = await conn.fetch(
            "SELECT table_name, column_name, data_type, is_nullable, udt_name "
            "FROM information_schema.columns WHERE table_schema='public' "
            "ORDER BY table_name, ordinal_position"
        )
        await conn.close()
        return [
            {
                "table": r["table_name"],
                "column": r["column_name"],
                "type": r["data_type"],
                "nullable": r["is_nullable"] == "YES",
                "udt": r["udt_name"],
            }
            for r in rows
        ]

    cols = asyncio.run(go())
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    with SNAPSHOT.open("w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({"columns": cols}, ensure_ascii=False, indent=1) + "\n")
    tables = len({c["table"] for c in cols})
    print(f"OK 快照 {len(cols)} 列 / {tables} 表 -> {SNAPSHOT}")
    return 0


def load_snapshot() -> list[dict]:
    if not SNAPSHOT.is_file():
        raise SystemExit("ERROR: 无 schema 快照，先跑 `refresh`")
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))["columns"]


def collect_sites() -> list[dict]:
    sites = []
    for p in sorted(REPO.rglob("*.rs")):
        text = p.read_text(encoding="utf-8")
        lines = text.splitlines()
        starts, acc = [], 0
        for ln in text.splitlines(keepends=True):
            starts.append(acc)
            acc += len(ln)
        for lineno, line in enumerate(lines, 1):
            for m in RE_TURBO.finditer(line):
                sites.append({"file": str(p.relative_to(ROOT)), "line": lineno,
                              "rust": norm_type(m.group(1)), "column": m.group(2), "form": "turbofish"})
            for m in RE_LET.finditer(line):
                sites.append({"file": str(p.relative_to(ROOT)), "line": lineno,
                              "rust": norm_type(m.group(1)), "column": m.group(2), "form": "let"})
            for m in RE_SCALAR.finditer(line):
                # 只看这次 query_scalar 调用的 SQL 字面量；非字面量 SQL 归为 unknown。
                sql = first_string_literal(text, starts[lineno - 1] + m.end())
                column = "count(*)" if is_top_level_count(sql) else ""
                sites.append({"file": str(p.relative_to(ROOT)), "line": lineno,
                              "rust": norm_type(m.group(1)), "column": column, "form": "query_scalar"})
    return sites


def cmd_check(args) -> int:
    cols = load_snapshot()
    by_name: dict[str, list[dict]] = {}
    for c in cols:
        by_name.setdefault(c["column"], []).append(c)
    sites = collect_sites()
    bad, ok, unknown, partial = [], 0, 0, 0
    for s in sites:
        col = s["column"]
        if s["form"] == "query_scalar" and col != "count(*)":
            # SQL 表达式不是 COUNT(*) 时，静态无法确定列类型。
            unknown += 1
            continue
        if col == "count(*)":
            # SQL COUNT(*) 恒为 int8；query_scalar 的目标类型必须是 i64。
            if unwrap_option(s["rust"]) not in {"i64"}:
                bad.append((s, "COUNT(*) 是 int8，需要 i64"))
            else:
                ok += 1
            continue
        candidates = by_name.get(col, [])
        if not candidates:
            unknown += 1
            continue  # SQL 别名 / 表达式列，静态无法判定
        types = {c["type"] for c in candidates}
        allowed = set().union(*(allowed_types(c) for c in candidates))
        if not allowed:
            unknown += 1
        elif type_matches(s["rust"], candidates, allowed):
            ok += 1
            if len(types) > 1:
                partial += 1
        else:
            where = ", ".join(f"{c['table']}.{c['column']}:{c['type']}" for c in candidates[:3])
            bad.append((s, f"PG 允许 {sorted(allowed)}，实际 {s['rust']}（{where}）"))
    print(f"# schema lint：{len(sites)} 个取值点 / 快照 {len(cols)} 列\n")
    print(f"- 匹配：{ok}（其中多表同名 {partial}）")
    print(f"- 无法判定：{unknown}（SQL 别名 / 表达式列，属正常）")
    print(f"- **疑似类型不匹配：{len(bad)}**")
    for s, why in bad[:30]:
        print(f"  - {s['file']}:{s['line']}  {s['form']} {s['rust']} <- {s['column']}：{why}")
    if args.json:
        print("\n" + json.dumps({"ok": ok, "unknown": unknown, "bad": [
            {"site": s, "reason": why} for s, why in bad]}, ensure_ascii=False, indent=2))
    # 只作提示，不因多表同名/无法判定而阻断；确定不匹配才非零。
    return 1 if bad else 0


def cmd_column(name: str) -> int:
    cols = [c for c in load_snapshot() if c["column"] == name]
    if not cols:
        print(f"库中无列名 {name}")
        return 1
    print(f"{name}: {len(cols)} 处")
    for c in cols[:40]:
        print(f"  {c['table']:38s} {c['type']:28s} nullable={c['nullable']}")
    print(f"  -> 建议 Rust 类型: {sorted(set().union(*(allowed_types(c) for c in cols))) or '未映射'}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("refresh").set_defaults(func=lambda a: cmd_refresh())
    p = sub.add_parser("check")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_check)
    p = sub.add_parser("column")
    p.add_argument("name")
    p.set_defaults(func=lambda a: cmd_column(a.name))
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
