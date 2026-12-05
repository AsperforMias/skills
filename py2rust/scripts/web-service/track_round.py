#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0 AND MIT
# 用途：轮次台账 —— 记录每次 verify-docker.sh 动作（耗时 / 退出码），批次收尾
#       用 report 复盘「钱花在哪一轮」，analyze 定位「时间花在哪个动作」并给加速判据。
#       verify-docker.sh 已在每次 docker run 后自动调用本脚本（失败不影响构建结果）。
# 命令：
#   python scripts/track_round.py record --action test --seconds 106 --exit 0 \
#          [--phase compile] [--note "cache=on inc=1"]
#   python scripts/track_round.py report  [--last 20]
#   python scripts/track_round.py analyze [--days 7]
from __future__ import annotations

import argparse
import json
import os
from collections import defaultdict

from _config import rs_root
from datetime import datetime, timezone

LOG = rs_root() / "output/rounds.jsonl"


def _load() -> list[dict]:
    if not LOG.is_file():
        return []
    rows = []
    for line in LOG.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def _pct(values: list[int], q: float) -> int:
    """线性插值分位数；空列表返回 0。"""
    if not values:
        return 0
    s = sorted(values)
    if len(s) == 1:
        return s[0]
    pos = (len(s) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return round(s[lo] + (s[hi] - s[lo]) * (pos - lo))


def cmd_record(a) -> int:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    row = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "action": a.action,
        "seconds": a.seconds,
        "exit": a.exit,
        "note": a.note or "",
    }
    if a.phase:
        row["phase"] = a.phase
    with LOG.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return 0


def cmd_report(a) -> int:
    rows = _load()
    if not rows:
        print("尚无轮次记录（跑一次 verify-docker.sh 即自动记录）")
        return 0
    by: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by[r["action"]].append(r)
    print(f"# 轮次台账：共 {len(rows)} 轮 / 累计 {sum(r['seconds'] for r in rows)} 秒\n")
    print("| 动作 | 轮数 | 累计秒 | 失败轮 | 平均秒 |")
    print("|---|---|---|---|---|")
    for action, rs in sorted(by.items(), key=lambda kv: -sum(r["seconds"] for r in kv[1])):
        total = sum(r["seconds"] for r in rs)
        failed = sum(1 for r in rs if r["exit"] != 0)
        print(f"| {action} | {len(rs)} | {total} | {failed} | {total // len(rs)} |")
    print(f"\n最近 {a.last} 轮：")
    for r in rows[-a.last :]:
        flag = "OK" if r["exit"] == 0 else f"FAIL({r['exit']})"
        note = r.get("note", "")
        print(f"  {r['at']}  {r['action']:14s} {r['seconds']:4d}s  {flag}  {note}")
    return 0


def cmd_analyze(a) -> int:
    """按动作 / 按日 拆解耗时，输出瓶颈排名与恶化趋势。"""
    rows = _load()
    if not rows:
        print("尚无轮次记录（跑一次 verify-docker.sh 即自动记录）")
        return 0

    if a.days > 0:
        rows = [r for r in rows if r.get("at", "") >= f"{a.since_date()}"]
    if not rows:
        print(f"# 耗时分析：最近 {a.days} 天没有轮次记录（窗口为空）\n")
        return 0

    total = sum(r["seconds"] for r in rows)
    print(f"# 耗时分析：{len(rows)} 轮 / 累计 {total}s（{total / 3600:.1f} 小时）\n")

    by: dict[str, list[int]] = defaultdict(list)
    for r in rows:
        by[r["action"]].append(r["seconds"])

    print("## 1. 动作瓶颈排名（按累计耗时）\n")
    print("| 动作 | 轮数 | 中位 | p90 | 最大 | 累计 | 占比 |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    for action, vals in sorted(by.items(), key=lambda kv: -sum(kv[1])):
        s = sum(vals)
        share = s / total * 100 if total else 0
        print(
            f"| {action} | {len(vals)} | {_pct(vals, 0.5)} | {_pct(vals, 0.9)} | "
            f"{max(vals)} | {s} | {share:.1f}% |"
        )

    top_action = max(by.items(), key=lambda kv: sum(kv[1]))[0]
    print(f"\n## 2. 按日中位趋势（只看耗时最大的动作 `{top_action}`，避免动作配比变化造成假趋势）\n")
    days: dict[str, list[int]] = defaultdict(list)
    for r in rows:
        if r["action"] == top_action:
            days[r.get("at", "")[:10]].append(r["seconds"])
    print("| 日期 | 轮数 | 中位 | p90 |")
    print("|---|---:|---:|---:|")
    day_keys = sorted(days)
    for d in day_keys:
        vals = days[d]
        print(f"| {d} | {len(vals)} | {_pct(vals, 0.5)} | {_pct(vals, 0.9)} |")

    if len(day_keys) >= 2:
        first, last = day_keys[0], day_keys[-1]
        f_med, l_med = _pct(days[first], 0.5), _pct(days[last], 0.5)
        arrow = "恶化" if l_med > f_med else ("改善" if l_med < f_med else "持平")
        print(
            f"\n趋势：{first} 中位 {f_med}s → {last} 中位 {l_med}s，"
            f"**{arrow}**（{l_med - f_med:+d}s）"
        )

    print("\n## 3. 判据对照（目标值可用 FSC_TARGET_TEST_SECONDS / FSC_TARGET_SERVE_SECONDS 覆盖）\n")
    print("| 判据 | 目标 | 当前 | 结果 |")
    print("|---|---:|---:|---|")
    def env_int(name: str, default: int) -> int:
        try:
            return int(os.environ.get(name, default))
        except ValueError:
            return default

    for action, target in (
        ("test", env_int("FSC_TARGET_TEST_SECONDS", 70)),
        ("serve", env_int("FSC_TARGET_SERVE_SECONDS", 20)),
    ):
        if action in by:
            cur = _pct(by[action], 0.5)
            print(f"| {action} 中位 | ≤{target}s | {cur}s | {'达标' if cur <= target else '未达标'} |")
        else:
            print(f"| {action} 中位 | ≤{target}s | 无数据 | — |")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("record")
    p.add_argument("--action", required=True)
    p.add_argument("--seconds", type=int, required=True)
    p.add_argument("--exit", type=int, required=True)
    p.add_argument("--phase", default="", help="细分阶段（compile/test/startup 等）")
    p.add_argument("--note", default="")
    p.set_defaults(func=cmd_record)

    p = sub.add_parser("report")
    p.add_argument("--last", type=int, default=15)
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("analyze")
    p.add_argument("--days", type=int, default=0, help="只看最近 N 天；0 = 全部")
    p.set_defaults(func=cmd_analyze)

    a = ap.parse_args()
    if a.cmd == "analyze" and not hasattr(a, "since_date"):
        # 把 --days 换算成日期下界，闭包进命名空间供 cmd_analyze 使用
        from datetime import timedelta

        cutoff = (datetime.now(timezone.utc) - timedelta(days=a.days)).date().isoformat()
        a.since_date = lambda: cutoff
    return a.func(a)


if __name__ == "__main__":
    raise SystemExit(main())
