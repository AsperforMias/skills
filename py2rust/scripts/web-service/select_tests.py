#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0 AND MIT
"""变更影响面选测：由 git diff 推出只需跑哪些测试套。

配置（环境变量）：
  FSC_RS_ROOT   必需，Rust 项目根
  FSC_CRATE     crate 相对路径，默认 crates/app
  FSC_TEST_MAP  可选，JSON 文件路径，内容形如 {"域目录名": ["测试套名", ...]}。
                不配置时不按域映射，未命中的改动一律保守退回全量。

用法：
  python select_tests.py --args [--since COMMIT] [--explain]
  默认输出选中的测试套名；--args 输出可直接拼进 cargo test 的参数。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from _config import crate, crate_root, rs_root

TESTS_DIR = crate_root() / "tests"
ALL_TESTS = sorted(p.stem for p in TESTS_DIR.glob("*.rs"))
GLOBAL_FILES = {
    "Cargo.toml", "Cargo.lock", "lib.rs", "main.rs", "router.rs", "mod.rs",
    "state.rs", "db.rs", "auth.rs", "error.rs", "config.rs",
    "config.toml", "rust-toolchain.toml", "build.rs",
}


def domain_map() -> dict[str, list[str]]:
    p = os.environ.get("FSC_TEST_MAP", "").strip()
    if p and Path(p).is_file():
        return json.loads(Path(p).read_text(encoding="utf-8"))
    return {}


def common_consumers() -> list[str]:
    """引用 tests/common 的测试套（改公共断言只需跑它们）。"""
    return sorted(
        p.stem for p in TESTS_DIR.glob("*.rs")
        if "mod common;" in p.read_text(encoding="utf-8")
    )


def changed_files(since: str | None) -> list[str]:
    root = str(rs_root())
    # -z + core.quotepath=off：非 ASCII 路径不被加引号、含空格路径不按行拆错；
    # 引号路径会让前缀匹配和扩展名判断双双失败（实测导致定向选择漏判）。
    git = ["git", "-c", "core.quotepath=off"]
    cmds = [
        git + ["-C", root, "diff", "--name-only", "-z"],
        git + ["-C", root, "diff", "--cached", "--name-only", "-z"],
    ]
    if since:
        cmds.append(git + ["-C", root, "diff", "--name-only", f"{since}..HEAD", "-z"])
    # 未跟踪的新文件（如新增 migrations/*.sql）不影响 git diff 输出，但同样影响测试选择。
    cmds.append(git + ["-C", root, "ls-files", "--others", "--exclude-standard", "-z"])
    out: set[str] = set()
    failed = False
    for cmd in cmds:
        try:
            r = subprocess.run(cmd, capture_output=True, check=False)
        except OSError as exc:
            print(f"WARN: git 失败（{' '.join(cmd[5:])}）：{exc}", file=sys.stderr)
            failed = True
            continue
        if r.returncode != 0:
            err = r.stderr.decode("utf-8", "replace").strip()
            print(f"WARN: git 失败（{' '.join(cmd[5:])}）：{err}", file=sys.stderr)
            failed = True
            continue
        out.update(
            x for x in r.stdout.decode("utf-8", "surrogateescape").split("\0") if x
        )
    if failed:
        print("WARN: 改动集不完整，保守退回全量", file=sys.stderr)
        return []
    return sorted(out)


def select(files: list[str]) -> tuple[list[str], list[str], bool]:
    """返回 (选中的测试套, 理由, 是否全量)。"""
    prefix = crate().replace("\\", "/").strip("/")
    if prefix == ".":
        prefix = ""

    def inside_crate(f: str) -> bool:
        # 按路径组件边界匹配：crates/app 不能吃掉 crates/app-worker。
        return not prefix or f == prefix or f.startswith(prefix + "/")

    dm = domain_map()
    reasons: list[str] = []
    direct: set[str] = set()
    for f in files:
        if not inside_crate(f):
            # workspace 清单 / 工具链 / 配置 / 兄弟 crate 都可能影响本 crate。
            if (
                Path(f).name in GLOBAL_FILES
                or f.endswith((".rs", ".toml", ".lock"))
            ):
                return ALL_TESTS, [f"crate 外依赖/配置改动 {f} -> 全量"], True
            if f.endswith(".md"):
                continue
            # workspace 根的 migrations/、.sqlx/ 等无法证明与本 crate 无关（编译期宏
            # 或运行时可能读取）：无法归类的路径一律全量，不做定向选择。
            return ALL_TESTS, [f"crate 外无法归类的改动 {f} -> 全量"], True
        rel = f[len(prefix):].lstrip("/")
        if Path(f).name in GLOBAL_FILES:
            return ALL_TESTS, [f"公共层改动 {f} -> 全量"], True
        if rel.startswith("tests/"):
            if rel.startswith("tests/parity/"):
                # parity case 只被双跑脚本读取；golden 由 cargo test 断言，不在此列。
                reasons.append(f"{f} -> 双跑资产，不触发 cargo test（改跑 parity --replay）")
                continue
            if "/common/" in rel:
                consumers = common_consumers()
                direct.update(consumers)
                reasons.append(f"{f} -> 公共断言，只跑引用方 {consumers}")
                continue
            stem = Path(f).stem
            if f.endswith(".rs") and stem in ALL_TESTS:
                direct.add(stem)
                reasons.append(f"{f} -> 直接改动测试套 {stem}")
            else:
                return ALL_TESTS, [f"tests/ 公共资源改动 {f} -> 全量"], True
            continue
        if not rel.startswith("src/"):
            if rel.endswith(".md"):
                continue
            # migrations / templates / .sqlx 等会被编译期宏或运行时读取，无法定向。
            return ALL_TESTS, [f"crate 内非源码改动 {f} -> 全量"], True
        # src/<layer>/<domain>/... 或 src/<layer>/<domain>.rs
        parts = rel.split("/")
        if len(parts) < 3:
            return ALL_TESTS, [f"无法分类的源码路径 {f} -> 全量"], True
        domain = parts[2]
        if domain and domain.endswith(".rs"):
            domain = domain[:-3]
        if domain and domain in dm:
            reasons.append(f"{f} -> 域 {domain}")
        else:
            return ALL_TESTS, [f"未配置域映射 {domain} -> 全量（可设 FSC_TEST_MAP）"], True
    picked = set(direct)
    for r in reasons:
        if "-> 域 " in r:
            picked.update(dm.get(r.split("-> 域 ")[1].strip(), []))
    if not picked:
        return ALL_TESTS, ["无可判定改动 -> 全量"], True
    picked &= set(ALL_TESTS)
    return sorted(picked), reasons, False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--since", help="额外纳入 <commit>..HEAD 的改动")
    ap.add_argument("--args", action="store_true", help="输出 cargo test 参数而非测试套名")
    ap.add_argument("--explain", action="store_true", help="打印映射理由")
    a = ap.parse_args()
    files = changed_files(a.since)
    picked, reasons, full = select(files)
    if a.args:
        print("" if full else " ".join(f"--test {t}" for t in picked))
    else:
        print("ALL (全量)" if full else " ".join(picked))
    if a.explain:
        print(f"\n改动文件 {len(files)} 个：", file=sys.stderr)
        for f in files[:20]:
            print(f"  {f}", file=sys.stderr)
        for r in reasons[:20]:
            print(f"  {r}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
