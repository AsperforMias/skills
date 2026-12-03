<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Modified for the 2026-11-26 skill adaptation; this file records transformation scope. -->

# 来源与导入边界

本包由维护者提供的 Python-to-Rust 迁移工作资料整理而成，导入日期为 2026-11-26。输入材料的字节摘要按提供时的工作区内容记录在 `docs/source-manifest.json` 的 `working_tree_sha256` 字段，同条目的 `adapted_from_input` 只标记本包内容是否经过改编；本包内容属于整理与改编——提炼技能入口、按原章节拆分、把个人机器路径参数化——不改变既有规则的语义。导入日期不是历史规则的实际验证日期。

| 输入材料 | 原始字节 SHA-256 | 导入身份 |
|---|---|---|
| migration workflow materials | `e12f83b4eefd52fd9d4ae97041eca781eabd0eb951384b84df7aed50f7728d73` | 输入材料摘要 |

转换：提炼技能入口，按原章节和风险索引拆分，保留原稳定规则 ID；将个人机器路径示例参数化，补足包内导航与许可证。输入材料中的外部链接不要求安装所提及的全部工具，也不将历史结论当作当前事实。新入口与本包参考资料构成本版本的维护源，不自动追随输入工作区。

本包从项目材料提炼迁移方法。具体项目的路径、依赖、工具选择和兼容约束均属于可选案例，应以目标仓库的当前事实重新核实；通用入口和基线现已按任意 Python 项目表述。本次重命名未执行特定项目代码、原生构建或性能测量。
