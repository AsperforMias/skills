#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0 AND MIT
# 用途：在 Docker 容器内跑 Rust 构建 / 测试 / 自检。
#       ★ 关键：CARGO_TARGET_DIR 指向容器内部文件系统（命名卷），源码卷只读写源码，
#       构建期海量临时文件的写入与删除都留在容器内，不经过宿主机的文件监控、杀毒或删除保护。
#       项目已有可用的容器入口时，优先复用该入口。
# 用法：
#   bash scripts/verify-docker.sh test             # 全量 cargo test
#   bash scripts/verify-docker.sh test suite_a suite_b  # 只跑指定测试套（自动补 _test 后缀）
#   bash scripts/verify-docker.sh test-changed     # 按 git diff 影响面选测
#   bash scripts/verify-docker.sh check            # cargo check --all-targets
#   bash scripts/verify-docker.sh clippy           # clippy -D warnings
#   bash scripts/verify-docker.sh fmt              # 只读格式检查
#   bash scripts/verify-docker.sh fmt-apply        # 写回源码；建议在宿主机跑
#   bash scripts/verify-docker.sh serve            # 启动服务（FSC_PORT，默认 18080）
# 环境变量见 assets/config.example.env。
set -euo pipefail

ACTION="${1:-test}"
ROOT_POSIX=$(cd "$(dirname "$0")" && pwd)
PY=${FSC_PYTHON:-python3}
ENV_FILE=${FSC_ENV_FILE:?请设置 FSC_ENV_FILE 指向 Python 项目的 .env}
# 相对路径以 `-v app.env:/tmp/app.env` 传给 docker 会被当成命名卷；统一转成绝对路径，
# 与下方项目路径同样经 `pwd -W` 得到 docker 认识的 Windows 形式。`C:\...` 先换成正斜杠。
case "$ENV_FILE" in
  [A-Za-z]:\\*) ENV_FILE=${ENV_FILE//\\//} ;;
esac
if [ ! -f "$ENV_FILE" ]; then
  echo "ERROR: FSC_ENV_FILE 不存在: $ENV_FILE" >&2
  exit 1
fi
ENV_FILE="$(cd "$(dirname "$ENV_FILE")" && { pwd -W 2>/dev/null || pwd; })/$(basename "$ENV_FILE")"
IMAGE=${FSC_DOCKER_IMAGE:?请设置 FSC_DOCKER_IMAGE，参见 assets/config.example.env}
TARGET=${FSC_RUST_TARGET:-x86_64-unknown-linux-musl}
PACKAGE=${FSC_PACKAGE:-app}
PROJECT_ROOT=${FSC_RS_ROOT:?请设置 FSC_RS_ROOT 指向 Rust 项目根}
PROJECT_WIN=$(cd "$PROJECT_ROOT" && { pwd -W 2>/dev/null || pwd; })
CARGO_HOME_IN=${FSC_CARGO_HOME_IN:-/usr/local/cargo}
RUSTUP_HOME_IN=${FSC_RUSTUP_HOME_IN:-/usr/local/rustup}
# 只缓存下载目录（registry / git），工具链始终来自镜像：命名卷只在首次为空时从镜像填充，
# 挂在 CARGO_HOME / RUSTUP_HOME 上会让之后换的镜像继续用卷里的旧工具链。
CACHE_VOL_ARGS=(
  -v "${FSC_CARGO_REGISTRY_VOLUME:-rs-mig-cargo-registry}:${CARGO_HOME_IN}/registry"
  -v "${FSC_CARGO_GIT_VOLUME:-rs-mig-cargo-git}:${CARGO_HOME_IN}/git"
)
# 显式设置 FSC_RUSTUP_VOLUME 才缓存 rustup（省去每次 target add 的下载）；该卷固定首次填充时的
# 工具链，换镜像版本时要换卷名或删卷。
if [ -n "${FSC_RUSTUP_VOLUME:-}" ]; then
  CACHE_VOL_ARGS+=(-v "${FSC_RUSTUP_VOLUME}:${RUSTUP_HOME_IN}")
fi

# 可选构建前钩子：某些环境需要额外清理，由使用者显式设置（默认不做任何删除）。
if [ -n "${FSC_PRE_BUILD_HOOK:-}" ]; then
  echo ">>> 执行 FSC_PRE_BUILD_HOOK"
  hook_rc=0
  eval "$FSC_PRE_BUILD_HOOK" || hook_rc=$?
  if [ "$hook_rc" != 0 ]; then
    echo "ERROR: FSC_PRE_BUILD_HOOK 退出码 $hook_rc，中止构建（输出如上，不吞错）。" >&2
    exit 1
  fi
fi

# 磁盘水位守卫：容器卷满时 cargo 写 sqlite 失败会「静默挂起」（CPU 停滞、日志停在 Compiling），
# 而不是清楚报错。低于阈值直接失败，别让一次挂起吃掉十几分钟。
MIN_FREE=${FSC_MIN_FREE_GB:-25}
if [ "$MIN_FREE" != "0" ]; then
  FREE_GB=$(df -Pk "${FSC_DISK_ROOT:-$PROJECT_ROOT}" 2>/dev/null | awk 'NR==2 {printf "%d", $4/1024/1024}')
  if [ -n "$FREE_GB" ] && [ "$FREE_GB" -lt "$MIN_FREE" ]; then
    echo "ERROR: 可用 ${FREE_GB}GB < 阈值 ${MIN_FREE}GB；清理构建缓存或设 FSC_MIN_FREE_GB / FSC_DISK_ROOT" >&2
    exit 1
  fi
fi

PORT_ARGS=()
case "$ACTION" in
  test)
    # 无参数 = 全量；带参数 = 定向（cargo test --test <name>，允许 test suite_a / suite_a_test 两种写法）
    if [ $# -ge 2 ]; then
      FILTERS=()
      for f in "${@:2}"; do
        case "$f" in
          *_test) FILTERS+=("$f") ;;
          *)      FILTERS+=("${f}_test") ;;
        esac
      done
      INNER='cargo test --target '"$TARGET"' -p '"$PACKAGE"' --no-fail-fast'
      for f in "${FILTERS[@]}"; do
        INNER+=' --test '"$f"
      done
      echo "定向测试: ${FILTERS[*]}" >&2
    else
      INNER='cargo test --target '"$TARGET"' -p '"$PACKAGE"' --no-fail-fast'
    fi
    ;;
  test-changed)
    SINCE_ARGS=()
    if [ -n "${FSC_SINCE:-}" ]; then SINCE_ARGS=(--since "$FSC_SINCE"); fi
    TEST_ARGS=$("$PY" "$ROOT_POSIX/select_tests.py" --args ${SINCE_ARGS[@]+"${SINCE_ARGS[@]}"} 2>/dev/null || true)
    echo "影响面选测: ${TEST_ARGS:-ALL (全量)}" >&2
    INNER='cargo test --target '"$TARGET"' -p '"$PACKAGE"' '"$TEST_ARGS"
    ;;
  verify)
    # 一条链：只读格式检查 + clippy + 测试；可带定向套名（test 的同样写法）。
    INNER='cargo fmt --all -- --check && cargo clippy --target '"$TARGET"' -p '"$PACKAGE"' --all-targets -- -D warnings && cargo test --target '"$TARGET"' -p '"$PACKAGE"' --no-fail-fast'
    if [ $# -ge 2 ]; then
      for f in "${@:2}"; do
        case "$f" in
          *_test) INNER+=' --test '"$f" ;;
          *)      INNER+=' --test '"${f}_test" ;;
        esac
      done
    fi
    ;;
  check)  INNER='cargo check --target '"$TARGET"' -p '"$PACKAGE"' --all-targets' ;;
  clippy) INNER='cargo clippy --target '"$TARGET"' -p '"$PACKAGE"' --all-targets -- -D warnings' ;;
  fmt)    INNER='cargo fmt --all -- --check' ;;
  fmt-apply) INNER='cargo fmt --all' ;;
  serve)
    PORT=${FSC_PORT:-18080}
    BIND=${FSC_BIND:-0.0.0.0:$PORT}
    INNER="FSC_BIND=$(printf '%q' "$BIND")"' cargo run --target '"$TARGET"' -p '"$PACKAGE"' --bin '"$PACKAGE"
    PORT_ARGS=(-p "127.0.0.1:$PORT:$PORT")
    ;;
  *) echo "用法: bash scripts/verify-docker.sh [verify|test|test-changed|check|clippy|fmt|fmt-apply|serve]" >&2; exit 2 ;;
esac

# target 产物缓存放命名卷，跨容器复用（否则 --rm 会丢掉全部 codegen+链接结果，冷编译很慢）。
# 逃生开关：FSC_NO_CACHE=1 时不挂卷（仅用于排查「缓存导致」的诡异问题）。
CACHE=${FSC_NO_CACHE:-0}
TARGET_VOL_ARGS=()
if [ "$CACHE" != "1" ]; then TARGET_VOL_ARGS=(-v "${FSC_TARGET_VOLUME:-rs-mig-target}:/root/target"); fi
# 增量产物留在 target 卷里跨容器复用，默认开启；冷全量 / 大改后重链用 FSC_INCREMENTAL=0。
INCREMENTAL=${FSC_INCREMENTAL:-1}

# 容器内把 .env 的 localhost/127.0.0.1 换成 host.docker.internal（只写容器 /tmp，不改原文件）。
INNER_CMD='CARGO_ENV="${CARGO_HOME:-/root/.cargo}/env"; [ -f "$CARGO_ENV" ] && . "$CARGO_ENV"; '
INNER_CMD+='rustup target add '"$TARGET"' >/dev/null 2>&1 || true; '
INNER_CMD+='sed -e "s/@localhost:/@host.docker.internal:/g" -e "s/@127.0.0.1:/@host.docker.internal:/g" -e "s|//localhost:|//host.docker.internal:|g" -e "s|//127.0.0.1:|//host.docker.internal:|g" '
INNER_CMD+='/tmp/app.env > /tmp/test.env; '
INNER_CMD+='export FSC_ENV_FILE=/tmp/test.env; '"$INNER"

START_TS=$(date +%s)
set +e
MSYS_NO_PATHCONV=1 docker run --rm \
  -v "${PROJECT_WIN}:/project" \
  -v "${ENV_FILE}:/tmp/app.env:ro" \
  "${CACHE_VOL_ARGS[@]}" \
  ${TARGET_VOL_ARGS[@]+"${TARGET_VOL_ARGS[@]}"} \
  -w /project \
  --add-host=host.docker.internal:host-gateway \
  -e CARGO_TARGET_DIR=/root/target \
  -e CARGO_INCREMENTAL="$INCREMENTAL" \
  ${PORT_ARGS[@]+"${PORT_ARGS[@]}"} \
  "$IMAGE" sh -c "$INNER_CMD"
RC=$?
set -e

# 轮次台账：记录动作 / 耗时 / 退出码，失败不影响构建本身的退出状态。
if command -v "$PY" >/dev/null 2>&1; then
  "$PY" "$ROOT_POSIX/track_round.py" record \
    --action "$ACTION" --seconds "$(( $(date +%s) - START_TS ))" --exit "$RC" \
    --note "cache=$([ "$CACHE" = "1" ] && echo off || echo on) inc=$INCREMENTAL" \
    >/dev/null 2>&1 || true
fi
exit "$RC"
