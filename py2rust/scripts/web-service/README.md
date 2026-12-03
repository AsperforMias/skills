<!-- SPDX-License-Identifier: Apache-2.0 AND MIT -->
<!-- Web 服务专档；改编自 py2rs-migration-expert 1.5.0，来源与许可见
     ../../references/web-service/provenance.md。 -->

# 工具链说明

这些脚本服务 [Web 服务迁移专档](../../references/web-service/index.md)，只在 FastAPI / SQLAlchemy → axum / sqlx 的逐接口迁移中选用。它们按目标项目根下的 `scripts/` 布局编写：`parity.sh` 按 `FSC_RS_ROOT` 定位 case 与冻结基线（未设时取自身上一级目录），把原始响应写到自身上一级目录的 `output/parity/`，并调用同目录的 `_config.py`、`record_parity_py.py`、`parity_diff.py`。请把本目录内容复制到目标项目的 `scripts/`，并从目标项目根执行下列命令；在本技能目录内直接运行会把技能目录误当成项目根。

许可：本目录脚本与 `assets/web-service/` 的模板按 `Apache-2.0 AND MIT` 分发，每个文件自带 `SPDX-License-Identifier: Apache-2.0 AND MIT` 头；把文件复制进目标项目时保留该头。MIT 文本见 `py2rust/licenses/MIT-py2rs-migration-expert.txt`，来源与改编说明见 `../../references/web-service/provenance.md`。

所有脚本通过 `_config.py` 读取环境变量，包内无机器特定路径。先复制 [config.example.env](../../assets/web-service/config.example.env) 并填好：

| 变量 | 必需 | 说明 |
|---|---|---|
| `FSC_RS_ROOT` | 是 | Rust 项目根目录 |
| `FSC_CRATE` | 否 | crate 相对路径，默认 `crates/app` |
| `FSC_PACKAGE` | 否 | cargo 包名（`-p` 参数），默认 `app` |
| `FSC_PY_REF` | 部分脚本 | Python 项目根目录 |
| `FSC_ENV_FILE` | 部分脚本 | Python 的 `.env`，默认 `<FSC_PY_REF>/.env` |
| `FSC_PYTHON` | 否 | Python 解释器，默认 `python3` |
| `FSC_CASES_DIR` | 否 | parity case 目录，默认 `<FSC_CRATE>/tests/parity/cases` |
| `FSC_HELPER_MODULES` | 否 | 无路由辅助模块名（空格分隔），接线检查时豁免 |
| `FSC_TESTCLIENT_HOOK` | `testclient` | 项目适配模块或 `.py` 文件，须提供 `build_app(session_factory, cfg)` |
| `FSC_ALLOW_WRITES` | 否 | 设为 `1` 才允许 parity 发送非 GET case（仍须隔离库授权） |
| `FSC_DOCKER_IMAGE` | 容器脚本 | 构建镜像 |
| `FSC_RUST_TARGET` | 否 | 交叉编译目标，默认 `x86_64-unknown-linux-musl` |
| `FSC_PORT` | 否 | `serve` 监听端口，默认 18080（并行会话错开） |
| `FSC_CARGO_HOME_IN` / `FSC_RUSTUP_HOME_IN` | 容器脚本 | 镜像内 `CARGO_HOME` / `RUSTUP_HOME`，默认 `/usr/local/cargo` / `/usr/local/rustup` |
| `FSC_CARGO_REGISTRY_VOLUME` / `FSC_CARGO_GIT_VOLUME` | 否 | cargo 下载缓存卷，挂到 `CARGO_HOME` 下的 `registry` / `git`，默认 `rs-mig-cargo-registry` / `rs-mig-cargo-git` |
| `FSC_RUSTUP_VOLUME` | 否 | 设置后才把该卷挂到 `RUSTUP_HOME`；卷会固定首次填充时的工具链，换镜像版本时换卷 |
| `FSC_TEST_MAP` | 否 | 域 → 测试套映射 JSON，供 `select_tests.py` 使用 |
| `FSC_MAX_LINES` / `FSC_EXEMPT` | 否 | 结构检查的行数上限 / 已登记豁免（相对 `src` 的路径，空格分隔；路径含空格时改用换行分隔） |
| `FSC_MIN_FREE_GB` | 否 | 构建前磁盘水位守卫（默认 25GB，设 `0` 关闭） |
| `FSC_DISK_ROOT` | 否 | 磁盘水位检查的挂载点，默认 `FSC_RS_ROOT`（`verify-docker.sh`） |
| `FSC_SINCE` | 否 | `test-changed` 的 diff 基线 ref（`verify-docker.sh`） |
| `FSC_SKIP_CHECK` | 否 | `parity.sh --replay` 设为 `1` 时跳过 `record_parity_py.py check` 预检 |
| `FSC_RECORDED_DIR` | 否 | 冻结基线 recordings 目录，默认 `<FSC_RS_ROOT>/output/parity/recordings` |
| `FSC_BIND` | 否 | `serve` 时容器内应用绑定的地址:端口，默认 `0.0.0.0:<FSC_PORT>`；端口须与 `FSC_PORT` 一致，宿主侧发布固定为 `127.0.0.1:<FSC_PORT>`，仅本机回环可达 |
| `FSC_TARGET_TEST_SECONDS` / `FSC_TARGET_SERVE_SECONDS` | 否 | 轮次台账的节奏判据，默认 70 / 20 秒 |
| `FSC_PGMQ_WORKER` / `FSC_OSS_BASE_URL` | 否 | 被测应用自身读取的项目级配置（经 `.env` 传入容器/应用），仓库脚本不读取；默认关闭，凭据走环境变量 |

`testclient` 的项目适配契约：`FSC_TESTCLIENT_HOOK` 指向的模块（或 `.py` 文件）提供 `build_app(session_factory, cfg)`，返回 `(app, loaded, failed)`；模块自己负责 include router、注册异常处理器和覆盖项目依赖，脚本不导入任何应用内部模块。

## 脚本一览

| 脚本 | 作用 | 典型命令 |
|---|---|---|
| [_config.py](_config.py) | 统一路径配置 | 被其它脚本 import |
| [parity.sh](parity.sh) | HTTP 双跑；`--replay` 离线回放 | `bash parity.sh --replay` |
| [parity_diff.py](parity_diff.py) | 解析 curl `-i` 原始响应，逐字段 diff，A/B/C 判定 | `python parity_diff.py <run-dir>` |
| [parity_multipart.py](parity_multipart.py) | 为带 body 的 case 生成 multipart 请求体与 content-type | 被 `parity.sh` 调用 |
| [record_parity_py.py](record_parity_py.py) | 冻结 Python 响应基线 / 校验 / 进程内录制 / 契约指纹 | `record` / `check` / `testclient` / `fingerprint` |
| [preflight.py](preflight.py) | 路由接线、CTE 主体 SELECT、case 完整性静态自查 | `python preflight.py --strict` |
| [schema_lint.py](schema_lint.py) | 列类型快照与 repo 取值类型核对 | `refresh` / `check` / `column <名>` |
| [export_contract.py](export_contract.py) | Python AST 导出模型字段序 / 枚举 / 异常文案 | `export` / `summary` / `model <类名>` / `diff` |
| [lint_structure.sh](lint_structure.sh) | R6/R7/R9 结构判定 + R1–R5 计数 | `bash lint_structure.sh [--strict]` |
| [select_tests.py](select_tests.py) | git diff 影响面 → cargo test 参数 | `python select_tests.py --args --explain` |
| [track_round.py](track_round.py) | 轮次台账记录与复盘 | `record ...` / `report` / `analyze` |
| [verify-docker.sh](verify-docker.sh) | Docker 示例：容器内构建 / 测试 / lint / 服务 | `bash verify-docker.sh verify <套名>` / `test <套名>` |
| [verify_artifacts.py](verify_artifacts.py) | xlsx 逐格 / zip 逐条 / 文件逐字节对照 | `xlsx\|zip\|bytes <py> <rs>` |

## 注意事项

- `parity_diff.py` 的 `ignore_fields` 路径是 **payload 相对路径**（顶层即 `code/message/data`），不带 `body.` 前缀；`*` 通配数组元素。语义无序的数组用 case 的 `unordered_arrays` 声明；行级无序用 `unordered_rows`（按行内 `id` 排序后比较，不删元素）；键顺序差异的登记方式 `ignore_key_order` 见 contracts.md §3。
- 响应头逐行比较。Python 侧（或基线）的重复头被录制方式拼成一行（httpx `headers.items()` 用 `, ` 拼接）、而 Rust 侧逐行记录同样的值时，`parity_diff.py` 与 `record_parity_py.py check` 视为一致；Rust 侧把多条头拼成一行仍是差异。
- `preflight.py` 没有 `--root`；用 `FSC_RS_ROOT=/path/to/project python scripts/preflight.py --strict` 指定项目。`--strict` 时有 WARN 返回非零，适合 CI。
- `schema_lint.py refresh` 只读 `information_schema`；`check` 不连库。SQL 别名 / 表达式列会归为「无法判定」，属正常。
- `record_parity_py.py testclient` 通过 `FSC_TESTCLIENT_HOOK` 加载项目适配模块；会真实执行 GET 请求，可能触发写副作用。默认基线请用 `record --from-run`，它要求来源 run 带 `run.json` 指纹且与当前 case 一致；`--promote` 在装配失败、契约差异（状态 / 响应头 / 正文）或装配数变化时保守拒绝。
- `verify-docker.sh test <套名>` 会自动补 `_test` 后缀，支持多套；无参数时跑全量。
- `verify-docker.sh fmt-apply` 在容器内写回源码可能因挂载视图滞后覆盖新编辑，**建议在宿主机直接跑 `cargo fmt`**。
- `verify-docker.sh` 默认不做任何删除；需要额外清理时用 `FSC_PRE_BUILD_HOOK` 显式声明。
- 验证运行时以目标仓库的当前操作文档为准。若仓库已指定 WSL 容器或其它入口脚本，优先使用该入口；不要把本包中的 Docker 示例理解成安装/启动 Docker 的要求。
- `verify` 动作为 `fmt --check` + `clippy` + `test` 的一条链，可带定向测试套名。
- 推荐本地反馈顺序：快速 `check` → 按改动跑定向测试 → 共享层/依赖/配置改动跑全量 → 批次收尾跑 fmt、clippy、全量测试与 parity。CI 复用项目入口，拆为 `check`、`test`、`package`、`deploy` 阶段；部署应复用已验证制品，并由受保护的手动 job 控制。
- 生产 deploy、生产延迟审计是不同动作；发布后另核对 health/ready、真实运行版本和流量路由。pipeline 绿不等于线上已经生效，回滚按目标仓库 runbook 执行。
- 构建前检查目标盘水位：低于 `FSC_MIN_FREE_GB` 直接失败（卷满会让 cargo 静默挂起，不是「编译慢」）。冷全量把 target 指到独立盘，卷内 target 只留给热增量。
- `verify_artifacts.py` 的 xlsx 子命令需要 `openpyxl`（可选依赖，缺失时脚本会明确报错）；zip / bytes 只用标准库。xlsx 浮点默认精确相等，`--rel-tol` 只在显式登记容差时使用。退出码 0 表示一致，非 0 打印首个差异的定位信息。
- 脚本默认只读，不写业务表；`parity.sh` 的非 GET case 只在显式设置 `FSC_ALLOW_WRITES=1` 时发送，且只对隔离库执行。删除文件只在必要时由使用者显式操作。
