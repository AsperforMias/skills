#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0 AND MIT
# 用途：静态检查代码一致性规则里的结构条款（mod.rs 只做声明 / 单文件行数上限 /
#       文件头三行注释 / 解析 helper 与错误构造是否收敛），不编译、不改文件。
# 何时执行：改动源码后、提交前；CI 加 --strict 使 WARN 也非零退出。
# 前置条件：在仓库根目录运行；无外部依赖（纯 grep/find/awk）。
# 环境变量：FSC_CRATE（crate 相对路径，默认 crates/app）、
#           FSC_MAX_LINES（行数上限，默认 400）、
#           FSC_EXEMPT（豁免文件相对 src 的路径，空格分隔；路径含空格时改用换行分隔）
# 退出码：0 全部通过；1 有 FAIL（或 --strict 下有任何 WARN）
set -uo pipefail

SRC="${FSC_CRATE:-crates/app}/src"
MAXLINES=${FSC_MAX_LINES:-400}
EXEMPT_LIST=${FSC_EXEMPT:-}
STRICT=0
[ "${1:-}" = "--strict" ] && STRICT=1

fail=0
warn=0

red() { printf '\033[31m%s\033[0m\n' "$1"; }
yellow() { printf '\033[33m%s\033[0m\n' "$1"; }
green() { printf '\033[32m%s\033[0m\n' "$1"; }
hdr() { printf '\n== %s ==\n' "$1"; }

if [ ! -d "$SRC" ]; then
    red "FAIL: 源码目录不存在: $SRC（检查 FSC_CRATE 或在目标项目根运行）"
    exit 1
fi

# ── R6：mod.rs 不许有逻辑 ────────────────────────────────────
hdr "R6 mod.rs 只做声明"
r6=$(find "$SRC" -name 'mod.rs' -exec grep -Hn 'async fn\|sqlx::query' {} + 2>/dev/null)
if [ -n "$r6" ]; then
    red "FAIL: mod.rs 含逻辑（应移入子模块）"
    echo "$r6" | sed 's/^/  /'
    fail=1
else
    green "OK: 所有 mod.rs 只做声明"
fi

# ── R7/R8：行数上限（豁免登记在 FSC_EXEMPT）──────────────────
hdr "R7 单文件 < $MAXLINES 行（R8 豁免需登记）"
# 豁免按整行精确匹配：列表含换行时按行切分，否则按空格切分。
case "$EXEMPT_LIST" in
    *$'\n'*) exempt_lines=$EXEMPT_LIST ;;
    *) exempt_lines=${EXEMPT_LIST// /$'\n'} ;;
esac
# 逐文件计行：路径可能含空格，不能经 awk 按字段切分。
over=""
while IFS= read -r -d '' f; do
    n=$(wc -l < "$f")
    n=${n//[[:space:]]/}
    if [ "$n" -gt "$MAXLINES" ]; then over+="$n"$'\t'"$f"$'\n'; fi
done < <(find "$SRC" -name '*.rs' -print0)
over=$(printf '%s' "$over" | sort -rn)
if [ -n "$over" ]; then
    while IFS=$'\t' read -r n f; do
        rel=${f#"$SRC"/}
        if printf '%s\n' "$exempt_lines" | grep -Fxq -- "$rel"; then
            yellow "WARN: 已登记豁免 $n 行 $f"
            warn=1
        else
            red "FAIL: 超线 $n 行 $f（按概念拆，禁止 part1/part2 命名）"
            fail=1
        fi
    done <<< "$over"
else
    green "OK: 无超 $MAXLINES 行文件"
fi

# ── R9：文件头三行注释 ──────────────────────────────────────
hdr "R9 文件头 职责 / 不做 / 对应 Python"
r9_total=0
r9_bad=""
# -print0 / read -d ''：带空格的路径不会在 for 里被拆词。
while IFS= read -r -d '' f; do
    r9_total=$((r9_total + 1))
    for marker in 职责 不做 "对应 Python"; do
        if ! head -6 "$f" | grep -q "$marker"; then
            r9_bad="$r9_bad\n  $f  ← 缺「$marker」"
        fi
    done
done < <(find "$SRC" -name '*.rs' -print0 | sort -z)
if [ -n "$r9_bad" ]; then
    red "FAIL: 文件头注释缺失"
    printf '%b\n' "$r9_bad"
    fail=1
else
    green "OK: $r9_total 个文件全部有三行注释"
fi

# ── R1/R2/R3/R4/R5 计数（信息输出；R1 命中即 FAIL）──────────
hdr "R1–R5 计数"
r1=$(grep -rn '"code": *200' "$SRC/routes/" "$SRC/services/" 2>/dev/null | wc -l)
r4=$(grep -rnE "fn (parse_bool|parse_int|parse_id|parse_page)\(" "$SRC" 2>/dev/null \
     | grep -v "params.rs" | wc -l)
r5=$(grep -rn "AppError::Business {" "$SRC" 2>/dev/null | grep -v "error.rs" | wc -l)
r2=$(grep -rh "^pub async fn\|^pub fn" "$SRC/services/" 2>/dev/null | grep -c "Result<Value,")
r3=$(grep -rn "Result<(), AppError>" "$SRC/services/" 2>/dev/null | wc -l)
printf '  R1 手拼成功信封            : %s (目标 0)\n' "$r1"
printf '  R2 service 返回 Result<Value>: %s 个函数 (上限 10，只减不增)\n' "$r2"
printf '  R3 service Result<(), AppError>: %s (仅内部辅助可保留，只减不增)\n' "$r3"
printf '  R4 解析 helper 重复定义    : %s (目标 0)\n' "$r4"
printf '  R5 AppError::Business 内联 : %s (目标 0)\n' "$r5"
[ "$r1" -gt 0 ] && fail=1

echo
if [ "$fail" -ne 0 ]; then
    red "结果：有 FAIL"
    exit 1
fi
if [ "$warn" -ne 0 ] && [ "$STRICT" -eq 1 ]; then
    yellow "结果：--strict 下 WARN 视为失败"
    exit 1
fi
green "结果：通过"
