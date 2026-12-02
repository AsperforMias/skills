#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0 AND MIT
"""非 JSON 产物的语义对照（xlsx / zip / bytes），随技能包 scripts/ 目录分发。"""
from __future__ import annotations

import argparse
import math
import struct
import sys
import zipfile
from pathlib import Path


def _ulp_diff(a: float, b: float) -> int:
    """两个 float 的 bit pattern 距离（ULP 差）。"""
    ia = struct.unpack("<q", struct.pack("<d", a))[0]
    ib = struct.unpack("<q", struct.pack("<d", b))[0]
    return abs(ia - ib)


def cmp_xlsx(py_path: Path, rs_path: Path, rel_tol: float) -> int:
    try:
        from openpyxl import load_workbook
    except ImportError:
        print("ERROR: xlsx 对照需要 openpyxl（pip install openpyxl）", file=sys.stderr)
        return 2

    wa = load_workbook(py_path, data_only=True, read_only=True)
    wb = load_workbook(rs_path, data_only=True, read_only=True)
    # data_only=True 读不到未缓存公式（两侧都会是 None），另开一份保留公式文本的视图。
    fa = load_workbook(py_path, data_only=False, read_only=True)
    fb = load_workbook(rs_path, data_only=False, read_only=True)
    names_a, names_b = wa.sheetnames, wb.sheetnames
    if names_a != names_b:
        print(f"FAIL sheet 列表不同: {names_a} != {names_b}")
        return 1

    failed = 0
    tolerated: list[tuple[str, int, int, int]] = []
    for name in names_a:
        rows_a = list(wa[name].iter_rows(values_only=True))
        rows_b = list(wb[name].iter_rows(values_only=True))
        frows_a = list(fa[name].iter_rows(values_only=True))
        frows_b = list(fb[name].iter_rows(values_only=True))
        if len(rows_a) != len(rows_b):
            print(f"FAIL [{name}] 行数 {len(rows_a)} != {len(rows_b)}")
            failed += 1
            continue
        if len(frows_a) != len(rows_a) or len(frows_b) != len(rows_b):
            print(f"FAIL [{name}] 公式视图行数异常，无法逐格核对")
            failed += 1
            continue
        for r, (ra, rb, fr_a, fr_b) in enumerate(
            zip(rows_a, rows_b, frows_a, frows_b), 1
        ):
            if len(ra) != len(rb):
                print(f"FAIL [{name}] 第 {r} 行列数 {len(ra)} != {len(rb)}")
                failed += 1
                continue
            for c, (x, y, fx, fy) in enumerate(zip(ra, rb, fr_a, fr_b), 1):
                is_formula = (
                    isinstance(fx, str) and fx.startswith("=")
                ) or (isinstance(fy, str) and fy.startswith("="))
                if is_formula:
                    # 公式单元格按公式文本比对：同一公式视为等价，不依赖缓存值。
                    if fx != fy:
                        print(f"FAIL [{name}] ({r},{c}) 公式不同: {fx!r} != {fy!r}")
                        failed += 1
                    continue
                if isinstance(x, bool) != isinstance(y, bool):
                    print(f"FAIL [{name}] ({r},{c}) 布尔/数值类型不同: {x!r} != {y!r}")
                    failed += 1
                elif isinstance(x, float) and isinstance(y, float):
                    ulp = _ulp_diff(x, y)
                    if not math.isclose(x, y, rel_tol=rel_tol, abs_tol=0.0):
                        print(f"FAIL [{name}] ({r},{c}) 浮点 {x!r} != {y!r} (ulp={ulp})")
                        failed += 1
                    elif ulp:
                        # 仅因显式 --rel-tol 才放行：这是登记的容差，不是「值一致」。
                        tolerated.append((name, r, c, ulp))
                elif x != y:
                    print(f"FAIL [{name}] ({r},{c}) {x!r} != {y!r}")
                    failed += 1
                    if failed > 20:
                        print("... 差异过多，只打印前 20 条")
                        return 1
    if tolerated:
        print(f"NOTE 容差内差异 {len(tolerated)} 处（rel_tol={rel_tol} 为显式登记，"
              f"仍不等价于 Python 参考值）: {tolerated[:5]}")
    if failed:
        return 1
    if tolerated:
        print(f"OK xlsx 在显式容差 rel_tol={rel_tol} 内通过（{len(names_a)} 个 sheet，"
              f"{len(tolerated)} 处浮点差异需人工核对）")
    else:
        print(f"OK xlsx 逐格一致（{len(names_a)} 个 sheet，精确比较）")
    return 0


def cmp_zip(py_path: Path, rs_path: Path, unordered: bool) -> int:
    with zipfile.ZipFile(py_path) as za, zipfile.ZipFile(rs_path) as zb:
        ia, ib = za.infolist(), zb.infolist()
        if unordered:
            ea = sorted((i.filename, za.read(i)) for i in ia)
            eb = sorted((i.filename, zb.read(i)) for i in ib)
            if len(ea) != len(eb):
                print(f"FAIL 条目数不同: {len(ea)} != {len(eb)}")
                return 1
            for (na, ca), (nb, cb) in zip(ea, eb):
                if na != nb:
                    print(f"FAIL 首个条目名不同: {na} != {nb}")
                    return 1
                if ca != cb:
                    print(f"FAIL 条目内容不同: {na} ({len(ca)}B vs {len(cb)}B) "
                          f"head={ca[:40]!r} / {cb[:40]!r}")
                    return 1
            print(f"OK zip 逐条一致（{len(ea)} 个条目，unordered=True）")
            return 0
        if len(ia) != len(ib):
            print(f"FAIL 条目数不同: {len(ia)} != {len(ib)}")
            return 1
        for pos, (x, y) in enumerate(zip(ia, ib), 1):
            if x.filename != y.filename:
                print(f"FAIL 第 {pos} 条目名不同: {x.filename} != {y.filename}")
                return 1
            a, b = za.read(x), zb.read(y)
            if a != b:
                at, bt = a[:40], b[:40]
                print(f"FAIL 条目内容不同: {x.filename} ({len(a)}B vs {len(b)}B) "
                      f"head={at!r} / {bt!r}")
                return 1
    print(f"OK zip 逐条一致（{len(ia)} 个条目，unordered=False）")
    return 0


def cmp_bytes(py_path: Path, rs_path: Path) -> int:
    a, b = py_path.read_bytes(), rs_path.read_bytes()
    if len(a) != len(b):
        print(f"FAIL 长度不同: {len(a)} != {len(b)}")
        return 1
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            print(f"FAIL 首个差异在第 {i} 字节: 0x{x:02x} != 0x{y:02x}")
            return 1
    print(f"OK 逐字节一致（{len(a)} 字节）")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="非 JSON 产物语义对照")
    sub = p.add_subparsers(dest="kind", required=True)

    q = sub.add_parser("xlsx", help="逐格对照（需要 openpyxl）")
    q.add_argument("python_file", type=Path)
    q.add_argument("rust_file", type=Path)
    q.add_argument("--rel-tol", type=float, default=0.0,
                   help="浮点相对容差；默认 0（必须逐格相等）。显式传入才视为已登记的放行")

    q = sub.add_parser("zip", help="条目名与内容逐条对照")
    q.add_argument("python_file", type=Path)
    q.add_argument("rust_file", type=Path)
    q.add_argument("--unordered", action="store_true", help="条目顺序无契约意义时按集合比")

    q = sub.add_parser("bytes", help="逐字节对照（HTML / 文本 / 任意文件）")
    q.add_argument("python_file", type=Path)
    q.add_argument("rust_file", type=Path)

    args = p.parse_args()
    if not args.python_file.is_file() or not args.rust_file.is_file():
        print("ERROR: 输入文件不存在", file=sys.stderr)
        return 2
    if args.kind == "xlsx":
        return cmp_xlsx(args.python_file, args.rust_file, args.rel_tol)
    if args.kind == "zip":
        return cmp_zip(args.python_file, args.rust_file, args.unordered)
    return cmp_bytes(args.python_file, args.rust_file)


if __name__ == "__main__":
    raise SystemExit(main())
