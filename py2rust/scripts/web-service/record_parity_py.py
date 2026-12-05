#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0 AND MIT
# 用途：parity「Python 侧响应」离线基线录制/校验器，Web 服务专档工具链。
#       Rust 反复改代码时不再需要每次起 Python 服务重跑全部 case；
#       基线冻结后由 parity.sh --replay 只打 Rust 侧，复用 parity_diff.py 对比。
# 红线（见 verification.md）：不导入 app.main、不启动 Python 服务、不改 Python 源码、
#       不发写接口、不打印任何凭据/token 值。
# 文件：本脚本只覆盖同名文件、不删除旧文件；基线目录可能残留历史文件，
#       replay 只消费 manifest 列出的条目。
# 命令：
#   python scripts/record_parity_py.py record [--from-run <output/parity/<run>>]
#   python scripts/record_parity_py.py check
#   python scripts/record_parity_py.py testclient [--promote]
# testclient 需要 FSC_TESTCLIENT_HOOK 指向项目适配模块（或 .py 文件），
# 模块须提供 build_app(session_factory, cfg) -> (app, loaded, failed)。
from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.util
import json
import os
import re
import shutil
import sys

from _config import (  # py_ref 只在 testclient 解析
    asyncpg_engine_uri,
    env_file,
    load_cases,
    parse_env_file,
    postgres_uri,
    py_ref,
    recorded_dir,
    rs_root,
)
from datetime import datetime, timezone
from parity_diff import apply_case_normalization, compare_headers, parse_raw
from pathlib import Path

ROOT = rs_root()
PARITY_OUT = ROOT / "output/parity"
RECORDINGS = recorded_dir()
MANIFEST = RECORDINGS / "manifest.json"
SUFFIX = ".py.txt"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def read_cfg() -> dict:
    # 统一走 _config.parse_env_file：支持 export 前缀、成对引号与行内注释。
    return parse_env_file(env_file())


def raw_from_response(status: int, headers, body: bytes) -> bytes:
    """合成 curl -i 格式的原始字节，供 parity_diff.parse_raw 消费（传输层头会被它忽略）。

    headers 接受 httpx.Headers（重复头逐行保留）或 dict / (k, v) 二元组序列；
    不要用 dict(r.headers) 收敛：重复响应头会被逗号拼接成单行，与 parity_diff
    的逐条列表形状不一致。body 传 `r.content`：`r.text` 会按字符集解码并替换
    非法字节，录下的就不再是服务实际返回的内容。
    """
    items = (
        headers.multi_items() if hasattr(headers, "multi_items")
        else headers.items() if hasattr(headers, "items")
        else headers
    )
    lines = [f"HTTP/1.1 {status} OK"]
    for k, v in items:
        if k.lower() not in {"date", "server", "content-length", "connection", "keep-alive"}:
            lines.append(f"{k}: {v}")
    return ("\n".join(lines) + "\n\n").encode("utf-8") + body


def db_fingerprint() -> str | None:
    """粗粒度库指纹：pg_stat_user_tables 的 n_live_tup 汇总哈希。

    仅作**漂移提示**（统计值非精确 count，autovacuum 也会变），check 时只 WARN 不阻断。
    """
    try:
        import asyncio

        import asyncpg

        cfg = read_cfg()
        uri = postgres_uri(cfg["DATABASE_URI"])

        async def go() -> str:
            conn = await asyncpg.connect(uri)
            rows = await conn.fetch(
                "SELECT relname, n_live_tup FROM pg_stat_user_tables "
                "WHERE schemaname='public' ORDER BY relname"
            )
            await conn.close()
            return sha("|".join(f"{r['relname']}:{r['n_live_tup']}" for r in rows).encode())

        return asyncio.run(go())
    # 连库失败、未配置 .env（离线回放不需要 Python 侧）都不阻断录制与校验。
    except (Exception, SystemExit) as exc:
        return f"unavailable:{type(exc).__name__}"


def contract_fingerprint(cases: list[dict]) -> str:
    """case 定义（契约）指纹：内容变了就必须重录。"""
    ordered = sorted(cases, key=lambda c: c.get("_name", ""))
    return sha("".join(
        sha(json.dumps(c, sort_keys=True, ensure_ascii=False).encode()) for c in ordered
    ).encode())


def pick_source(explicit: str | None, names: set[str]) -> Path:
    if explicit:
        d = Path(explicit)
        if not d.is_dir():
            raise SystemExit(f"ERROR: --from-run 目录不存在: {d}")
        return d
    # 基线目录可能就在 output/parity/ 下（FSC_RECORDED_DIR），它没有 run.json，不能当来源。
    baseline = RECORDINGS.resolve()
    runs = sorted(
        (
            d
            for d in PARITY_OUT.iterdir()
            if d.is_dir()
            and d.name != "recordings"
            and d.resolve() != baseline
            and not d.name.startswith(("replay-", "testclient-", "selftest-"))
        ),
        key=lambda d: d.stat().st_mtime,
        reverse=True,
    )
    for d in runs:
        got = {p.name[: -len(SUFFIX)] for p in d.glob(f"*{SUFFIX}")}
        if names <= got:
            return d
    raise SystemExit(
        "ERROR: 未找到覆盖当前全部 case 的历史双跑产物。"
        "请先跑一次实时 parity.sh，或用 `testclient` 子命令进程内录制。"
    )


def write_manifest(source: str, cases: list[dict], files: dict[str, str],
                   router_count: int | None = None) -> None:
    RECORDINGS.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema": 1,
        "source": source,
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "case_count": len(cases),
        "contract_fingerprint": contract_fingerprint(cases),
        "db_fingerprint": db_fingerprint(),
        "files": files,
    }
    if router_count is not None:
        manifest["router_count"] = router_count
    write_text(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")


def cmd_fingerprint(args) -> int:
    cases = list(load_cases().values())
    print(json.dumps({
        "schema": 1,
        "contract_fingerprint": contract_fingerprint(cases),
        "case_count": len(cases),
        "cases": sorted(c["_name"] for c in cases),
    }, ensure_ascii=False))
    return 0


def cmd_record(args) -> int:
    cases = list(load_cases().values())
    names = {c["_name"] for c in cases}
    src = pick_source(args.from_run, names)
    meta_path = src / "run.json"
    if not meta_path.is_file():
        print(f"ERROR: 来源缺少 {meta_path}（旧 run 无契约指纹），请重新实时双跑后再 record", file=sys.stderr)
        return 1
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta.get("contract_fingerprint") != contract_fingerprint(cases):
        print("ERROR: 来源 run 的 case 契约与当前 cases/*.json 不一致 → 需重新双跑", file=sys.stderr)
        return 1
    if set(meta.get("cases") or []) != names:
        print("ERROR: 来源 run 的 case 集合与当前定义不一致 → 需重新双跑", file=sys.stderr)
        return 1
    RECORDINGS.mkdir(parents=True, exist_ok=True)
    files = {}
    for name in sorted(names):
        s = src / f"{name}{SUFFIX}"
        if not s.is_file():
            raise SystemExit(f"ERROR: 来源缺少 {s}")
        data = s.read_bytes()
        (RECORDINGS / f"{name}{SUFFIX}").write_bytes(data)
        files[name] = sha(data)
    write_manifest(str(src), cases, files)
    print(f"OK 录制基线 {len(files)} case  <- {src}")
    print(f"   manifest: {MANIFEST}")
    print("   下一步: bash scripts/parity.sh --replay（只需 Rust 服务在 18080）")
    return 0


def cmd_check(args) -> int:
    cases = list(load_cases().values())
    names = {c["_name"] for c in cases}
    if not MANIFEST.is_file():
        print("ERROR: 尚无基线，先跑 `record`", file=sys.stderr)
        return 1
    m = json.loads(MANIFEST.read_text(encoding="utf-8"))
    bad = []
    if set(m.get("files", {})) != names:
        bad.append(f"case 集合不一致（基线 {len(m.get('files', {}))} / 当前 {len(names)}）")
    if m.get("contract_fingerprint") != contract_fingerprint(cases):
        bad.append("case 契约已变更（cases/*.json 内容变化）→ 需重录")
    for name, want in m.get("files", {}).items():
        p = RECORDINGS / f"{name}{SUFFIX}"
        if not p.is_file() or sha(p.read_bytes()) != want:
            bad.append(f"基线文件缺失或被改动: {name}")
    now = db_fingerprint()
    if now != m.get("db_fingerprint"):
        print(f"WARN 库指纹与录制时不同（{m.get('db_fingerprint')} -> {now}）；"
              "若成片差异出现在数值/时间字段，先按数据漂移排查（见 pitfalls.md）")
    if bad:
        for b in bad:
            print(f"ERROR: {b}", file=sys.stderr)
        return 1
    print(f"OK 基线有效：{len(names)} case，契约指纹一致（来源 {m['source']}）")
    return 0


def diff_paths(a, b, path="") -> list[str]:
    """聚合全部差异路径（与 parity_diff.diff 同口径，供 testclient 自检）。"""
    def numeric(x) -> bool:
        return isinstance(x, (int, float)) and not isinstance(x, bool)

    if type(a) is not type(b) and not (numeric(a) and numeric(b)):
        return [f"{path}: 类型 {type(a).__name__} != {type(b).__name__}"]
    if isinstance(a, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(f"{path}.{k}: 只在一侧存在")
            else:
                out.extend(diff_paths(a[k], b[k], f"{path}.{k}"))
        return out
    if isinstance(a, list):
        if len(a) != len(b):
            return [f"{path}: 数组长度 {len(a)} != {len(b)}"]
        out = []
        for i, (x, y) in enumerate(zip(a, b)):
            out.extend(diff_paths(x, y, f"{path}[{i}]"))
        return out
    return [] if a == b else [f"{path}: 值不一致"]


def ensure_win32_temp() -> None:
    """Windows 上 pywin32 gencache 用 Win32 `GetTempPath()`：Git Bash 里 TEMP=/tmp
    是 POSIX 路径，Win32 视为非法 → 回退 C:\\WINDOWS\\gen_py（不可写）→ 导入
    依赖 COM / gencache 的 router 会 FileNotFoundError，装配数不足可能把 401 录成 404。
    这里换成仓库内可写目录。"""
    if sys.platform != "win32":
        return
    import os

    cur = os.environ.get("TEMP") or os.environ.get("TMP") or ""
    if len(cur) >= 3 and cur[1] == ":" and cur[2] in "\\/":
        return
    fallback = ROOT / "output" / "tmp"
    fallback.mkdir(parents=True, exist_ok=True)
    os.environ["TEMP"] = str(fallback)
    os.environ["TMP"] = str(fallback)


def load_hook(spec: str):
    """加载项目适配模块：`pkg.module` 或 `.py` 文件路径。"""
    if spec.endswith(".py") or os.sep in spec or (os.altsep and os.altsep in spec):
        path = Path(spec)
        if not path.is_file():
            raise SystemExit(f"ERROR: FSC_TESTCLIENT_HOOK 文件不存在: {path}")
        loader = importlib.util.spec_from_file_location("fsc_testclient_hook", path)
        if loader is None or loader.loader is None:
            raise SystemExit(f"ERROR: 无法加载 hook: {path}")
        module = importlib.util.module_from_spec(loader)
        loader.loader.exec_module(module)
    else:
        module = importlib.import_module(spec)
    build_app = getattr(module, "build_app", None)
    if not callable(build_app):
        raise SystemExit("ERROR: FSC_TESTCLIENT_HOOK 模块缺少 build_app(session_factory, cfg)")
    return build_app


def resolve_headers(raw: dict) -> dict:
    out = {}
    for key, value in raw.items():
        value = str(value)
        value = re.sub(
            r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}",
            lambda m: os.environ.get(m.group(1), ""),
            value,
        )
        if value.startswith("env:"):
            value = os.environ.get(value[4:], "")
        if value:
            out[key] = value
    return out


def cmd_testclient(args) -> int:
    """进程内 ASGI 录制（不启动服务）。与现有基线逐字段比对，报告装配覆盖率。

    只用于「契约变更后想免起服务重录」的场景；默认只报告，加 --promote 才替换基线。
    项目差异通过 FSC_TESTCLIENT_HOOK 注入，脚本本身不硬编码任何应用内部模块。
    """
    ensure_win32_temp()
    sys.path.insert(0, str(py_ref()))

    from fastapi.testclient import TestClient
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    hook_spec = os.environ.get("FSC_TESTCLIENT_HOOK", "").strip()
    if not hook_spec:
        print("ERROR: testclient 需要 FSC_TESTCLIENT_HOOK 指向项目适配模块（见 README）",
              file=sys.stderr)
        return 1
    build_app = load_hook(hook_spec)

    cfg = read_cfg()
    engine = create_async_engine(asyncpg_engine_uri(cfg["DATABASE_URI"]), pool_pre_ping=True)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    result = build_app(factory, cfg)
    if not (isinstance(result, tuple) and len(result) == 3):
        print("ERROR: build_app 必须返回 (app, loaded, failed)", file=sys.stderr)
        return 1
    app, loaded, failed = result

    old_router_count = None
    if MANIFEST.is_file():
        old_router_count = json.loads(MANIFEST.read_text(encoding="utf-8")).get("router_count")
    router_mismatch = old_router_count is not None and len(loaded) != old_router_count
    if router_mismatch:
        print(f"  WARN 装配数 {len(loaded)} != 上次 {old_router_count}", file=sys.stderr)

    cases = list(load_cases().values())
    non_get = [c["_name"] for c in cases if (c.get("method") or "GET").upper() != "GET"]
    if non_get:
        print(f"ERROR: testclient 只录制 GET；以下 case 非 GET: {non_get[:8]}", file=sys.stderr)
        return 1

    out = PARITY_OUT / f"testclient-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    out.mkdir(parents=True, exist_ok=True)
    files, agree, mismatch, errors, added = {}, 0, 0, 0, 0
    with TestClient(app, raise_server_exceptions=False) as client:
        for c in cases:
            name = c["_name"]
            path = c.get("path") or "/"
            if c.get("query"):
                path += "?" + c["query"]
            expected = c.get("expected_status")
            try:
                kwargs: dict = {}
                headers = resolve_headers(c.get("headers") or {})
                if c.get("multipart"):
                    spec = c["multipart"]
                    kwargs["data"] = spec.get("fields") or {}
                    f = spec.get("file")
                    if f:
                        kwargs["files"] = {
                            f.get("field") or "file": (
                                f["filename"],
                                (f.get("content_text") or "").encode(),
                                f.get("content_type") or "application/octet-stream",
                            )
                        }
                    if any(k.lower() == "content-type" for k in headers):
                        print(f"  WARN {name} 是 multipart case，忽略声明的 Content-Type"
                              "（boundary 由客户端生成）", file=sys.stderr)
                        headers = {k: v for k, v in headers.items()
                                   if k.lower() != "content-type"}
                elif c.get("content_type"):
                    kwargs["content"] = b""
                    headers.setdefault("content-type", c["content_type"])
                elif c.get("body") is not None:
                    kwargs["json"] = c["body"]
                if headers:
                    kwargs["headers"] = headers
                r = client.request(c.get("method") or "GET", path, **kwargs)
                raw = raw_from_response(r.status_code, r.headers, r.content)
                (out / f"{name}{SUFFIX}").write_bytes(raw)
                files[name] = sha(raw)

                status_issues = []
                if expected is not None and r.status_code != expected:
                    status_issues.append(f"status: 期望 {expected}，实际 {r.status_code}")
                base = RECORDINGS / f"{name}{SUFFIX}"
                if base.is_file():
                    # 两侧都按字节解析，非 JSON body 才能逐字节比较。
                    old_status, old_headers, old_body, old_json_err = parse_raw(
                        base.read_bytes()
                    )
                    _, cur_headers, cur_body, cur_json_err = parse_raw(raw)
                    if old_status != r.status_code:
                        status_issues.insert(0, f"status: 基线 {old_status} != 当前 {r.status_code}")
                    header_issues = compare_headers(
                        old_headers,
                        cur_headers,
                        # 与 parity_diff 一致：响应头名按小写比较。
                        {h.strip().lower() for h in (c.get("ignore_headers") or [])},
                    )
                    if old_json_err or cur_json_err:
                        body_issues = ["body: 声明 JSON 但无法解析"]
                    else:
                        apply_case_normalization(old_body, c)
                        apply_case_normalization(cur_body, c)
                        body_issues = diff_paths(old_body, cur_body, "body")
                    issues = status_issues + header_issues + body_issues
                    if issues:
                        mismatch += 1
                        print(f"  DIFF {name}: {issues[:3]}")
                    else:
                        agree += 1
                else:
                    if status_issues:
                        mismatch += 1
                        print(f"  DIFF {name}: {status_issues[:3]}")
                    else:
                        added += 1
            except Exception as exc:
                errors += 1
                print(f"  ERROR {name}: {type(exc).__name__}: {str(exc)[:100]}")
    print(f"\n装配：成功 {len(loaded)} router / 失败 {len(failed)}")
    for f in failed[:8]:
        print(f"  skip {f}")
    print(f"对照基线：一致 {agree} / 契约差异 {mismatch} / 新增 {added} / 异常 {errors}（共 {len(cases)}）")
    print(f"产物：{out}（未替换基线）")
    print("注意：本模式真实执行 GET 接口；会写库的接口须在 case 登记 ignore_fields。")
    if args.promote:
        if failed or errors or mismatch or router_mismatch:
            print("ERROR: 存在装配失败/异常/契约差异/装配数变化，拒绝 --promote"
                  "（基线请用 record --from-run）", file=sys.stderr)
            return 1
        RECORDINGS.mkdir(parents=True, exist_ok=True)
        for name in files:
            shutil.copyfile(out / f"{name}{SUFFIX}", RECORDINGS / f"{name}{SUFFIX}")
        write_manifest(f"testclient:{out.name}", cases, files, len(loaded))
        print(f"OK 已提升为基线（{len(files)} case）")
    return 1 if (errors or failed) else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("record", help="从历史实时双跑产物冻结 Python 响应基线")
    p.add_argument("--from-run", help="指定 output/parity/<run>；缺省自动挑最新完整 run")
    p.set_defaults(func=cmd_record)
    p = sub.add_parser("check", help="校验基线完整性与契约/库漂移")
    p.set_defaults(func=cmd_check)
    p = sub.add_parser("fingerprint", help="输出当前 case 契约指纹（parity.sh 写入 run.json）")
    p.set_defaults(func=cmd_fingerprint)
    p = sub.add_parser("testclient", help="进程内 ASGI 录制并与基线比对（不启服务）")
    p.add_argument("--promote", action="store_true", help="零差异时提升为新基线")
    p.set_defaults(func=cmd_testclient)
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
