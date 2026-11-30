#!/usr/bin/env bash
# 用途：HTTP 双跑对照（Python / Rust），Web 服务专档的工具链；流程见
#       references/web-service/verification.md 与 contracts.md。
# 两种模式：
#   默认      —— 实时双跑：**用户明确确认启动 Python 服务之后**才执行，两侧都打。
#   --replay  —— 离线回放：Python 侧响应读 `output/parity/recordings/` 冻结基线
#                （由 scripts/record_parity_py.py record 生成），只打 Rust 侧；
#                无需启动 Python 服务、无需用户确认，Rust 反复改代码只跑这一条。
# 前置：Rust /health 200、本地库为 localhost、所有请求 --noproxy '*'（见 pitfalls.md）。
# 红线：只读 GET；原始响应写 output/parity/（已忽略，不提交）；任一侧未就绪立即失败。
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
PY=${FSC_PYTHON:-python3}
CASES="${FSC_CASES_DIR:-$ROOT/${FSC_CRATE:-crates/app}/tests/parity/cases}"
OUT="$ROOT/output/parity/$(date +%Y%m%d-%H%M%S)"
PY_BASE=${FSC_PY_BASE:-"http://127.0.0.1:8000"}
RS_BASE=${FSC_RS_BASE:-"http://127.0.0.1:18080"}

REPLAY=0
SIDES="py rs"
if [ "${1:-}" = "--replay" ]; then REPLAY=1; SIDES="rs"; fi
RECORDED=${FSC_RECORDED_DIR:-"$ROOT/output/parity/recordings"}
STAMP=$(date +%Y%m%d-%H%M%S)
if [ "$REPLAY" = "1" ]; then
  OUT="$ROOT/output/parity/replay-$STAMP"
else
  OUT="$ROOT/output/parity/$STAMP"
fi

if ! command -v "$PY" >/dev/null 2>&1; then
  echo "ERROR: 未找到 Python 解释器: $PY（可用 FSC_PYTHON 覆盖）" >&2
  exit 1
fi

echo "=== 0/2 预检 ==="
if [ "$REPLAY" = "1" ]; then
  echo "  模式：离线回放（Python 侧读冻结基线）"
  [ "${FSC_SKIP_CHECK:-0}" = "1" ] || "$PY" "$ROOT/scripts/record_parity_py.py" check || exit 1
  echo "  基线：$RECORDED"
else
  # Python 侧没有 /health（FastAPI 项目未提供，2026-11-09 实测 404），用自带的 /openapi.json 探活；
  # Rust 侧用 /health 探活。见 pitfalls.md 与 verification.md。
  py_code=$(curl --noproxy '*' --max-time 10 -sS -o /dev/null -w '%{http_code}' "$PY_BASE/openapi.json" || true)
  if [ "$py_code" != "200" ]; then
    echo "ERROR: Python 服务未就绪（$PY_BASE/openapi.json -> ${py_code:-无响应}）。本次对比无效，不产出结果。" >&2
    exit 1
  fi
  echo "  Python $PY_BASE/openapi.json -> 200"
fi
rs_code=$(curl --noproxy '*' --max-time 10 -sS -o /dev/null -w '%{http_code}' "$RS_BASE/health" || true)
if [ "$rs_code" != "200" ]; then
  echo "ERROR: Rust 服务未就绪（$RS_BASE/health -> ${rs_code:-无响应}）。本次对比无效，不产出结果。" >&2
  exit 1
fi
echo "  Rust   $RS_BASE/health -> 200"

mkdir -p "$OUT"
# 契约指纹随 run 落盘：record --from-run 用它确认来源响应与当前 case 定义一致。
# 指纹只依赖 cases 目录；未设 RS/PY 根时用本脚本的项目根兜底，避免无谓报错。
FSC_RS_ROOT="${FSC_RS_ROOT:-$ROOT}" FSC_PY_REF="${FSC_PY_REF:-$ROOT}" \
  "$PY" "$ROOT/scripts/record_parity_py.py" fingerprint > "$OUT/run.json"
if [ "$REPLAY" = "1" ]; then
  # 只复制 manifest 列出的条目（基线目录可能残留历史文件，不能全量 glob）。
  "$PY" - "$RECORDED" "$OUT" <<'COPY'
import json, shutil, sys
from pathlib import Path
rec, out = Path(sys.argv[1]), Path(sys.argv[2])
m = json.loads((rec / "manifest.json").read_text(encoding="utf-8"))
for name in m["files"]:
    src = rec / f"{name}.py.txt"
    if not src.is_file():
        raise SystemExit(f"ERROR: 基线缺少 {src}")
    shutil.copyfile(src, out / f"{name}.py.txt")
print(f"  已加载 {len(m['files'])} 条冻结的 Python 响应")
COPY
fi
echo "=== 1/2 逐 case 请求（只读 GET） ==="
bad_status=0
for case_file in "$CASES"/*.json "$CASES"/*/*.json; do
  # 域归档后顶层可能无 .json：glob 不展开时为字面量路径，跳过。
  [ -f "$case_file" ] || continue
  # 用 \x1f（unit separator）分隔：空 query 不会被空白分词吞掉，body 里的 `|` 也不会错位。
  IFS=$'\x1f' read -r name query expected path method body mp <<< "$("$PY" -c '
import json, sys
with open(sys.argv[1], encoding="utf-8") as f:
    d = json.load(f)
sys.stdout.write("\x1f".join([d["name"], d.get("query") or "", "" if d.get("expected_status") is None else str(d["expected_status"]), d.get("path") or "/", d.get("method") or "GET", json.dumps(d.get("body") if d.get("body") is not None else ""), "1" if d.get("multipart") else ""]) + "\n")
' "$case_file")"
  if [ -z "$expected" ]; then
    echo "ERROR: case $name 缺少 expected_status" >&2
    exit 1
  fi
  case "$method" in
    GET) ;;
    *)
      if [ "${FSC_ALLOW_WRITES:-0}" != "1" ]; then
        echo "ERROR: case $name 使用非 GET 方法 $method；如确需对隔离库执行，显式设置 FSC_ALLOW_WRITES=1" >&2
        exit 1
      fi
      ;;
  esac
  if [ -n "$query" ]; then url_query="?$query"; else url_query=""; fi
  method_args=(-X "$method")
  header_args=()
  has_ct=0
  while IFS=$'\x1f' read -r hk hv; do
    if [ "$(printf '%s' "$hk" | tr 'A-Z' 'a-z')" = "content-type" ]; then
      has_ct=1
      if [ "$mp" = "1" ]; then
        echo "  WARN: $name 是 multipart case，忽略 case 声明的 Content-Type（boundary 由脚本生成）" >&2
        continue
      fi
    fi
    header_args+=(-H "$hk: $hv")
  done < <("$PY" -c '
import json, os, re, sys
with open(sys.argv[1], encoding="utf-8") as f:
    d = json.load(f)
def expand(v):
    v = str(v)
    v = re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}",
               lambda m: os.environ.get(m.group(1), ""), v)
    if v.startswith("env:"):
        return os.environ.get(v[4:], "")
    return v
for k, v in (d.get("headers") or {}).items():
    value = expand(v)
    if value:
        sys.stdout.write(f"{k}\x1f{value}\n")
' "$case_file")
  ct="$("$PY" "$ROOT/scripts/parity_multipart.py" "$case_file" "$OUT/${name}.body" 2>/dev/null || true)"
  if [ -n "$ct" ]; then
    method_args+=(-H "content-type: $ct")
    method_args+=(--data-binary "@$OUT/${name}.body")
  elif [ -n "$body" ] && [ "$body" != '""' ]; then
    [ "$has_ct" = 1 ] || method_args+=(-H "content-type: application/json")
    method_args+=(-d "$body")
  fi
  for side in $SIDES; do
    if [ "$side" = py ]; then base=$PY_BASE; else base=$RS_BASE; fi
    curl --noproxy '*' --max-time 10 -sS -i "${method_args[@]}" \
      ${header_args[@]+"${header_args[@]}"} \
      "$base$path$url_query" > "$OUT/${name}.${side}.txt"
    got=$(awk 'NR==1 {print $2}' "$OUT/${name}.${side}.txt")
    if [ "$got" != "$expected" ]; then
      echo "  WARN: $name $side status=$got，期望 $expected" >&2
      bad_status=1
    fi
  done
  echo "  $name (expect $expected) saved"
done

echo "=== 2/2 归一化 diff ==="
set +e
"$PY" "$ROOT/scripts/parity_diff.py" "$OUT" | tee "$OUT/diff.md"
rc=${PIPESTATUS[0]}
set -e
if [ "$rc" = 0 ] && [ "$bad_status" = 1 ]; then rc=1; fi
if [ "$REPLAY" = "1" ]; then echo "模式: 离线回放（Python 侧冻结基线）"; else echo "模式: 实时双跑"; fi
echo "原始响应与 diff.md: $OUT（已忽略，不提交）"
exit "$rc"
