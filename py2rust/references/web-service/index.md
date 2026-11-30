<!-- SPDX-License-Identifier: Apache-2.0 AND MIT -->
<!-- Web 服务专档；改编自 py2rs-migration-expert 1.5.0，来源与许可见 provenance.md。 -->

# Web 服务迁移专档（FastAPI / SQLAlchemy → axum / sqlx）

这是 `py2rust` 的可选扩展，不是第二个技能入口。只有目标服务确实是 Python Web API，且用户已批准逐接口迁移时，才加载本专档。纯算法、库函数或非 HTTP 边界的迁移仍按 [核心入口](../../SKILL.md) 执行。

本专档提供该栈的具体采集步骤、golden 隔离方式、静态预检、离线 parity、非 JSON 产物对照和工具链；它不改变通用判据，也不扩大任何写库、外部系统、部署或发布权限。

## 优先级

本节是专档范围与优先级的唯一出处，各参考文件开头只写各自的补充。冲突时按以下顺序，高优先级覆盖低优先级：

1. 当前用户指令与目标仓库规则。
2. [py2rust 核心](../../SKILL.md) 的证据与门禁：§3 三类证据（行为测试、无损差分、真实入口与构建身份），§4 工具所有权，§7 门禁，§8 语义矩阵。
3. 本专档。

由此产生三条硬约束：

- HTTP 逐字段双跑**不能**替代强制 Rust、真实入口和本次构建身份的核验；黑盒响应一致仍可能由 Python 回退产生。
- 目标项目已有分层、命名、运行时和 CI 入口优先；本专档的 R1–R9、四层目录、Docker 示例都只是起始模板。
- 本专档不因出现“写族”“外部副作用”“部署”字样就授予相应权限；仍按任务已有授权和隔离要求执行。

## 何时使用

- 迁移对象是 FastAPI / SQLAlchemy 提供的 HTTP API，计划按接口或接口族分批替换为 axum / sqlx。
- 需要把 Python 当前真实响应冻结为 baseline，并在 Rust 侧逐字段回放。
- 需要处理 Python 侧可修的 500 边界、共享测试库污染、xlsx / zip / HTML 等非 JSON 产物，或 OSS / 队列副作用。
- 需要按改动影响面选择测试、记录轮次成本，或把 CI 拆成 check / test / package / deploy。

不适用：纯算法或库函数迁移、只做性能对比、没有 HTTP 契约的重写，以及用户只要静态分析的情况。

## 阶段编号

专档内引用的阶段号按下表理解；实际顺序可按项目调整，但每个阶段都要留下对应产出，不能把后一阶段的证据替代前一阶段。

| 阶段 | 动作 | 产出 |
|---|---|---|
| 0 契约基线 | 从路由清单选批；一次探库拿齐表结构、列类型、NULL、枚举、时间格式；对本批全部生成 SQL 预探；AST 导出模型字段序、枚举与异常文案 | 数据库样貌、SQL 预探结果、`contract.json`、列类型快照 |
| 0.5 参考侧缺陷门禁 | 对 router 级 500 等可修边界编号，决定待修 / 已修复@sha / 保留 | [500 门禁](python-500-gate.md)处置结论 |
| 1 golden | 进程内装配所需 router；唯一前缀夹具；补足 200 成功用例；登记写副作用 | golden、parity case、HTTP 原始响应 |
| 2 实现 | 按项目分层落地；从第一条接口守 [代码规则](code-rules.md)；外部调用打桩 | Rust 代码与路由接线 |
| 3 静态预检 | 路由接线、CTE 主体、case 完整性、列类型、DTO 字段序、结构规则 | 秒级预检报告 |
| 4 分层验证 | 快速 check → 按改动定向测试 → 影响不清时全量 | 测试命令、退出码、日志 |
| 5 双跑对照 | 开发期 `--replay`；收尾实时双跑；非 JSON 产物逐项对照 | A/B/C 差异与产物证据 |
| 6 交接 | 更新路由清单、roadmap、看板；写证据行；按授权提交 | SSOT 更新与提交记录 |

## 最短路径

1. 读 [契约采集](contracts.md) 与 [500 边界门禁](python-500-gate.md)，先确认本批接口、数据库样貌和参考侧可修缺陷。
2. 按 [配置样例](../../assets/web-service/config.example.env) 设置 `FSC_*` 环境变量；不要把真实凭据写进仓库。
3. 把 [工具链目录](../../scripts/web-service/README.md) 的内容复制到目标项目的 `scripts/` 下。脚本以自身上一级目录作为项目根，并调用同目录的 `_config.py`；在本技能目录内直接运行会把技能目录误当成项目根。
4. 按 [方法论](methodology.md) 分批，按 [布局](layout.md) 落地，从第一条接口起按 [代码规则](code-rules.md) 收敛写法。
5. 写码后跑 [验证链](verification.md) 的静态预检与分层测试；批次收尾跑离线 parity 和完整门禁。
6. 差异按 [方法论](methodology.md) §3 的 A/B/C 分类处理；非 JSON 产物按 [产物对照](artifacts.md)，外部调用按 [副作用对齐](external-effects.md)。
7. 并行会话按 [协作规则](collaboration.md) 预约命名和批次；高频问题查 [坑表](pitfalls.md)。

## 参考资料

| 文件 | 用途 |
|---|---|
| [contracts.md](contracts.md) | 一次探库、golden 导出、parity case、错误文案与字段序 |
| [python-500-gate.md](python-500-gate.md) | 参考侧可修缺陷的编号、预修、重冻与变异验证 |
| [methodology.md](methodology.md) | 分批顺序、A/B/C 差异、写副作用、契约怪癖、夹具隔离 |
| [code-rules.md](code-rules.md) | R1–R9 起始模板与结构检查口径 |
| [layout.md](layout.md) | 四层目录、布局阈值、路由清单与 SSOT |
| [verification.md](verification.md) | 静态预检、离线回放、分层测试、磁盘水位、轮次台账、CI/CD |
| [artifacts.md](artifacts.md) | xlsx 逐格、zip 逐条、HTML/文本逐字节、文件流 |
| [external-effects.md](external-effects.md) | 对象存储、队列、第三方 API 的授权、打桩与同事务要求 |
| [collaboration.md](collaboration.md) | 多会话 / worktree 的命名预约、共享库隔离与提交纪律 |
| [pitfalls.md](pitfalls.md) | 数据库类型、SQL、序列化、数据漂移、构建与并行坑 |
| [provenance.md](provenance.md) | 来源、版本、改编范围与许可归属 |

## 工具链

脚本全部通过环境变量定位项目，包内没有机器特定路径。逐个命令与注意事项见 [scripts/README.md](../../scripts/web-service/README.md)。脚本按目标项目 `scripts/` 布局编写，先复制再运行。

| 脚本 | 用途 |
|---|---|
| [_config.py](../../scripts/web-service/_config.py) | 统一读取 `FSC_*` 配置 |
| [parity.sh](../../scripts/web-service/parity.sh) | 实时双跑或 `--replay` 离线回放 |
| [parity_diff.py](../../scripts/web-service/parity_diff.py) | 解析原始响应，逐字段 diff 与 A/B/C 判定 |
| [parity_multipart.py](../../scripts/web-service/parity_multipart.py) | 生成 multipart 请求体 |
| [record_parity_py.py](../../scripts/web-service/record_parity_py.py) | 冻结 Python 基线、校验或进程内录制 |
| [preflight.py](../../scripts/web-service/preflight.py) | 路由接线、CTE 主体、case 完整性静态自查 |
| [schema_lint.py](../../scripts/web-service/schema_lint.py) | 列类型快照与 Rust 取值类型核对 |
| [export_contract.py](../../scripts/web-service/export_contract.py) | 从 Python AST 导出模型字段序、枚举与异常文案 |
| [lint_structure.sh](../../scripts/web-service/lint_structure.sh) | R1–R9 结构检查与计数 |
| [select_tests.py](../../scripts/web-service/select_tests.py) | 按 git diff 影响面选择测试 |
| [track_round.py](../../scripts/web-service/track_round.py) | 轮次耗时与退出码台账 |
| [verify-docker.sh](../../scripts/web-service/verify-docker.sh) | 容器内 check / test / lint / serve 示例 |
| [verify_artifacts.py](../../scripts/web-service/verify_artifacts.py) | xlsx / zip / bytes 产物对照 |

## 模板

| 模板 | 用途 |
|---|---|
| [config.example.env](../../assets/web-service/config.example.env) | 环境变量样例；复制后填本地值，不提交凭据 |
| [golden_export_template.py](../../assets/web-service/golden_export_template.py) | 进程内 golden 导出模板 |
| [parity_case_template.json](../../assets/web-service/parity_case_template.json) | parity case 定义模板 |
| [checklist.md](../../assets/web-service/checklist.md) | 批次开工与收尾检查清单 |
| [ssot_roadmap_row.md](../../assets/web-service/ssot_roadmap_row.md) | roadmap 证据行模板 |

## 与其他资料的关系

- 通用工具所有权、Hypothesis / pyperf / 转译器选择仍见 [规划](../planning.md)；本专档不要求安装这些工具。
- 通用差分格式、Unicode / 数值 / 异常 / 持久化语义仍见 [语义矩阵](../semantics.md)。
- 跨会话状态文件与报告口径仍见 [状态](../state.md)、[统计](../reporting.md) 和 [交付格式](../delivery.md)。
- 本专档的 SSOT 文件是 Web 服务项目内的路由清单、roadmap 和看板；它们是项目产物，不是本技能包的替代状态源。
