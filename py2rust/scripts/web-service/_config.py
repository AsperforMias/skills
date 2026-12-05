# SPDX-License-Identifier: Apache-2.0 AND MIT
"""通用配置：所有路径由环境变量提供，包内不含任何机器特定路径。

必需：FSC_RS_ROOT（Rust 项目根）
按需：FSC_PY_REF（Python 项目根）、FSC_ENV_FILE（.env 路径）、
      FSC_CRATE（crate 相对路径，默认 crates/app）、
      FSC_RECORDED_DIR（冻结基线目录，默认 <FSC_RS_ROOT>/output/parity/recordings）
"""
from __future__ import annotations

import json
import os
import re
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


def recorded_dir() -> Path:
    # 与 parity.sh 的 ${FSC_RECORDED_DIR:-...} 同口径：空串视为未设，其余原样使用（不 strip），
    # 否则 check 与 --replay 的复制步骤可能读到两个不同目录。
    v = os.environ.get("FSC_RECORDED_DIR", "")
    return Path(v) if v else rs_root() / "output/parity/recordings"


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

    以引号开头的值取到同种闭合引号为止，其后只允许空白或 `#` 注释；无引号的值
    在第一个「空白 + `#`」处截断（空格或 TAB 均可）。闭合引号后跟其他文字时按原样
    保留整个值，不猜测意图。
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
        cfg[key] = _env_value(value.strip())
    return cfg


def _env_value(value: str) -> str:
    if value[:1] in ("'", '"'):
        end = value.find(value[0], 1)
        if end != -1:
            rest = value[end + 1:].strip()
            if not rest or rest.startswith("#"):
                return value[1:end]
        return value
    comment = re.search(r"\s#", value)
    return value[: comment.start()].rstrip() if comment else value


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

