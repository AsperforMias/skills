"""通用配置：所有路径由环境变量提供，包内不含任何机器特定路径。

必需：FSC_RS_ROOT（Rust 项目根）
按需：FSC_PY_REF（Python 项目根）、FSC_ENV_FILE（.env 路径）、
      FSC_CRATE（crate 相对路径，默认 crates/app）
"""
from __future__ import annotations

import os
from pathlib import Path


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
