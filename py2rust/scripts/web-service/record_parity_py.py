#!/usr/bin/env python3
# 用途：parity「Python 侧响应」离线基线录制/校验器，Web 服务专档工具链。
#       Rust 反复改代码时不再需要每次起 Python 服务重跑全部 case；
#       基线冻结后由 parity.sh --replay 只打 Rust 侧，复用 parity_diff.py 对比。
# 红线（见 verification.md）：不导入 app.main、不启动 Python 服务、不改 Python 源码、
#       不发写接口、不打印任何凭据/token 值。
# 环境：本机 Python 的 os.remove 会被 safe-delete 垫片劫持进回收站，
#       故本脚本**永不删除文件**，只覆盖同名文件；replay 只消费 manifest 列出的条目。
# 命令：
#   python scripts/record_parity_py.py record [--from-run <output/parity/<run>>]
#   python scripts/record_parity_py.py check
#   python scripts/record_parity_py.py testclient [--promote]
import argparse
import hashlib
import json
import shutil
import sys

from _config import crate_root, env_file, py_ref, rs_root
from datetime import datetime, timezone
from pathlib import Path

ROOT = rs_root()
PY_REF = py_ref()
CASES = crate_root() / "tests/parity/cases"
PARITY_OUT = ROOT / "output/parity"
RECORDINGS = PARITY_OUT / "recordings"
MANIFEST = RECORDINGS / "manifest.json"
SUFFIX = ".py.txt"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_cfg() -> dict:
    cfg = {}
    for line in env_file().read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        cfg[k.strip()] = v.strip().strip('"').strip("'")
    return cfg


def load_cases() -> list[dict]:
    out = []
    for p in sorted(CASES.rglob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        d["_name"] = d.get("name") or p.stem
        out.append(d)
    return out


def raw_from_response(status: int, headers: dict, text: str) -> str:
    """合成 curl -i 格式，供 parity_diff.parse_raw 消费（传输层头会被它忽略）。"""
    lines = [f"HTTP/1.1 {status} OK"]
    for k, v in headers.items():
        if k.lower() not in {"date", "server", "content-length", "connection", "keep-alive"}:
            lines.append(f"{k}: {v}")
    return "\n".join(lines) + "\n\n" + text


def db_fingerprint() -> str | None:
    """粗粒度库指纹：pg_stat_user_tables 的 n_live_tup 汇总哈希。

    仅作**漂移提示**（统计值非精确 count，autovacuum 也会变），check 时只 WARN 不阻断。
    """
    try:
        import asyncio

        import asyncpg

        cfg = read_cfg()
        uri = cfg["DATABASE_URI"].replace("postgresql+asyncpg://", "postgres://").split("?")[0]

        async def go() -> str:
            conn = await asyncpg.connect(uri)
            rows = await conn.fetch(
                "SELECT relname, n_live_tup FROM pg_stat_user_tables "
                "WHERE schemaname='public' ORDER BY relname"
            )
            await conn.close()
            return sha("|".join(f"{r['relname']}:{r['n_live_tup']}" for r in rows).encode())

        return asyncio.run(go())
    except Exception as exc:  # 连库失败不阻断录制
        return f"unavailable:{type(exc).__name__}"


def contract_fingerprint(cases: list[dict]) -> str:
    """case 定义（契约）指纹：内容变了就必须重录。"""
    return sha("".join(sha(json.dumps(c, sort_keys=True, ensure_ascii=False).encode()) for c in cases).encode())


def pick_source(explicit: str | None, names: set[str]) -> Path:
    if explicit:
        d = Path(explicit)
        if not d.is_dir():
            raise SystemExit(f"ERROR: --from-run 目录不存在: {d}")
        return d
    runs = sorted(
        (
            d
            for d in PARITY_OUT.iterdir()
            if d.is_dir()
            and d.name != "recordings"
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


def write_manifest(source: str, cases: list[dict], files: dict[str, str]) -> None:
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
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def cmd_record(args) -> int:
    cases = load_cases()
    names = {c["_name"] for c in cases}
    src = pick_source(args.from_run, names)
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
    cases = load_cases()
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
    if type(a) is not type(b) and not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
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
    业务模块 的 router（依赖 COM / gencache 的模块）全部 FileNotFoundError，
    装配数不足会让 401 case 录成 404（见 pitfalls.md）。这里换成仓库内可写目录。"""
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


def cmd_testclient(args) -> int:
    """进程内 ASGI 录制（不启动服务）。与现有基线逐字段比对，报告装配覆盖率。

    只用于「契约变更后想免起服务重录」的场景；默认只报告，加 --promote 才替换基线。
    """
    ensure_win32_temp()
    sys.path.insert(0, str(PY_REF))
    import importlib

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    import redis.asyncio as aioredis

    from app.core.dependencies import get_db, get_db_log
    from app.core.exceptions import register_exception_handlers
    from app.utils.redis import DictCacheService, get_cache, get_redis
    from parity_diff import strip_paths  # 与双跑判定同口径的 case 级剔除

    cfg = read_cfg()
    uri = cfg["DATABASE_URI"].split("?")[0]
    engine = create_async_engine(uri, pool_pre_ping=True)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    app = FastAPI()
    loaded, failed = [], []
    for p in sorted((PY_REF / "app").rglob("*router.py")):
        mod = "app." + ".".join(p.relative_to(PY_REF / "app").with_suffix("").parts)
        try:
            m = importlib.import_module(mod)
            router = getattr(m, "router", None)
            if router is not None:
                app.include_router(router)
                loaded.append(mod)
        except Exception as exc:
            failed.append(f"{mod}: {type(exc).__name__}")
    register_exception_handlers(app)

    async def override_get_db():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    # Redis 依赖 override：连**真实本地 Redis**（同 .env REDIS_URL）——carousel 等
    # cache-aside 接口的 get_cache 依赖 request.state.dict_cache，TestClient 无
    # lifespan 装配，不补则 500（AttributeError）。
    redis_client = aioredis.from_url(cfg["REDIS_URL"], decode_responses=False)

    async def override_get_redis():
        return redis_client

    async def override_get_cache():
        return DictCacheService(redis_client)

    app.dependency_overrides[get_redis] = override_get_redis
    app.dependency_overrides[get_cache] = override_get_cache
    log_uri = cfg.get("DATABASE_URI_LOG", "").split("?")[0]
    if log_uri:
        log_engine = create_async_engine(log_uri, pool_pre_ping=True)
        log_factory = async_sessionmaker(log_engine, expire_on_commit=False)

        async def override_get_db_log():
            async with log_factory() as session:
                yield session

        app.dependency_overrides[get_db_log] = override_get_db_log

    # 鉴权依赖**不 override**：29 个无 token 401 case 必须保留真实鉴权行为。
    cases = load_cases()
    out = PARITY_OUT / f"testclient-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    out.mkdir(parents=True, exist_ok=True)
    files, agree, mismatch, errors, drift, added = {}, 0, 0, 0, 0, 0
    with TestClient(app, raise_server_exceptions=False) as client:
        for c in cases:
            name = c["_name"]
            path = c.get("path") or "/system_dict_data/list"
            if c.get("query"):
                path += "?" + c["query"]
            try:
                kwargs: dict = {}
                if c.get("multipart"):
                    spec = c["multipart"]
                    kwargs["data"] = spec.get("fields") or {}
                    f = spec.get("file")
                    if f:
                        kwargs["files"] = {
                            f.get("field") or "resume_file": (
                                f["filename"],
                                (f.get("content_text") or "").encode(),
                                f.get("content_type") or "application/octet-stream",
                            )
                        }
                elif c.get("content_type"):
                    kwargs["content"] = b""
                    kwargs["headers"] = {"content-type": c["content_type"]}
                else:
                    kwargs["json"] = c.get("body")
                r = client.request(c.get("method") or "GET", path, **kwargs)
                raw = raw_from_response(r.status_code, dict(r.headers), r.text)
                (out / f"{name}{SUFFIX}").write_text(raw, encoding="utf-8", newline="\n")
                files[name] = sha(raw.encode())
                base = RECORDINGS / f"{name}{SUFFIX}"
                if base.is_file():
                    old = base.read_text(encoding="utf-8", errors="replace")
                    try:
                        a = json.loads(old.partition("\n\n")[2])
                        b = json.loads(raw.partition("\n\n")[2])
                        fields = c.get("ignore_fields") or []
                        if fields:
                            strip_paths(a, fields)
                            strip_paths(b, fields)
                        issues = diff_paths(a, b, "body")
                    except json.JSONDecodeError:
                        issues = ["body: 非 JSON 无法比较"]
                    # view_count 是详情接口写副作用 + 请求顺序造成的确定性漂移（见 pitfalls.md），
                    # 与装配正确性无关，单独归类；其余差异才是可能的契约/装配问题。
                    real = [i for i in issues if "view_count" not in i]
                    volatile = [i for i in issues if "view_count" in i]
                    if real:
                        mismatch += 1
                        print(f"  DIFF {name}: {real[:3]}")
                    elif volatile:
                        drift += 1
                    else:
                        agree += 1
                else:
                    # 基线无此文件 = 新增 case（补充基线），不算契约差异。
                    added += 1
            except Exception as exc:
                errors += 1
                print(f"  ERROR {name}: {type(exc).__name__}: {str(exc)[:100]}")
    print(f"\n装配：成功 {len(loaded)} router / 失败 {len(failed)}")
    for f in failed[:8]:
        print(f"  skip {f}")
    print(f"对照基线：一致 {agree} / 契约差异 {mismatch} / 新增 {added} / 已知漂移 {drift} / 异常 {errors}（共 {len(cases)}）")
    if drift:
        print("  已知漂移均为 view_count（写副作用 + 请求顺序），非装配问题")
    print(f"产物：{out}（未替换基线）")
    print("注意：本模式真实执行 GET 详情接口，view_count 会 +1（同实时双跑）。"
          "易变字段须按 验证文档 §5 登记 ignore_fields，勿直接用本产物覆盖基线。")
    if args.promote:
        if errors or mismatch or drift:
            print("ERROR: 存在异常/契约差异/已知漂移，拒绝 --promote（基线请用 record --from-run）",
                  file=sys.stderr)
            return 1
        for name in files:
            shutil.copyfile(out / f"{name}{SUFFIX}", RECORDINGS / f"{name}{SUFFIX}")
        write_manifest(f"testclient:{out.name}", cases, files)
        print(f"OK 已提升为基线（{len(files)} case）")
    return 0 if errors == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("record", help="从历史实时双跑产物冻结 Python 响应基线")
    p.add_argument("--from-run", help="指定 output/parity/<run>；缺省自动挑最新完整 run")
    p.set_defaults(func=cmd_record)
    p = sub.add_parser("check", help="校验基线完整性与契约/库漂移")
    p.set_defaults(func=cmd_check)
    p = sub.add_parser("testclient", help="进程内 ASGI 录制并与基线比对（不启服务）")
    p.add_argument("--promote", action="store_true", help="零差异时提升为新基线")
    p.set_defaults(func=cmd_testclient)
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
