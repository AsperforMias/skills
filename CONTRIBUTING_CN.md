<!-- SPDX-License-Identifier: Apache-2.0 -->

# 贡献指南

中文 | [English](CONTRIBUTING.md)

可为可复现问题或流程建议创建 Issue，也可提交聚焦 PR。使用问题见[支持渠道](SUPPORT_CN.md)，敏感报告见[安全政策](SECURITY_CN.md)。禁止公开凭据、私有代码、用户数据或完整 agent 会话。

欢迎有证据且适用范围明确的决策规则、附固定引用和真实验证日期的项目资料修正、保留授权边界的入口精简，以及带最小回归夹具的校验器修复。

`SKILL.md` 保留触发条件、核心约束和参考导航。包内相对链接不依赖相邻技能或作者机器路径。可独立分发的技能保留完整 `LICENSE`、`NOTICE`。协议和项目规则 ID 不重排；历史诊断放入参考资料，不变成通用门禁。

## 提交前

1. 按 [README](README_CN.md) 准备 Python 环境。
2. 运行 `python -m pip check`、`python -m ruff check scripts tests`、`python -m ruff format --check scripts tests`、`python -m ruff check --isolated --select E9,F py2rust/scripts py2rust/assets`、`python scripts/validate.py`、`python -m unittest discover -s tests -v`、`python -m scripts.package --output-dir dist`、`git diff --check origin/main...HEAD`。最后一条检查将要推送的提交，而不是提交后空无一物的工作区；`origin/main` 不存在时它会直接报错失败，而不是悄悄比较空范围，因此先 fetch，或写明真实基线。未提交部分用 `git diff --cached --check`（已暂存）和 `git diff --check`（未暂存）。
3. 行为变化复测[离线场景](docs/validation.md)，有独立上下文时使用独立评估者，只提供原始请求与夹具，不提供预期答案。不为测试指令而操作真实远端资源。
4. PR 说明结果行为、证据、限制和来源；中英文社区文档同步，技能参考正文当前为中文。

结构校验不证明行为。搬移文本不等于复验旧 PR 或环境。阅读[来源说明](docs/provenance.md)，核实贡献权利并保留归属；新增第三方文本、资产、依赖需说明来源和许可证义务。

必需工作流会在 Linux、Windows 以及 Python 3.11、3.14 组合上运行这些门禁。PR 在与 `main` 合并后的结果上检查，推送按完整推送区间检查。CI 会保留分发包七天，便于审阅。

`main` 由 `main-protection` ruleset 保护：改动只能通过 PR 进入，且该 PR 必须通过四个 `validate` 检查——`validate (ubuntu-latest, 3.11)`、`validate (ubuntu-latest, 3.14)`、`validate (windows-latest, 3.11)`、`validate (windows-latest, 3.14)`，以及汇总检查 `Archives are byte-identical across the matrix`；禁止删除分支与非快进推送，仓库管理员保留 bypass 角色，用于发布与事故处理。

除明确另行说明外，贡献按 Apache-2.0 提交，且必须是有权贡献的内容。本仓库不建立 ASF CLA 流程，也不要求 ASF committer 身份。维护者审查行为与范围，CI 通过不自动授权合并。
