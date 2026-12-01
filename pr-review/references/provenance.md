<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Modified for the 2026-11-26 skill adaptation; this file records transformation scope. -->

# 来源与导入边界

本包由维护者提供的架构审查工作资料整理而成，导入日期为 2026-11-26。本次转换采用提供时的工作区内容，并未修改输入材料。导入日期不是历史规则的实际验证日期。

| 输入材料 | 原始字节 SHA-256 | 导入身份 |
|---|---|---|
| review workflow materials | `84be0c11190aef04da5996d32f7769d9717e30efec4ef06be982aa3d86e57d54` | 输入材料摘要 |

转换：提炼技能入口，按原章节和风险索引拆分，保留原稳定规则 ID；将个人机器路径示例参数化，补足包内导航与许可证。输入材料中的外部链接不要求安装所提及的全部工具，也不将历史结论当作当前事实。新入口与本包参考资料构成本版本的维护源，不自动追随输入工作区。

完整导入通用协议、10 个仓库的补充规则和跨项目诊断条目。退役经验中“回复自动改变 resolved 状态”“同根因残留另开线程”和未经授权 Resolve 的冲突处理，以 R11/R12 与 §8 为准。经验索引 ID 在本次首次分配，后续不重排。未执行这些历史 PR 的动态复验，未验证外部链接或当前 GitHub 规则。

继承的 R-PC43、R-PC44、R-PC45 重号保留原身份；索引以标题和唯一后缀锚点消歧，未擅自重排编号。

## 2026-12-01 第二批来源核对

按维护者指示，另核对了六个本地专家包：`metago-code-reviewer` 1.2.1、`code-review-master` 2.0.0、`senior-code-reviewer` 1.2.3、`chaohui-zhong-ai-code-quality` 1.0.0、`superpowers-zh` 1.0.0、`veteran-software-engineer` 1.0.0。六个包的 `plugin.json` 均无 license 字段；除 `superpowers-zh` 的 README 自述改编自 MIT 的 `obra/superpowers` 外，其余未声明来源许可。

本批仅吸收缺口信号并全部重写为原创条文：§5 第 4 项的安全准入核对、第 1 项的金额精度、§5.2 的 Python `eval`/`exec` 与 YAML `safe_load` 禁项及 TypeScript/前端检查项、§4 的"定级只看后果"，以及 §10 的"待确认"字段（把意图或证据未确证的分支结构化记录）。来源中的 P3 第四级与 🔴/🟠/🟡/✅/⚠️/❌ 标记、"宁可误报不可漏报"与"宁降一级"（两个来源互相矛盾）、表扬与肯定项、中文委婉话术、按问题类别固定等级的示例表，均与 §0.4、§0.6、§4、§9 冲突，未采纳。

`senior-code-reviewer` 的 `analyze.py`/`analyze.sh` 未导入：来源无许可，不能随本 Apache-2.0 包再分发；且 `R05` 规定优先使用目标仓库既有工具链，协议不随包携带扫描器，ruff、bandit 等现成工具已覆盖其检测面。`veteran-software-engineer` 的报价、合同、利润、WBS、周报能力与 `superpowers-zh` 的 TDD、头脑风暴方法论不属于 PR review 范围。

## 2026-12-01 追加规则

按维护者指示，本协议增加 `R18`（意图不明时先确认）、`R19`（一次审查完整交付），并在 §0.6 补充修改方向的建议式表述。三处缺口的识别来自核对一个外部 reviewer agent 的角色定义文件：来源包 `code-review-expert` 1.0.3，其 `README` 声明 agent prompt 改编自 `agency-agents` 的 `engineering/engineering-code-reviewer.md`（MIT），该文件 SHA-256 为 `199487a23b03b9adf6271e80b40787780759a8e1727090faebb36958b1a3005a`。

该来源仅用于识别本协议的缺项与冲突，未复制其文本、分级标记、表扬要求或总结式评论通道；新增条文是本次重写的中文表述，仍按 Apache-2.0 分发。该来源本身未经本仓库执行验证，不构成本协议的历史验证记录。

## 2026-12-01 缓存批次来源核对

按维护者指示，另核对了维护者本地专家包缓存目录下约 39 个专家包（含此前 7 个的缓存副本）。该目录不在本仓库内。`py2rs-migration-expert` 1.5.0 即 `py2rust` 专档已导入的同一版本，无新增内容；其余包与代码审查、任务交接和 Python→Rust 迁移领域不重叠，或仅有人设级内容。唯一吸收的缺口信号来自 `gstack` 1.0.0 的 `review` 技能中的数据迁移专项：§5 第 2 项增加 schema/存量数据迁移的破坏性变更面、两阶段上线兼容、迁移可回滚性与锁表风险核对。该来源 `plugin.json` 无 license，仅作缺口信号，未复制其文本；其指纹去重、严重级别标记、置信度评分和自动修复模式分别与 `R12`（根因去重）、§0.4（不接受外部分级映射）、§4（严重性与复现把握度分开判断）和 §0.3（未经要求不修改被审代码）冲突，未采纳。
