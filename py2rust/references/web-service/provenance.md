<!-- SPDX-License-Identifier: Apache-2.0 AND MIT -->

# Web 服务专档来源与改编范围

本专档改编自 `py2rs-migration-expert` 1.5.0 的随包技能 `fastapi-to-rust-migration`，导入日期为 2026-11-30。导入在维护者指示下执行，不改写来源的既有方法结论。

## 来源身份

| 项目 | 值 |
|---|---|
| 包名 | `py2rs-migration-expert` |
| 版本 | 1.5.0 |
| 技能目录 | `skills/fastapi-to-rust-migration` |
| 文件数 | 30（不含运行时生成的 `__pycache__`） |
| 工作树摘要 | `b2bd0a711f791bfd35187f847b98ef1b52620cf855182cffc825a58abbf666f4` |
| 摘要口径 | 按相对路径排序，对 `相对路径 + NUL + 文件字节 + NUL` 逐项 SHA-256 |

摘要用于标识本次导入输入，不代表存在公开上游发布地址，也不证明历史命令、CI 或平台在当前环境仍可复现。

## 许可与归属

- 源包 `plugin.json` 声明许可证为 MIT，作者字段为 `WorkBuddy Community`。
- 源包没有附带独立的 `LICENSE` 文件或版权行；MIT 文本与版权行见 [MIT-py2rs-migration-expert.txt](../../licenses/MIT-py2rs-migration-expert.txt)，版权行按 `plugin.json` 的 author 字段填写，来源未提供年份。
- 本仓库 `py2rust` 包整体仍按 Apache-2.0 分发；改编自该来源的专档文件按 `Apache-2.0 AND MIT` 分发，并在 `NOTICE` 与本节保留归属说明。
- 若来源版权方要求不同的许可措辞或版权行，应先更新本节与 `py2rust/NOTICE`，再分发本专档。

## 导入内容

导入：

- 10 个 `references/*.md`：契约采集、500 边界、方法论、代码规则、布局、验证、产物、外部副作用、协作与坑表。
- 14 个 `scripts/*`：配置、双跑、diff、录制、预检、类型检查、结构检查、选测、台账、容器验证与产物对照。
- 5 个 `assets/*`：配置样例、golden 模板、case 模板、检查清单与 roadmap 行模板。

未导入：

- 原 21KB 的 `SKILL.md` 入口。其内容按本包“小入口 + 分章参考”的结构改写为 [index.md](index.md)，并删除 agent 专用元数据。
- `agents/py2rs-migration-expert.md`、`plugin.json`、头像与专家 README。它们是 agent 包装层，不是迁移方法，不能扩展本技能的调用或权限。

## 改编

1. 每个参考文件增加适用范围与优先级抬头：核心证据分类、强制 Rust、真实入口身份与性能判据仍以 `py2rust` 为准。
2. 删除源项目绑定的默认路径、字段名、辅助模块名单、统计口径与排序白名单；改用 case 声明或环境变量。保留的通用默认值（如 70 / 20 秒节奏判据）均可用环境变量覆盖。
3. R1–R9、四层目录、Docker 示例明确标为目标项目无既有约定时的起始模板。
4. 长任务、管理员 SSE 与生产只读观测保留为可选产品附录，不进入迁移默认门禁。
5. 示例测试套名 `p0b` / `p1h` 改为 `suite_a` / `suite_b`；删除源项目的版本沿革句。
6. 脚本命令名与环境变量名保持兼容；按评审修正了状态码、数组顺序、布尔类型、空窗口、重名 zip 条目等误判路径，默认对非 GET 请求要求显式 `FSC_ALLOW_WRITES=1`。

## 验证边界

- 导入前对源脚本执行了 Python 编译检查与 shell 语法检查；导入后在本包重新执行，并用合成夹具覆盖差异判定、状态码、headers、数组归一化、zip 重名、空窗口与选测回退。
- 本导入没有运行目标项目的真实迁移、数据库探测、双跑、容器构建或 CI。脚本行为只在本包合成夹具上验证，不构成对具体项目的行为验收。
- 来源方法中的历史数字、耗时、事故与工具结论保持原样，属于调查线索，不是当前事实。

## 维护

本包是专档的新维护源，不自动跟随 `py2rs-migration-expert` 后续版本。上游修订需显式比较、更新本节摘要并重新验证受影响内容。
