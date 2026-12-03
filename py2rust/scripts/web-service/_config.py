# SPDX-License-Identifier: Apache-2.0 AND MIT
"""通用配置：所有路径由环境变量提供，包内不含任何机器特定路径。

必需：FSC_RS_ROOT（Rust 项目根）
按需：FSC_PY_REF（Python 项目根）、FSC_ENV_FILE（.env 路径）、
      FSC_CRATE（crate 相对路径，默认 crates/app）
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import parse_qsl, urlencode


def _need(name: str) -> str:
    v = os.environ.get(name, "").strip()
    if not v:
        raise SystemExit(f"ERROR: 请设置环境变量 {name}（参见 assets/config.example.env）")
    return v


def rs_root() -> Path:
    return Path(_need("FSC_RS_ROOT"))


def py_ref() -> Path:
    return Path(_need("FSC_PY_REF"))


def env_file() -> Path:
    v = os.environ.get("FSC_ENV_FILE", "").strip()
    return Path(v) if v else py_ref() / ".env"


def crate() -> str:
    return os.environ.get("FSC_CRATE", "crates/app").strip().strip("/")


def crate_root() -> Path:
    return rs_root() / crate()


def cases_dir() -> Path:
    v = os.environ.get("FSC_CASES_DIR", "").strip()
    return Path(v) if v else crate_root() / "tests/parity/cases"


def load_cases() -> dict[str, dict]:
    """读取顶层 `cases/*.json` 与嵌套 `cases/*/*.json`，按 case name 索引。

    顶层与嵌套使用同一套归一化配置；重名时后读到的嵌套 case 覆盖顶层，
    preflight 会把重名报成 WARN。
    """
    out: dict[str, dict] = {}
    root = cases_dir()
    if not root.is_dir():
        return out
    files = sorted(root.glob("*.json")) + sorted(root.glob("*/*.json"))
    for p in files:
        try:
            case = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(case, dict):
            continue
        case["_name"] = case.get("name") or p.stem
        out[case["_name"]] = case
    return out

def parse_env_file(path) -> dict:
    """统一的 .env 解析：支持 `export KEY=v`、成对引号、行内注释。

    此前 record_parity_py / schema_lint / golden_export_template 各拷贝一份
    简化解析：`export KEY=v` 被解析成键 `export KEY`，`KEY="x" # note` 被解析成
    `x" # note`。三处现在都改用本函数，行为只有一份。
    """
    cfg: dict = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("\'", '"'):
            value = value[1:-1]
        else:
            # 行内注释：引号外以 ` # ` 起头的部分丢弃。
            hash_pos = value.find(" #")
            if hash_pos != -1:
                value = value[:hash_pos].rstrip()
        cfg[key] = value
    return cfg


def postgres_uri(sqlalchemy_uri: str) -> str:
    """把 SQLAlchemy URL 换成裸 postgres:// 供 asyncpg 使用，保留查询参数。

    旧实现 `split("?")[0]` 会把 sslmode 等连接参数一起丢掉，导致需要参数的
    数据库连不上。
    """
    uri = sqlalchemy_uri.replace("postgresql+asyncpg://", "postgres://")
    scheme, sep, rest = uri.partition("://")
    if not sep:
        return uri
    head, has_query, query = rest.partition("?")
    return f"{scheme}://{head}?{query}" if has_query else f"{scheme}://{head}"


def asyncpg_engine_uri(sqlalchemy_uri: str) -> str:
    """把 .env 中的数据库 URL 换成 create_async_engine 可用的 SQLAlchemy URL。

    方言固定为 `postgresql+asyncpg`（SQLAlchemy 不认裸 `postgres://`）。asyncpg 方言
    把查询参数原样作为 `asyncpg.connect` 的关键字参数，而 asyncpg 只有 `ssl`、没有
    libpq 的 `sslmode`，所以 `sslmode` 改名为 `ssl`，其余参数保留。
    """
    scheme, sep, rest = sqlalchemy_uri.partition("://")
    if not sep:
        return sqlalchemy_uri
    if scheme in ("postgres", "postgresql"):
        scheme = "postgresql+asyncpg"
    head, has_query, query = rest.partition("?")
    if not has_query:
        return f"{scheme}://{head}"
    params = [
        ("ssl" if key == "sslmode" else key, value)
        for key, value in parse_qsl(query, keep_blank_values=True)
    ]
    return f"{scheme}://{head}?{urlencode(params)}"

