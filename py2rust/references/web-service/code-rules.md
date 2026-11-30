<!-- SPDX-License-Identifier: Apache-2.0 AND MIT -->
<!-- Web 服务专档；改编自 py2rs-migration-expert 1.5.0，来源与许可见 provenance.md。 -->
> 适用：FastAPI / SQLAlchemy → axum / sqlx 的逐接口迁移。R1–R9 是目标项目没有既有约定时的起始模板，不是 py2rust 的全局门禁；项目规则、命名与分层优先。行数上限 `FSC_MAX_LINES` 与豁免 `FSC_EXEMPT` 均可配置。

# 代码一致性规则（R1–R9）

迁移最容易出的问题不是「契约不对」，而是**同一个语义被写成十几种样子**：45 个 service 各自包信封、15 份同名 `parse_bool`、149 处手写错误结构体。这些代码单看都能跑，合起来无法阅读、无法审查、也无法批量修改。

本文件是「同一件事只能有一种写法」的判据。**从第一条接口就按它写**，比迁完 300 条再整改便宜一个数量级（真实项目事后整改用了 12 个批次：先改签名、再收敛文案、再拆文件，每批都要跑全量回归）。

> 分层与目录归属不在这里（见 `layout.md`）。两者冲突时，**写法以本文件为准**，位置以 `layout.md` 为准。

## 0. 规则总表

| 编号 | 规则 | 一句话判据 | 自动检查 |
|---|---|---|---|
| **R1** | 成功响应只有一种信封 | 只允许 `ok(x)` / `ok_msg(msg)` / `ok_msg_data(msg, x)` | `grep -rn '"code": *200' src/routes/ src/services/` = 0 |
| **R2** | service 返回 data，不返回信封 | 签名不出现 `Result<Value>`，除非 data 真是动态结构 | `Result<Value>` 存量设上限，只减不增 |
| **R3** | 写操作的成功文案由 service 返回 | route 里不出现成功文案字面量 | `Result<(), _>` 只减不增 |
| **R4** | 参数解析唯一入口 | `parse_int/parse_bool/parse_id/parse_page` 只在一个文件定义 | 裸名定义数 = 0 |
| **R5** | 业务错误用构造器 | 不手写 `AppError::Business { code, message, data }` | 内联数 = 0（error 模块除外） |
| **R6** | `mod.rs` 只做声明 | 不出现 `async fn` / `sqlx::query` | `lint_structure.sh` |
| **R7** | 单文件行数上限 | 默认 400 行，超了按概念拆 | `lint_structure.sh` |
| **R8** | 豁免必须登记 | 只能在白名单里，且文件头写明理由 | 人工核对 + 白名单 |
| **R9** | 文件头三行注释 | 职责 / 不做 / 对应 Python | `lint_structure.sh` |

`scripts/lint_structure.sh` 覆盖 R6/R7/R9 判定与 R1–R5 计数，纯 grep/find，秒级、不编译。

---

## R1 · 成功响应只有一种信封

允许的三种写法：

```rust
ok(data)                                  // 有 data，handler 尾表达式
Ok(ok_msg("创建成功"))                     // 只有 message，data = null
ok_msg_data("创建成功", out)               // message + data 回显
ok(Page::new(items, total, page, page_size))  // 分页
```

禁止：

| 禁止写法 | 原因 |
|---|---|
| `json!({"code": 200, "message": .., "data": ..})` | 字段名靠字符串，编译期无法检查；慢（见下） |
| service 返回 `{"code":..,"data":..}` 让 route 透传 | 信封职责错位，route 无法统一 |
| route 层 `ok(to_value(x)?)` | 多构造一棵 `Value` 树 = 序列化两次 |
| 各业务文件自定义 `ok` / `success` / `custom_success` | 副本会各自漂移 |

**实测（release，200 行列表，300 次均值）**：

| 写法 | 耗时 | 倍数 |
|---|---:|---:|
| 结构体泛型直包 | **337 µs** | **1.0×** |
| `to_value(data)` → 泛型信封 | 1101 µs | 3.27× |
| `json!({code,message,data})` | 1108 µs | 3.29× |
| 仅 `to_vec(&data)`（无信封下界） | 360 µs | 1.07× |

结论：**信封本身几乎零成本，3.3 倍全来自 `to_value` 的中间 `Value` 树**（200 行 × 7 字段 ≈ 1400 次堆分配 + 二次遍历）。message-only 场景两者都 < 1 µs，选 `ok_msg` 的理由是一致性与类型安全，不是性能。

## R2 · service 返回 data，不返回信封

| data 的真实形态 | service 签名 | route |
|---|---|---|
| 有 / 可定义 `*Out` 结构体 | `Result<XxxOut, E>` | `ok(x)` |
| 分页 | `Result<Page<RowOut>, E>` | `ok(page)` |
| 动态结构（缓存透传、运行时拼 key、树形递归、if/else 两分支类型不同） | `Result<Value, E>` | `ok(v)` |
| Python 侧契约就是裸 dict | 优先补 `#[derive(Serialize)]` 局部结构体 | `ok(v)` |

判据是**「data 的 JSON 形状在编译期是否唯一确定」**，不是「代码里有没有 `to_value`」。为了「类型好看」把后两类强改成具体类型，会逼出两层包装或改变契约。

- `Result<Value>` 存量设一个上限（如 ≤10）并只减不增；每个保留处必须能说出「为什么编译期形状不唯一」。
- 回显结构体统一放 `domain/<module>.rs`，命名 `*Out`；route 层不定义 `Serialize` 结构体。
- 非 200 业务错误统一走构造器（R5），不要手拼 JSON。

## R3 · 写操作的成功文案属于业务语义

| 签名 | route 长什么样 | 评价 |
|---|---|---|
| `Result<(), E>` | `Ok(ok_msg("删除成功"))` | 文案与业务分离，多处复制 |
| `Result<&'static str, E>` | `Ok(ok_msg(msg))` | 目标形态 |
| `Result<String, E>` | `Ok(ok_msg(msg))` | 文案含运行时数值时用（`删除成功(3条)`） |
| `Result<(&'static str, *Out), E>` | `let (m, o) = ..?; ok_msg_data(m, o)` | message + data 回显的写接口 |

边界：**不是所有 `Result<(), E>` 都要改**。只有「被 HTTP handler 直接调用、且紧跟 `ok_msg(...)`」的才改；内部辅助函数（通知、权限校验、对象存储上传）本身没有 HTTP 文案，保持 `()` 是正确的。判据：该函数在 route 里有没有对应的成功文案。

## R4 · 参数解析唯一入口

| helper | 典型重复 | 后果 |
|---|---|---|
| `parse_bool` | 8 份先 `trim`、2 份不 trim、3 份解析 `Value` | `" true "` 在前者是 `Some(true)`、后者是 `None` → **合并会改响应字节** |
| `parse_int` / `parse_id` / `parse_page` | 入参有 `Option<String>` / `&Value` / `&str` 三种 | 校验错误文案与顺序漂移 |

规则：

1. 通用原语收敛到一个 `params` 模块：`parse_bool`（严格）/ `parse_bool_trim`（宽松）/ `parse_bool_value`（JSON body）/ `parse_int_field`（query 形态）。
2. **语义不同的同名函数不许合并**：迁移时按调用点原先是「有 trim」还是「没 trim」原样保留，各自命名。判据永远看行为差异，不看函数名。
3. 域内同名但语义不同的解析必须语义化命名：`parse_query_id` / `urldecode_query_id` / `parse_body_int` / `parse_page_num`…… 裸名只留公共模块。
4. 分页样板收敛成 `collect_page_params(page_num, page_size, &mut errors)`；错误收集顺序与 Python 的字段声明序一致，个别接口把 page 错误排在最前并立即终止，这类要保持手写。

### R4b · 校验文案常量唯一来源

Pydantic 的错误文案是**协议字符串**，不是业务语义，必须只定义一次，其它文件 import：

| 常量 | 值 |
|---|---|
| `FIELD_REQUIRED_MSG` | `Field required` |
| `BOOL_PARSE_MSG` | `Input should be a valid boolean, unable to interpret input` |
| `BOOL_MSG` | `Input should be a valid boolean` |
| `INT_PARSE_MSG` | `Input should be a valid integer, unable to parse string as an integer` |
| `INT_MSG` | `Input should be a valid integer` |

⚠ `BOOL_MSG` 与 `BOOL_PARSE_MSG` 是两种不同文案（字段类型不是 bool vs 字符串解析 bool 失败），出现过「常量名装错值」的真实事故。**判据永远看文案字面值**。

## R5 · 业务错误用构造器

```rust
// ✗ 手写结构体，149 处复制，每处都要写三遍 data: None
return Err(AppError::Business { code: 404, message: "公告不存在".into(), data: None });

// ✓
return Err(AppError::not_found("公告不存在"));
```

提供 `not_found / bad_request / forbidden / unauthorized / business(code, msg)` 与链式 `with_data`。构造器只简化构造，**不改变 code → HTTP status 的映射**，迁移时不要顺手「修正」错误码。

## R6 · `mod.rs` 只做声明

允许：`mod x;` / `pub mod x;` / `pub use x::y;` / 纯 `const` / 纯 `type` 别名。
不允许：`async fn`、SQL、业务 helper（移入子模块或 `common.rs`）。

三层同构违规（repo/services/routes 的 `mod.rs` 同时含逻辑）通常说明这个域是一次性成批生成的，拆分时**三层按同一划分**，否则读代码要在两套结构间映射。

## R7 · 单文件行数上限，按概念拆

判据 5 条：

1. **按概念拆，不按行数切**：拆出的每个文件要能用一句话说清管什么；出现 `part1.rs` / `part2.rs` 就是拆错了。
2. **对外路径不变**：`pub use` 重导出，调用方 import 一行不改（验收标准之一就是「其它文件零改动」）。
3. **同层同构**：`routes/x.rs` 拆成 `routes/x/{a,b}.rs` 时，`services/x.rs` 用同样划分。
4. **一次只拆一个文件，拆完立刻跑测试**。
5. **拆完 golden 必须不变**——变了说明动了逻辑。

## R8 · 豁免必须登记

只有同时满足才可豁免：(a) 只有一个公开函数或零公开函数；(b) 主体是单一长算法 / 纯数据定义；(c) 拆分会使内聚性下降。典型例子是 HTML 白名单清洗器（单趟状态机 + 跨文件共享游标）。

豁免必须写进白名单并在文件头注明：

```rust
// 豁免：行数上限（460 行 > 400）。本文件只有 1 个公开入口，主体是单趟扫描状态机，
// 拆分需跨文件共享游标，内聚性会下降。登记位置：一致性规则 §R8 白名单。
```

## R9 · 文件头三行注释

```rust
// 职责：……
// 不做：……
// 对应 Python：……
```

好处在交接：新会话读文件头就能判断该不该在这里改。迁移项目里「对应 Python」尤其值钱——它是契约追溯的入口。

---

## 收工验收（可复制）

```bash
SRC=${FSC_CRATE:-crates/app}/src

grep -rn '"code": *200' "$SRC/routes/" "$SRC/services/" | wc -l            # R1 期望 0
grep -rh "^pub async fn\|^pub fn" "$SRC/services/" | grep -c "Result<Value," # R2 只减不增
grep -rn "Result<(), AppError>" "$SRC/services/" | wc -l                   # R3 只减不增
grep -rnE "fn (parse_bool|parse_int|parse_id|parse_page)\(" "$SRC" \
  | grep -v "params.rs" | wc -l                                            # R4 期望 0
grep -rn "AppError::Business {" "$SRC" | grep -v "error.rs" | wc -l        # R5 期望 0

bash scripts/lint_structure.sh                                             # R6/R7/R9
```

## 迁移时的落地顺序

机械替换优先、按风险从低到高：

1. **签名层**（只改签名不改逻辑，风险最低）：`to_value(具体类型)` → 具体类型；分页包一层 `to_value` → `Page::new`。
2. **信封层**：service 里手拼信封 → 返回 data / 文案；route 统一 `ok` / `ok_msg` / `ok_msg_data`。
3. **错误与文案**：手写错误结构体 → 构造器（脚本驱动，逐文件过 diff）；文案常量收敛到单一来源。
4. **解析层**：同名 helper 收敛 + 语义化命名（最容易改错语义，必须 golden 全绿）。
5. **结构层**：`mod.rs` 逻辑外移、超长文件按概念拆（纯移动，golden 不许变）。

每一步之后都跑一次定向测试；全部完成后跑一次全量与 clippy，再收尾。
