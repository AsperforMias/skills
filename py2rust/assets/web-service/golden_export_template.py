#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0 AND MIT
"""golden 导出脚本模板 —— 按实际项目替换 按项目填写 部分。

红线：
- NEVER 导入应用入口模块（lifespan 可能触发写副作用）；只 include 需要的 router。
- 进程内 TestClient，不启动服务、不开端口。
- 一个脚本同会话产出 golden + parity case + HTTP 原始响应快照。
- 只读；会写库的接口需在 case 里登记 ignore_fields 并同会话立即测试。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from _config import parse_env_file

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

PY_REF = Path(os.environ["FSC_PY_REF"])
RS_ROOT = Path(os.environ["FSC_RS_ROOT"])
sys.path.insert(0, str(PY_REF))

# 按项目填写 换成项目实际的依赖 / router / 异常处理器
# from app.core.dependencies import get_db
# from app.core.exceptions import register_exception_handlers
# from app.<module>.router import router as target_router

GOLDEN = RS_ROOT / "crates/<crate>/tests/golden"
CASES = RS_ROOT / "crates/<crate>/tests/parity/cases/<batch>"
RECORDINGS = RS_ROOT / "output/parity/recordings"

# (name, path, expected_status, purpose)
GOLDEN_DEFS: list[tuple[str, str, int, str]] = [
    # ("list_default", "/some/api", 200, "默认分页"),
    # ("list_bad_page", "/some/api?pageNum=0", 400, "分页校验"),
    # ("detail_404", "/some/api/999999", 404, "不存在"),
]

# 需要登录态 / 管理员的 case 单独列出，按最小范围覆盖依赖
PARITY_DEFS: list[tuple[str, str, int, str]] = [
    # ("no_token", "/some/secure/api", 401, "无 token -> 401"),
]


def read_cfg() -> dict:
    return parse_env_file(os.environ["FSC_ENV_FILE"])


def build_app() -> FastAPI:
    cfg = read_cfg()
    uri = cfg["DATABASE_URI"].split("?")[0]
    factory = async_sessionmaker(create_async_engine(uri, pool_pre_ping=True), expire_on_commit=False)

    app = FastAPI()
    # app.include_router(target_router)
    # register_exception_handlers(app)   # 必须：否则 400/404 文案与生产不一致

    async def override_get_db():
        async with factory() as session:
            yield session

    # app.dependency_overrides[get_db] = override_get_db
    # 注意：无 token 401 的 case 不要覆盖鉴权依赖。
    return app


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def write_json(path: Path, obj) -> None:
    write_text(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def raw_from_response(status: int, headers, text: str) -> str:
    # multi_items() 逐行保留重复头（如多条 Set-Cookie）；httpx 的 items() 会把它们拼成一行。
    lines = [f"HTTP/1.1 {status} OK"]
    for k, v in headers.multi_items():
        if k.lower() not in {"date", "server", "content-length", "connection", "keep-alive"}:
            lines.append(f"{k}: {v}")
    return "\n".join(lines) + "\n\n" + text


def main() -> int:
    app = build_app()
    with TestClient(app, raise_server_exceptions=False) as client:
        for name, path, expected, _purpose in GOLDEN_DEFS:
            r = client.get(path)
            assert r.status_code == expected, f"{name}: 期望 {expected}，实际 {r.status_code} {r.text[:200]}"
            write_json(GOLDEN / f"<batch>_{name}.json", r.json())
            write_text(
                RECORDINGS / f"<batch>_{name}.py.txt",
                raw_from_response(r.status_code, r.headers, r.text),
            )
            # GOLDEN_DEFS 的 recordings 只有存在同名 case 时才会被回放；
            # 不同步补写 case 的话这些快照是死资产（不进 manifest、回放用不到）。
            write_json(CASES / f"<batch>_{name}.json", {
                "name": f"<batch>_{name}", "method": "GET", "path": path, "query": "",
                "headers": {}, "body": None, "expected_status": expected,
                "purpose": "golden 快照回放",
            })
            print(f"OK golden {name} status={expected}")

    for name, path, expected, purpose in PARITY_DEFS:
        write_json(CASES / f"{name}.json", {
            "name": name, "method": "GET", "path": path, "query": "",
            "headers": {}, "body": None, "expected_status": expected,
            "purpose": purpose,
        })
        print(f"OK case {name} expect={expected}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
