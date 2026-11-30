<!-- SPDX-License-Identifier: Apache-2.0 AND MIT -->
<!-- Web 服务专档；改编自 py2rs-migration-expert 1.5.0，来源与许可见 provenance.md。 -->
> 适用：FastAPI / SQLAlchemy → axum / sqlx 的逐接口迁移。项目已声明、当前可用的原生入口优先；Docker 与脚本只是示例，不构成安装或重建环境的要求。CI 受测 SHA、命令与选择集的证据仍按核心 §7。

# 验证链：容器构建、离线回放、静态预检、轮次台账

## 1. 容器化构建（避免污染宿主机）

思路：源码卷只挂源码，编译产物落在**容器内部文件系统**；构建期海量临时文件的写入与删除都留在容器内，不经过宿主机的文件监控、杀毒或删除保护。

```bash
docker run --rm \
  -v "$(pwd):/project" -v "$ENV_FILE:/tmp/app.env:ro" \
  -v cargo-registry:/usr/local/cargo/registry -v cargo-git:/usr/local/cargo/git \
  -v target:/root/target \
  -w /project --add-host=host.docker.internal:host-gateway \
  -e CARGO_TARGET_DIR=/root/target -e CARGO_INCREMENTAL=1 \
  "$IMAGE" sh -c '
    sed "s/localhost/host.docker.internal/g; s/127.0.0.1/host.docker.internal/g" \
      /tmp/app.env > /tmp/run.env
    set -a; . /tmp/run.env; set +a
    . "${CARGO_HOME:-/usr/local/cargo}/env" 2>/dev/null || true
    cargo test --target <triple> -p <crate>'
```

要点：

- `.env` 只读挂载，容器内生成把 `localhost` 换成 `host.docker.internal` 的临时副本，不改原文件、不打印凭据。
- 缓存卷只挂 `CARGO_HOME` 下的 `registry` 与 `git`（官方 `rust` 镜像的 `CARGO_HOME` 是 `/usr/local/cargo`，换镜像时用 `FSC_CARGO_HOME_IN` 覆盖）。工具链始终来自镜像：命名卷只在首次为空时从镜像填充，挂在整个 `CARGO_HOME` / `RUSTUP_HOME` 上会让换过的镜像继续用卷里的旧工具链，构建身份与配置不符。需要缓存 rustup 时显式设置 `FSC_RUSTUP_VOLUME`，换镜像版本时同步换卷。
- target 卷里默认开增量（`CARGO_INCREMENTAL=1`，`verify-docker.sh` 用 `FSC_INCREMENTAL` 覆盖）；冷全量与大改后重链按本文 §7 关增量。
- 用**独立 target 目录**（命名卷）避开 IDE 语言服务器的并发检查，同时让增量产物跨容器复用：冷编译几分钟，挂卷后稳态几秒。
- 提供统一入口：`test`（可带测试套名做定向）/ `test-changed` / `check` / `clippy` / `fmt`（只读检查）/ `serve`。**格式化写回在宿主机跑**。
- 并行会话用 `FSC_PORT=18081` 之类错开服务端口，避免抢同一个端口。

### 定向测试与增量测试

**改哪跑哪**：`verify-docker.sh test <套名> [更多]`（自动补 `_test` 后缀）。单文件重构时这是主力命令——改一处跑 24 套会慢一个数量级。

`test-changed` 由 git diff 映射测试套：

- 直接改某测试文件 → 只跑该套；
- 改公共测试工具 → 只跑引用方；
- 改 parity case → 不触发 cargo test，改跑双跑回放；golden 由 Rust 测试断言，改动后退回全量；
- 改 crate 内 `src/`、`tests/` 以外的文件（migrations、模板、`.sqlx` 等，文档除外）→ 退回全量；
- 改公共层（路由汇总、状态、锁文件、配置）或无法判定的域 → **保守退回全量**；
- 新增域时同步维护映射表（映射缺失会默默退回全量，看起来「慢」但不会漏测）。

## 2. 离线录制 / 回放（开发期不跑 Python 服务）

判据：`parity_diff.py` 只按 `<name>.py.txt` / `<name>.rs.txt` 文件名配对，不关心响应来源。于是：

1. `record` —— 从一次覆盖全部 case 的实时双跑产物，把 Python 响应冻结到基线目录，写 `manifest.json`（case 集合、文件哈希、契约指纹、库指纹；`testclient` 提升时另记装配 router 数）。`parity.sh` 会在 run 目录写 `run.json`（契约指纹 + case 名单），`record --from-run` 先核对它：缺 `run.json`、指纹或名单不一致都拒绝导入，避免把旧 query 的响应配上新 case 定义。
2. `check` —— 校验基线完整性；契约指纹变了就提示重录；库指纹只 WARN（统计值会变）。
3. `parity.sh --replay` —— 跳过 Python 探活与请求，复制冻结的 `*.py.txt`，只打 Rust 侧生成 `*.rs.txt`，复用同一个 diff 判定。
4. 实时双跑降级为**批次收尾一次门禁**。

重录触发条件：case 契约变更、Python 侧有契约相关提交、库漂移造成成片差异。重录两条路：从新一次实时双跑导入，或进程内 ASGI 装配录制（不启服务；鉴权依赖不覆盖以保留 401 契约；与基线零差异才允许提升）。进程内录制通过 `FSC_TESTCLIENT_HOOK` 加载项目适配模块，模块的 `build_app(session_factory, cfg)` 返回 `(app, loaded, failed)`；脚本本身不硬编码应用内部导入。

**重录的两条纪律**：

1. **零差异才晋升**。新录的基线必须与旧基线逐 case 一致（状态、有契约意义的响应头、正文都算；`ignore_headers` 显式剔除的除外；Python 侧确实改了契约时才允许出现预期内的差异，并逐条说明）。有意外差异说明录制环境变了（装配的 router 少了、依赖覆盖错了、库被并行会话写过），直接晋升会把错误固化成契约。
2. **核对装配数**。进程内录制要先确认「装配进来的 router 条数」与上次一致；脚本把该数写进 manifest，下次录制不一致时拒绝 `--promote`。某些模块在特定平台下 import 失败会让装配数悄悄变少，表现是**一批 401 case 被录成 404**（依赖没挂上 → 走了别的分支）。这类错误看起来「基线更新成功」，实际是假基线。

**限制**：进程内录制会真实执行 GET 详情接口并使浏览量 +1，可能污染其它批次 golden。默认基线仍用真实服务产物；易变字段必须登记 `ignore_fields`。

**集合语义的数组**：两侧 `array_agg` 都无 `ORDER BY` 时，顺序由执行计划决定，没有契约意义。只有 case 用 `unordered_arrays` **显式登记的 payload 路径**才会递归排序后比较（元素完整性仍逐个校验）；新增这类数组要同步登记，否则会周期性冒假 A 类差异。反过来，如果 Python 侧后来加了 `ORDER BY`，那是契约变更，要移除对应归一化。

**基线目录**：脚本只覆盖同名文件、不删除旧文件，回放只消费 manifest 列出的条目，目录里残留的历史文件不会进入对比。离线回放与 `check` 只需要 Rust 项目与基线目录，`FSC_PY_REF` 只在 `testclient` 录制时使用。

## 3. 静态预检（1 秒级，不占容器轮次）

| 工具 | 检查 |
|---|---|
| `preflight.py --strict` | 路由接线（两种注册写法）、CTE 含 WITH 但缺主体 SELECT、case 重名 / 路径格式 / `ignore_fields` 前缀 / 与基线集合一致 |
| `schema_lint.py check` | 列类型快照 vs repo 层 `try_get::<T>` / `let x: T = row.try_get(...)` / `query_scalar`；`Option<T>` 剥包装、去掉模块路径（`chrono::`、`sqlx::types::` 等）后核对，chrono 与 time 两套类型都认，`Json<T>` 对应 json / jsonb；仅当 `query_scalar` 的 SQL 最外层 SELECT 表达式就是 `COUNT(*)` 时才要求 `i64` |
| `export_contract.py diff` | Python Pydantic 模型字段声明序 vs Rust 同名 struct；只作信息性报告，两侧命名与裁剪本就允许不同 |
| `lint_structure.sh` | R6（`mod.rs` 无逻辑）/ R7（单文件行数）/ R9（文件头三行）判定 + R1/R2/R3/R4/R5 计数 |

`schema_lint` 里「无法判定」是正常的（SQL 别名、表达式列、子查询里的 `COUNT(*)`、非字面量 SQL 参数），只在**确定不匹配**时返回非零。

**响应字段覆盖门禁**：`export_contract.py diff` 是信息性报告，golden 是子集比对——两者都可能放过「上游加字段、Rust 漏字段」。迁移收尾必须逐字段核对 Pydantic schema 与 Rust `Serialize` DTO 的字段名集合；只覆盖错误分支（404/400）的接口视为基线不完整，需造夹具补 200 并逐字段断言。

## 4. 聚合式差异断言

断言式比较在第一个不一致处就 panic，一个 case 有 N 个字段错就要 N 轮。做法：递归收集整棵 JSON 的全部差异路径（类型、NULL、键存在性、数组长度、逐项值），一次性 panic 列全；数字 int/float 同值宽容。口径与 HTTP 双跑的 diff 一致。

## 5. 轮次台账

每次构建动作自动记一条：时间、动作、耗时、退出码。`report` 按动作汇总轮数 / 累计秒 / 失败轮；`analyze` 按天看「时间花在哪个动作」并给出加速判据。批次收尾复盘「成本花在哪一轮」。记录失败不影响构建本身退出码。

目标节奏（单批）：核对 git 与读源码 1–2 轮 → 探库与 SQL 预探 1 轮 → 导出 golden 1 轮 → 写代码 1–2 轮 → 验证链 1–2 轮 → 双跑收尾 1–2 轮，合计约 6–8 轮。

## 6. 收尾检查

- 两侧服务已停，容器无孤儿，端口无监听。
- 输出目录（含真实响应样例）已被版本控制忽略。
- 本地库无测试造成的漂移（写副作用用例已还原；写族授权批次附测前/测后行数证据）。
- 静态结构检查通过（`lint_structure.sh`），R1/R4/R5 计数为 0 或只减不增。
- SSOT 三份文件已更新且互相一致。
- 提交信息含验证证据与遗留差异。

## 7. 磁盘水位与构建静默挂起

容器卷缓存能显著加速，但多个卷可能共用同一块虚拟盘。空间耗尽时的典型表现**不是报错**，而是 cargo 写 last-use sqlite 失败后**挂起**：CPU 不再增长、日志停在 `Compiling ...`，很容易被误当成「编译太慢」。

防护：

1. 构建脚本在启动前检查目标盘可用空间，低于阈值（`FSC_MIN_FREE_GB`，默认 25GB）直接失败退出，不进入构建。
2. 卡住时先看容器进程与 `df`；被 kill 的后台任务可能留下孤儿容器，先停容器再重跑。
3. **不要全清 target**：大量测试二进制的 debug 产物很占空间，全清会触发全量重链。优先清 incremental 或按包清理。
4. 冷全量 / 大改后重链：把 `CARGO_TARGET_DIR` 指到独立盘并关增量（`CARGO_INCREMENTAL=0`），卷内 target 只留给热增量。
5. 证据采集时 stdout / stderr 分开重定向；合并会丢 `test result` 汇总行。

## 8. 非 JSON 产物的验证

导出接口的验证链比 JSON 多一步：

| 产物 | 判据 | 工具 |
|---|---|---|
| xlsx | 两侧用同一 reader 回读，逐格比；浮点容差 + ULP 统计 | `verify_artifacts.py xlsx` |
| zip | 条目名逐条比 + 每个条目内容比 | `verify_artifacts.py zip` |
| HTML / 文本 | 归一化（如需要）后逐字节比 | `verify_artifacts.py bytes` |

- 每个赛项 / 每种报表 / 每种文件名形态都要有 case；覆盖空结果、单行、多行、中文与特殊字符。
- 唯一 ID 每次不同 → 比形态（长度 / 字符集 / 前缀）或用确定性 seed，不比值。
- 无 `ORDER BY` 的列用集合比对并登记，不许用它掩盖漏行。
- 产物证据写到 roadmap 时带上「逐格 diff = 0 / 条目逐条 diff = 0 / ULP 统计」等数字，别写「看起来一致」。

## 9. 外部副作用的验证

- 单元测试中外部调用（对象存储 / 队列 / 第三方 API）一律 recorder 打桩，断言「调用了一次 + 路径形态正确 + 消息体字段齐全」。
- 写族批次核对**测前 / 测后行数与消息残留 = 0**；业务写与事件写同事务。
- 队列 worker 默认 off；验证 `run_once` 的成功 / 失败两条分支，尤其「失败不重投」语义。
- 真实写只在授权隔离场景执行，用白名单路径 + 环境变量凭据，收工清理并复核无残留。

> §10–§11 只在任务明确包含生产只读观测或发布时适用，不属于迁移单元的默认门禁。生产部署仍按目标项目 runbook 和单独授权执行。

## 10. 生产日志与指标审计（只读）

生产日志检查是观察任务。除非用户另外明确要求，不改配置、不重启服务、不触发部署、不写数据库，也不为“验证日志”发起写请求。

1. 固定并记录时间窗、时区、实例/蓝绿槽位、发布版本与样本请求数；把全天/多实例统计和某次发布后的窗口分开，避免混算。
2. 报告 p50、p95、p99、最大延迟、请求量及各 HTTP 状态码数量；单独检查 5xx。4xx 要结合路由鉴权和业务校验解释，不能一律称作服务错误；健康检查等流量是否排除应写明。
3. 不存在已定义 SLO 时只报告观测结果，不自行添加“达标/不达标”阈值。说明采样、解析失败和无法覆盖的实例/时段。
4. 轮转或压缩日志只有在当前工具可靠解码并保留可用时间/级别信息时才纳入错误结论。若解析器无法识别，明确说明该部分未核验，不能把“未检出”写成“没有错误”。
5. 生产日志先下载到任务专用临时位置，分析时避免输出 token、个人信息和原始业务内容；用户要求清理时删除临时副本并复核。
6. 若只做日志审计，不改 Nginx。若任务确实需要只读检查路由，先看生效配置和完整 server/location 块；识别 `location /path` 前缀与 `location = /path` 精确匹配，不能以单一搜索格式未命中就认定规则不存在。
7. CI 将部署与生产延迟审计拆成不同手动 job 时，只执行用户明确要求的那个 job。

## 11. 优化后的 CI/CD 验证链

### 本地反馈层级

| 时机 | 验证 | 目的 |
|---|---|---|
| 每次小改动 | 格式检查、静态预检、受影响模块的快速 check | 秒级暴露语法、接线和类型问题 |
| 定向迭代 | 按 git diff 映射的测试套、相关 golden/parity 回放 | 覆盖本次变更，缩短反馈周期 |
| 公共层/依赖/配置变更 | 回退到全量测试和完整 lint | 避免映射漏判影响范围 |
| 批次收尾 | fmt、clippy、全量测试、结构检查、parity 与非 JSON 产物检查 | 给出完整可交接证据 |

用项目已声明的验证入口串起这些层级，本地与 CI 共用入口或等价命令。Docker 仅是示例；项目使用 WSL 容器或其他运行时就按其脚本执行，不为迁就示例改变本机环境。构建缓存应隔离且可清空，不能让缓存命中替代测试。

### Pipeline 与发布

| 阶段 | 门禁 | 产物/动作 |
|---|---|---|
| `check` | 格式、静态预检、结构规则、快速编译检查 | 失败立即停止后续阶段 |
| `test` | 定向或全量测试、必要的 parity 检查 | 使用与改动范围相符的测试策略 |
| `package` | 仅在前置门禁成功后打包 | 制品记录 commit、pipeline 与校验摘要 |
| `deploy` | 受保护环境、允许的分支/标签、显式手动触发 | 部署前确认版本和回滚点；复用已验证制品 |

- 生产部署、生产延迟审计和普通验证应是可区分的 job；job 名称、触发条件和是否写生产必须清楚。只执行用户请求的动作。
- 发布后核对服务 health/ready、运行实例实际二进制/commit、流量路由和关键错误指标。pipeline 成功只表示 job 成功，不足以证明生产已生效。
- 灰度、蓝绿或单实例部署遵照项目 runbook，不从通用模板照搬流量比例。发布后检查失败时停止扩大流量并按 runbook 回滚，记录回滚版本和验证结果。
- 缓存 key 至少隔离项目、操作系统/目标平台与工具链；缓存故障应导致变慢，不应产生假绿。部署凭据使用受保护变量，日志不得打印密钥。
