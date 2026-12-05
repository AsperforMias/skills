#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0 AND MIT
# 用途：preflight 静态自查表 —— 1 秒扫完、不占容器轮次。把写码后的接线与
#       case 完整性检查脚本化，重点防两类已发生过的事故：
#       (1) 新增子域忘了在聚合器接线 / router.rs 忘了 merge（曾因容器 fmt 回退
#           导致某个域的两条路由 404）；
#       (2) CTE 常量缺主体 SELECT（曾致 500）。
# 另查 parity case 完整性（重名 / 路径 / ignore_fields 前缀 / 与基线一致）。
# 红线：纯静态只读，不编译、不连库、不发请求。
# 命令：python scripts/preflight.py [--strict]   # --strict 时 WARN 返回非零
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

from _config import cases_dir, crate_root, rs_root

ROOT = rs_root()
SRC = crate_root() / "src"
ROUTES = SRC / "routes"
REPO = SRC / "repo"
CASES = cases_dir()
# 纯辅助模块（无路由），不参与接线检查。
HELPER_MODULES = {m for m in os.environ.get("FSC_HELPER_MODULES", "").split() if m}
RECORDINGS = ROOT / "output/parity/recordings"


def declared_modules(text: str) -> set[str]:
    return set(re.findall(r"^\s*(?:pub\s+)?mod\s+(\w+)\s*;", text, re.M))


# fn 签名到函数体的左花括号：名字、返回类型。
# 参数里可能有 `State(state): State<AppState>` 这样的括号，故用惰性匹配。
RE_FN_HEAD = re.compile(
    r"\bfn\s+(\w+)\s*(?:<[^>{;]*>)?\s*\([^;{]*?\)\s*(?:->\s*([^{;]*?))?\s*\{",
    re.S,
)
RE_USE = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?use\s[^;]*;", re.M | re.S)
# 注释、字符串与字符字面量：遮蔽后花括号配对与 `X::` 统计只看代码本身。
RE_NOT_CODE = re.compile(
    r"//[^\n]*"
    r"|/\*.*?\*/"
    r'|b?r(#*)".*?"\1'
    r'|b?"(?:[^"\\]|\\.)*"'
    r"|b?'(?:[^'\\\n]|\\[^\n]+?)'",
    re.S,
)


def mask_non_code(text: str) -> str:
    """把注释与字面量替换为等长空白（保留换行），位置与原文一一对应。"""
    return RE_NOT_CODE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)


def router_bodies(text: str) -> list[str]:
    """组装路由的顶层函数体：名为 router，或返回类型含 `Router` 的 fn。

    顶层 router.rs 只约定文件名，函数可以叫 build_router / app 等，按返回类型认。
    函数体按花括号配对截取；impl 块、mod 块里的 fn 不算，以免把测试辅助或
    未被调用的方法当作接线证据。返回的函数体已遮蔽注释与字面量。
    """
    code = mask_non_code(text)
    bodies = []
    depth = 0
    pos = 0
    for m in RE_FN_HEAD.finditer(code):
        if m.start() < pos:
            continue
        depth += code.count("{", pos, m.start()) - code.count("}", pos, m.start())
        pos = m.end()
        start = pos
        inner = 1
        while inner and pos < len(code):
            ch = code[pos]
            inner += (ch == "{") - (ch == "}")
            pos += 1
        name, ret = m.group(1), m.group(2) or ""
        if depth == 0 and (name == "router" or re.search(r"\bRouter\b", ret)):
            bodies.append(code[start : pos - 1])
    return bodies


def wired_modules(text: str) -> set[str]:
    """路由函数体里出现的模块限定引用 `X::...`。

    两种注册写法都要认：聚合域用 `X::router()`（含 .merge 与链式起点），
    明细域用 `.route(path, get(X::handler))`。只看 `X::router()` 会漏报明细域。

    只统计路由函数体内的引用，没有路由函数的文件不贡献接线证据：
    文件其他位置的 `use super::detail::DetailDto` 也含 `X::` 形式，把整个文件
    算进去会让「声明了但未接线」的域被无关 use 骗过检查。
    """
    return {m for body in router_bodies(text) for m in re.findall(r"\b(\w+)::", body)}


def check_wiring() -> list[str]:
    warns = []
    if not (ROUTES / "mod.rs").is_file() or not (SRC / "router.rs").is_file():
        return ["缺少 routes/mod.rs 或 src/router.rs，无法检查接线（确认 FSC_CRATE / FSC_RS_ROOT）"]
    # 顶层：routes/mod.rs 的 pub mod 必须在 router.rs 里被 X::router() 引用
    top = (ROUTES / "mod.rs").read_text(encoding="utf-8")
    router_rs = (SRC / "router.rs").read_text(encoding="utf-8")
    declared = declared_modules(top)
    if router_bodies(router_rs):
        wired = wired_modules(router_rs)
    else:
        # 认不出路由函数时退回全文（去掉 use 语句），并提示人工确认。
        warns.append("router.rs 未找到名为 router 或返回 Router 的函数，按全文（不含 use）检查接线")
        wired = set(re.findall(r"\b(\w+)::", RE_USE.sub("", mask_non_code(router_rs))))
    for mod in sorted(declared - wired):
        warns.append(f"顶层域 `{mod}` 已 pub mod 但 router.rs 未 merge/引用")
    # 聚合域：每个 routes/<域>/mod.rs 的子模块必须出现在 router() 里。
    # handler 也常被同级子路由的 router() 引用，判定范围扩到该域目录下所有 .rs。
    for mod_rs in sorted(ROUTES.glob("*/mod.rs")):
        text = mod_rs.read_text(encoding="utf-8")
        subs = declared_modules(text)
        if not subs or not router_bodies(text):
            continue
        wired_subs = wired_modules(text)
        for peer in mod_rs.parent.rglob("*.rs"):
            if peer != mod_rs:
                wired_subs |= wired_modules(peer.read_text(encoding="utf-8"))
        for sub in sorted(subs - wired_subs - HELPER_MODULES):
            warns.append(f"{mod_rs.parent.name}/mod.rs：子域 `{sub}` 已声明但 router() 未接线")
    return warns


def sql_constants(path: Path) -> list[tuple[str, str]]:
    text = path.read_text(encoding="utf-8")
    out = []
    for m in re.finditer(r"const\s+(\w+)\s*:\s*&str\s*=\s*(.*?);\s*\n", text, re.S):
        pieces = re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(2))
        out.append((m.group(1), " ".join(pieces)))
    return out


def check_cte() -> list[str]:
    warns = []
    for p in sorted(REPO.rglob("*.rs")):
        for name, sql in sql_constants(p):
            if not re.search(r"\bWITH\b", sql, re.I):
                continue
            selects = len(re.findall(r"\bSELECT\b", sql, re.I))
            if selects < 2:
                warns.append(
                    f"{p.relative_to(ROOT)}::{name} 含 WITH 但只有 {selects} 个 SELECT"
                    "（CTE 可能缺主体 SELECT）"
                )
    return warns


def case_files() -> list[Path]:
    """与 _config.load_cases / parity.sh 一致的 case 发现规则：顶层 + 一层嵌套。"""
    return sorted(CASES.glob("*.json")) + sorted(CASES.glob("*/*.json"))


def check_cases() -> list[str]:
    warns = []
    files = case_files()
    # 更深的 case 双跑永远不会执行，单独报出来，不计入 case 数。
    deep = sorted(set(CASES.rglob("*.json")) - set(files))
    for p in deep:
        warns.append(
            f"case 嵌套超过一层，双跑不会执行: {p.relative_to(CASES).as_posix()}"
        )
    seen: dict[str, str] = {}
    names = set()
    for f in files:
        try:
            c = json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            warns.append(f"case JSON 解析失败: {f.name}: {exc}")
            continue
        name = c.get("name") or f.stem
        if name in seen:
            warns.append(f"case 重名 `{name}`（{seen[name]} 与 {f.name} 会互相覆盖响应文件）")
        seen[name] = f.name
        names.add(name)
        path = c.get("path") or ""
        if not path.startswith("/"):
            warns.append(f"{f.name}: path 不以 / 开头（{path!r}）")
        for p in c.get("ignore_fields") or []:
            if p.startswith("body."):
                warns.append(f"{f.name}: ignore_fields 不该带 body. 前缀（{p}）")
    manifest = RECORDINGS / "manifest.json"
    if manifest.is_file():
        m = json.loads(manifest.read_text(encoding="utf-8"))
        baseline = set(m.get("files", {}))
        if baseline != names:
            missing = sorted(baseline - names)
            extra = sorted(names - baseline)
            warns.append(
                f"基线 case 集合与当前不一致：基线多 {len(missing)} / 当前多 {len(extra)}"
                "（契约变更后需 record 重录）"
            )
    return warns


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--strict", action="store_true", help="有 WARN 时返回非零（供 CI）")
    args = ap.parse_args()
    checks = [
        ("路由接线", check_wiring()),
        ("CTE 主体 SELECT", check_cte()),
        ("parity case 完整性", check_cases()),
    ]
    total = 0
    print("# preflight 静态自查（不编译、不连库）\n")
    for title, warns in checks:
        total += len(warns)
        print(f"## {title}: {'PASS' if not warns else f'{len(warns)} WARN'}")
        for w in warns[:20]:
            print(f"  - {w}")
        print()
    # 统计信息（不判定）
    handlers = sum(
        len(re.findall(r"pub\s+async\s+fn", p.read_text(encoding="utf-8")))
        for p in ROUTES.rglob("*.rs")
    )
    goldens = len(list((crate_root() / "tests/golden").glob("*.json")))
    print(f"信息：route 层 pub async fn {handlers} 处 / parity case {len(case_files())} 个"
          f" / golden {goldens} 个")
    print(f"\n合计 {total} 个 WARN" + ("（--strict 生效，返回 1）" if total and args.strict else ""))
    return 1 if total and args.strict else 0


if __name__ == "__main__":
    raise SystemExit(main())
