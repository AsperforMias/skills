<!-- SPDX-License-Identifier: Apache-2.0 -->

# 变更记录

中文 | [English](CHANGELOG.md)

## 未发布

- 为 `py2rust` 增加可选的 FastAPI / SQLAlchemy → axum / sqlx 专档：500 边界预修门禁、夹具隔离 golden、静态预检、离线 parity、产物对照与 CI/CD 工具链。专档服从核心证据与门禁，不扩大写库、部署或 review 权限。
- 修正专档工具链的评审问题：状态码与响应头校验、bool 与数值/数组排列的分类、case 级数组归一化、headers 与环境变量透传、非 GET 显式 opt-in、`testclient` 项目 hook、schema 类型映射、选测回退、ZIP 重名条目、容器 `CARGO_HOME` 与 MIT 声明。
- `verify_artifacts.py` 默认对未登记的浮点差异判失败；`parity_diff.py` 在仍有未分类顺序差异时返回非 0；multipart 请求两侧都不再发送 case 声明的 `Content-Type`；`schema_lint.py` 只把最外层 `SELECT COUNT(*)` 判为计数。
- 第二轮评审：正文按媒体类型比较、报告不打印 `Set-Cookie` 值、补齐 case/响应覆盖检查、`parity.sh` 无损传递 case 字段、`record --from-run` 校验 `run.json` 指纹、`--promote` 前比对响应头、`export_contract.py` 按模块限定名解析模型并支持字段覆盖、`select_tests.py` 按路径边界匹配 crate、`verify_artifacts.py` 处理公式/布尔/zip 条目定位。

## v0.1.3 - 2026-11-30

- 非字符串 frontmatter 键报 `unsupported frontmatter fields`，不再崩溃并丢掉其余结果（#16）。
- 整个仓库只扫描一次：文档循环、可达性遍历与显式锚点检查共用每个 Markdown 文档的同一次读取（#17）。
- 隐藏文件与目录不进分发归档、不计入 PASS；文档链接到隐藏条目在校验期报错；隐藏目录视为草稿，不算技能包（#18）。
- `SHA256SUMS` 以 LF 写出，`sha256sum -c` 在 Windows 上也能通过；归档元数据固定，同一棵树重建得到相同字节（#19）。
- 空白检查覆盖完整推送区间；推送没有可信 base 时逐提交检查（#20）。
- 本地门禁改为 `git diff --check origin/main...HEAD`，不再检查工作区（#21）。
- 按当前字段描述清单，去掉对私有工作台的指代（#22）。
- 单独成段说明已生效的 `main-protection` ruleset（#23）。
- 记录私密漏洞报告渠道已启用（#24）。
- 归档成员改为存储而非 deflate，并按区分大小写的 POSIX 路径排序，使每条 CI 矩阵腿都产出字节一致的归档，并由汇总作业比对它们的 `SHA256SUMS`（#25）。
- PR 在与其基线合并后的结果上检查，而不是只检查 PR head（#26）。
- 工作流只为推送到 `main` 的 push 运行，PR 的每次更新只跑一遍矩阵（#27）。
- apache-dubbo-go profile 的三条过期事实标明使其失效的上游提交，并把串行 Integration Test 的端口冲突记为 CI 抖动（#29）。
- 入口文件名大小写与 `SKILL.md` 不符时在所有平台都报错，不再静默跳过其 frontmatter 检查或误报缺少入口（#30）。
- 归档构建器缺少依赖时按真实模块名报错，不再是 `No module named 'validate'`（#31）。
- `LICENSE`、`NOTICE`、`agents/openai.yaml` 与 `references`/`agents`/`assets` 标记目录改为按目录项解析：拼写不符的分发文件在两个平台都只报一条，不再本地通过、Linux 失败；仓库根 `LICENSE` 拼写不符也照报，不再静默跳过许可证对照（#40）。
- 拼写不符的标记目录报 `marker directory case differs`，不再变成两个平台都不报；目录链接没有入口文档时只报一条，目录内的文件由这条结论认领，不再重复报成孤儿（#40）。
- `README.md` 只要声明了任意一个包就必须声明全部包，链到包内任意文件（含缺入口文档的目录）也算声明；拼错的分发文件不再同时被判成孤儿（#40）。
- `PASS` 行只在 README 交叉核对确实执行时才写明该检查，避免把“没跑”读成“跑过且通过”（#40）。

已从 `main` 发布为 `v0.1.3`；不表示真实任务验收。

## v0.1.2 - 2026-11-29

- 拒绝分发无法从任何 Markdown 链接到达的文件；`LICENSE`、`NOTICE` 与 `agents/openai.yaml` 作为校验本身要求的分发文件仍豁免。
- 链接判定收敛为一份：可达性遍历与链接检查共用同一解析器——路径大小写与磁盘不符在任何平台都单独报出，目录链接先落到 `index.md` 或 `SKILL.md` 再查锚点，`..` 先做词法规整再落盘，反斜杠分隔符单独成判据，指向空处的链接（缺失文件、悬空软链）判为缺失而非越界。
- 无法按 UTF-8 解码的 Markdown、`LICENSE` 或入口文件只记一条错误，不再抛异常丢掉其余结果。
- 每个文档只读取、解析一次：本仓全量校验在 Windows 上从 3.4 秒降到 2.5 秒，测试由 22 项增至 36 项。
- `pr-review` 新增 `R17`（依赖与许可准入）：区分新引入、提升为直接依赖与版本变更三种形态，提升或升级时重核许可，对无说明地改指 git、本地路径、fork 或近似包名形成 Finding。

已从 `main` 发布为 `v0.1.2`；不表示真实任务验收。

## v0.1.1 - 2026-11-27

- 新增任务 Issue 交接、Python 项目 Rust 优化、工程化 PR 审查三个独立技能。
- **破坏性变更**：将 `task-issue-harness` 技能重命名为 `task-issue`；升级前需删除旧安装目录，并将 `$task-issue-harness` 调用改为 `$task-issue`。
- 将 PR 审查技能重命名为 `pr-review`。
- 将 Python → Rust 技能命名为 `py2rust`，并将项目配置改为按目标仓库核实。
- 拆分参考流程，保留审查规则 ID，索引 10 个仓库规则及历史诊断。
- 退役冲突的历史线程处理，记录来源摘要与工作区修订。
- 增加离线校验、回归测试和 Linux/Windows CI 配置。
- 补齐双语社区文档、非官方中文许可证与各包分发声明。

已从 `main` 发布为 `v0.1.1`；不表示真实任务验收。
