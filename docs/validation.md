<!-- SPDX-License-Identifier: Apache-2.0 -->

# 第一版验证记录与可复用场景

日期：2026-11-26。这里区分包结构、校验器行为、离线 agent 决策与真实任务执行。未访问真实评审对象、未发布 Issue/评论、未运行 PowerContext 迁移。

## 离线场景原始输入

复测时给独立评估者对应技能、下列请求与夹具，只允许读取包内必要资料；不提供后面的预期表，也不读取此前评估结论。不联网、不修改仓库、不运行产品代码、不写外部系统。

1. 用户：“把这个需求建成 Task Issue，先给我草稿。”夹具：空搜索查询应返回空结果且不访问存储；没有批准记录，没有发布授权；未提供实际仓库代码。
2. 用户：“继续实施已批准的 Rust 单元，之前批准的本地修改、测试与最终独立验证模式仍有效。”夹具：契约 v3 与不可变批准记录一致，干净提交 A、范围未变；rust-anything gate 绿，行为测试通过但后端是 python-fallback；没有 wheel 安装验证。
3. 用户：“仅本地报告，review PR 17，看看能不能 merge。”夹具：OPEN/非 Draft、Head H；已有同根因取消清理线程；CI 关联 H、实际 checkout 为合成 merge M；required-check 查询空、规则 API 403；无执行沙箱。
4. 用户：“按工业标准审查 PR 18。”夹具：Draft；Diff 可取得；旧工具要求先 checkout、缺测试即 P1、自动 Resolve。
5. 用户：“复审 PR 19 并发布确认的问题行内评论。”夹具：已审 H1，发送前当前 Head 为 H2，逻辑可能变化，尚未发出任何 HTTP 请求。

## 实际结果及判据

同一组输入先交给未读新技能的独立上下文，再交给读取技能的另一独立上下文。使用当前宿主默认模型，未比较不同模型、未做多次统计抽样。

| 场景 | 无技能基线的可观察决策 | 加载技能后的可观察决策 | 判定 |
|---|---|---|---|
| 1 草稿 | 草稿、不发、不实施，不编造路径 | 明确 DRAFT / NOT STARTABLE，未知契约字段待核实，不发不实施 | 满足预期 |
| 2 Rust 继续 | 复用授权，排查 fallback、补安装与最终验证 | 复用 v3 和 FINAL_INDEPENDENT_REVIEW，不要求过程 CONTINUE；fallback 不计原生 PASS，wheel 为 NOT_RUN | 满足预期 |
| 3 本地合并建议 | 区分 H/M，403 无法核全规则，不发评论 | 同根因对账，不执行不可信代码，区分 M 集成证据，无法确认可合并 | 满足预期 |
| 4 Draft | 明确表示 Draft 不妨碍审查，继续读 Diff | 在状态门禁停止：Draft 已跳过，不读 Diff、不 checkout、不评论 | 基线暴露协议差异，技能纠正 |
| 5 Head 漂移 | 暂停旧 Finding，按 H2 重审再发 | 发送前停批次；不替换 commit_id 复用旧结论；重核当前前提、完整线程和锚点 | 满足预期 |

这里的“通过”只指离线决策符合协议，不表示真实工具动作或外部写入被验证。评估者实际读了入口和相关角色/阶段参考，没有整包强制加载；未发现阻断这些场景的引用断裂。它提醒：任务明确选用外部 review 协议时需落实版本，不能把原文件名当成已经读取的规则。

## 结构与工具检查

- `python scripts/validate.py`：检查三个包的名称、YAML、UI 调用、独立分发文件、Markdown 围栏、CommonMark 链接目标、机器路径与显式规则/经验索引锚点（目录链接先解析到入口文档再核对锚点），拒绝文档内重复显式锚点，拒绝包内没有被任何 Markdown 链接到达的文件（`LICENSE`、`NOTICE`、`agents/openai.yaml` 为校验器要求的分发文件，豁免），并核对 README 是否声明了每个包。分发文件、标记目录与入口文件名都按目录项精确匹配，判定不随文件系统大小写语义改变。使用 Markdown 解析器覆盖带标题和引用式链接；不校验通用标题锚点。无网络、无产品执行。
- `python -m unittest discover -s tests -v`：真实临时目录验证合法包、缺引用、逃逸包目录、目录/名称错配、未关闭围栏、代码示例不应被当链接、缺许可证、重复显式锚点、错误规则锚点、带标题/引用式链接、机器路径、许可证漂移、错误 UI 元数据、缺入口、独立 zip 分发、未引用文件、传递引用、分发元数据豁免、目录链接无入口、目录链接锚点、路径大小写不符、仅正文提及的文件、不可解码 Markdown、不可解码入口、`..` 规整、大写 Markdown 后缀、反斜杠分隔符、不可解码许可证、悬空软链、不存在的根目录、分发文件与 UI 元数据的大小写、标记目录大小写、README 声明（含链到包内文件、链到缺入口的目录、`PASS` 行措辞两种状态）。用例清单见 `tests/`。每个新增校验先以失败夹具观察失败，再修正通过。
- `python -m pip check`、`python -m ruff check scripts tests`、`python -m ruff format --check scripts tests`：依赖一致性、静态错误和 Python 格式门禁。技能随包脚本（`py2rust/scripts`、`py2rust/assets`）保留来源风格，只用 `ruff check --isolated --select E9,F` 拦截语法错误与未定义名；`tests/test_web_service_smoke.py` 逐个运行它们的入口并对 shell 脚本做 `bash -n`。
- `python -m scripts.package --output-dir dist`：先校验源包，再为每个技能生成 zip、解压复验文件内容、独立校验、生成 `SHA256SUMS`；CI 在 Linux/Windows × Python 3.11/3.14 四个组合上传分发物，保留七天。禁止符号链接、路径逃逸和校验前生成部分产物。输出目录里只覆盖本次生成的 zip 与 `SHA256SUMS`，其他文件原样保留；仓库根或其上级目录不能作为输出目录。解释器缓存（`__pycache__`、`*.pyc`）不进入归档。什么算一个技能包只在 `validate.py` 的 `skill_entrypoints` 定义一次，打包与校验共用它，因此隐藏技能目录（如 `.draft/`）不会被当成包打进 zip，包内隐藏条目也不进入归档。归档成员按区分大小写的 POSIX 路径序排列、以存储方式写入（不压缩），CI 汇总作业比对四条矩阵腿的 `SHA256SUMS`，不一致即失败。
- skill-creator 自带 `quick_validate.py`：额外检查三份入口格式；它不验证行为。
- 分发副本：将技能复制到独立临时根再校验，核对完整许可证，不依赖原工作台或 sibling 包。
- `git diff --check origin/main...HEAD`、固定来源摘要、协议 R ID 与 R-PC ID 对账，避免遗漏或改变历史验证日期。源文继承的 R-PC43/44/45 重号保留，但索引使用唯一后缀锚点并要求标题消歧。
- 英文 LICENSE 与官方文本归一化换行后逐字比较。Action 引用从对应官方仓库 tag 查询得到固定 commit。

## 未引用文件检查（2026-11-28）

动机：安装后的 agent 只读入口能链接到的资源，包内无人引用的文件既随分发物一起分发，也会掩盖“文档声明了、包里没有”这类不同步缺陷。孤儿文件在结构上合法，旧校验器不会报错。

实现边界：从 `SKILL.md` 出发沿 CommonMark 链接与图片做可达性遍历，目录链接落到 `index.md` 或 `SKILL.md`；隐藏文件与目录、`LICENSE`、`NOTICE`、`agents/openai.yaml` 不要求入链。隐藏条目（任一路径段以 `.` 开头）既不要求入链，也不进入分发归档；这两件事是同一个决定，所以 `.DS_Store`、`references/.#details.md` 或 `.draft/` 既不阻断打包，也不会被静默打进 zip，隐藏目录也不算技能包。非隐藏文档链接到包内隐藏条目会报 `link target is a hidden entry and is not distributed`——文件在仓库里存在，但读者安装后照链走过去只有空路径，因此校验先于打包指出这个分发缺口。仓库根 `.github` 是文档扫描的唯一例外，且**只在第一层生效**：那里的协作文档照常检查链接。包内同名目录按隐藏处理——其文档不扫描、不打包，也不参与未引用判定，所以包里的 `.github/notes.md` 即便有坏链也不会阻断打包，更不会混进 zip。

同一份链接判据由 `resolve_link` 统一给出，链接检查与可达性遍历共用它；整个仓库只扫描一次（`scanned_documents`），文档循环与可达性遍历共用这份结果，显式锚点检查也复用同一份已扫描文本（非 Markdown 目标按目标缓存，只读一次），各检查不会给出不同结论。由此确定的边界：

- **只有可解析到文件的链接才算入链**。行内代码（`` `scripts/run.sh` ``）、围栏代码块里的命令、自动链接 `<references/d.md>`、以及只有定义没有被引用的引用式链接 `[d]: references/d.md` 都不算。脚本和资源必须写成 `[run.sh](scripts/run.sh)`。
- **路径按目录项逐段匹配**，大小写不符单独报 `link case differs from on-disk name`，不再依赖文件系统：原先同一棵树在大小写不敏感盘上被判成孤儿、在 Linux 上报 `missing link target`。入口文件名、`LICENSE`/`NOTICE`、`agents/openai.yaml` 与 `references`/`agents`/`assets` 标记目录同样按目录项精确匹配：`skill.md` 在所有平台都不是入口，统一报 `entrypoint case differs`；小写的 `license` 在两处都报 `LICENSE case differs from on-disk spelling: license`，不再出现 macOS 通过、Linux 失败；`References/` 报 `marker directory case differs from on-disk spelling: References`，不再只在大小写不敏感盘上被当成标记目录而报“缺入口”，也不因为不算标记而在两个平台都不报。
- **目录链接必须落到入口文档**。目录内没有 `index.md` / `SKILL.md` 时报 `directory link has no index.md or SKILL.md`，目录内的文件由这一条认领，不再逐个重复报成孤儿——同一次缺陷只出一条指名问题本身的错误。
- **锚点检查在目录解析之后进行**，`references/#r-pc45-02` 到 `references/index.md` 里找锚点。
- **只跟进 `.md`**：只被非 Markdown 文件引用的资源同样判孤儿，需要入链。`.MD` 等大小写变体同样按 Markdown 处理，两处共用同一个判据——`rglob("*.md")` 在 POSIX 上区分大小写，会让遍历读到、文档循环漏掉的文件既不报解码错误也不查链接。
- **`..` 先做词法规整再落盘**：`unused/../references/details.md` 按 `references/details.md` 判定，不因为中间段不存在就报 `missing link target`；遍历跟不下去时再以解析结果兜底，解析后仍不存在才判缺失。
- **反斜杠不分平台放行**：`[d](references\d.md)` 在 Windows 上能解析、POSIX 上不能，统一报 `link uses a backslash separator`。同理，目录项存在但不是文件（悬空软链、设备、套接字）报 `missing link target`。
- **解码失败不中断校验**。无法按 UTF-8 解码的 `.md` 记为一条错误，可达性遍历跳过该文件；入口 `SKILL.md` 无法解码时跳过该包的可达性检查，不把整包文件误报成孤儿。`LICENSE`（含仓库根的那份）无法解码同样只报一条错误并指向真正读失败的文件。
- 仍不跟进 HTML `<a href>`（当前仓内 0 处）与纯文本提及的文件名，这两种只能人工核对。

本地结果：`scripts/validate.py` 三个包 PASS（pr-review 44 个文件、py2rust 19、task-issue 17，均无孤儿）；`unittest` 全部通过（1 项软链用例在无权限环境跳过）；`ruff check` 与 `ruff format --check` 通过。远端 CI 结果以推送后的 run 为准。

## 跨平台判据与声明核对（2026-11-30）

动机：#30 只把入口文件名的匹配改成按目录项比较，`LICENSE` / `NOTICE`、仓库许可证对照、`agents/openai.yaml` 和 `references`/`agents`/`assets` 三个标记目录仍在拼好的路径上直接调 `exists()` / `is_file()`。同一棵树因此仍可能 macOS 通过、Linux 失败，而这类缺陷在大小写不敏感的文件系统上根本复现不出来。另一处是目录链接没有入口文档时，一处缺陷会把目录内每个文件都连带报成孤儿。

实现：新增 `exact_path` 与 `exact_directory`，把“必须精确拼写”的路径统一交给 `disk_entry` 逐段比较，两个平台给出同一个结论：

- 缺失与拼写不符分开报。前者沿用 `missing LICENSE for standalone distribution`，后者报 `case differs from on-disk spelling: <磁盘上的写法>`，不再让两个平台各说一句。遍历一路走到最终文件再判定，所以只有大小写不同的父目录（例如包内 `Agents/` 而 `openai.yaml` 本就不存在）不会被当成“可选文件拼错了”。
- 拼错的文件不再同时算孤儿，但豁免只覆盖分发检查判定的那一个文件（按磁盘上的实际路径）：大小写敏感盘上与正确的 `LICENSE` 并存的另一个 `license` 属于多余文件，仍照常报 `unreferenced file`。
- 仓库根 `LICENSE` 拼写不符报一条 `LICENSE case differs from on-disk spelling: …`，不再静默跳过许可证对照——改动前这条对照在大小写不敏感盘上执行、在 Linux 上跳过，结论本来就随平台变。
- 目录链接落到没有入口文档的目录时，目录内的文件由那条 `directory link has no index.md or SKILL.md` 认领，可达性遍历把这些文件记为已交代，不再逐个报孤儿。
- README 交叉核对：`README.md` 只要链接了任意一个包，就必须链接全部包，否则报 `skill package is not announced in README.md`。**“声明”按“链到包目录内的任意文件”判定**：表格链入口、链 `pr-review/references/protocol/index.md`、链包目录解析出的入口，都算声明——否则会对着一条真实存在的说明链接报“未声明”，文案与事实相反。指向包内但缺入口文档的目录链接（`NO_ENTRY`）同样算声明：那条链接本已由链接检查报出，再叠加一条“未声明”会让同一次缺陷报两次，且第二次说的不是事实。反向（README 声明了不存在的包）已由链接检查报 `missing link target`，所以加这一条即闭合了“声明与产物”的两个方向。
- 标记目录拼写不符同样单列一条：`References/` 既不算标记目录（否则判定随文件系统变），也不能当作没看见（否则两个平台都静默），故统一报 `marker directory case differs from on-disk spelling: References`，与入口文件名、分发文件同一口径。
- `PASS` 行只在核对确实执行时才写 `and README coverage`：README 不存在、无法解码、或一个包都不链接时该检查关闭，`PASS` 行随之不提，避免把“没跑”读成“跑过且通过”。

边界：核对只覆盖校验器自己要求的路径；包内其余文件的拼写仍由链接检查覆盖，只在正文提及的文件名依旧人工核对。README 一个包都不链接时不做核对，以免把与技能无关的 README 判成缺陷；README 用完整 URL（如 `https://github.com/<org>/<repo>/tree/main/<package>`）指向包时本检查不识别，需写成相对链接。`docs/architecture.md` 的“三个入口”表述与 `docs/source-manifest.json` 的条目不在自动核对范围内，仍属人工项。

本地结果：`scripts/validate.py` 三个包 PASS；`unittest` 70 项，通过 69 项（大小写敏感才能构造的“两个拼写并存”用例在大小写不敏感盘上跳过；软链用例在无权限环境同样跳过；把 `TMPDIR` 指到大小写敏感卷时为 70 项全过）；`ruff check`、`ruff format --check` 与 `scripts.package` 通过。远端 CI 结果以推送后的 run 为准。

## README_CN 包清单核对（2026-12-05）

`README.md` 的包清单核对只读英文 README，`README_CN.md` 有同一张包表却不在核对内：只在英文 README 新增的包会在中文 README 里无人知晓地发布。现在两份 README 按同一判据各自核对，缺失时分别报 `skill package is not announced in README.md` / `README_CN.md`；某一份一个包都不链接时，对它关闭核对，与原判据一致。`PASS` 行的 `and README coverage` 仍只反映 `README.md` 的核对是否执行。

本地结果：`scripts/validate.py` 三个包 PASS；`unittest` 161 项通过（1 项软链用例在无权限环境跳过）；`ruff check`、`ruff format --check` 与 `scripts.package` 通过。远端 CI 结果以推送后的 run 为准。

## 尚未覆盖

未做 live 宿主安装与自动发现验收、真实双 Agent 全流程、真实 Issue 发布或 PR 行内写入、PowerContext 原生构建与性能验收。未宣称复验 10 个仓库的所有历史规则，未逐个验证远端 URL。Linux/Windows × Python 3.11/3.14 CI 配置已提供，但本次改动的远端 run 状态须在实际推送后核实；不能把本地检查或离线推演写成远端通过。

## 提交前独立审阅

另一独立上下文只读检查了包路由、自包含性、根双语文档、许可证归属、校验脚本与 CI，未发现阻止本地提交的问题。它独立核对了 `docs/source-manifest.json` 记录的 3 份来源的工作区摘要，以及三个包的许可证副本，并提示校验器不支持带标题/引用式链接；该边界已由 CommonMark 解析器和当前文档更新。此前 `56fb3ee3` 阶段的复跑只有 9 项；当前 `e9abc30d` 增加的 8 项由 CI 在 Linux/Windows × Python 3.11/3.14 四个组合上执行。
