<!-- SPDX-License-Identifier: Apache-2.0 AND MIT -->
<!-- Web 服务专档；改编自 py2rs-migration-expert 1.5.0，来源与许可见 provenance.md。 -->
> 适用：FastAPI / SQLAlchemy → axum / sqlx 的逐接口迁移。通用证据分类、强制 Rust、真实入口身份与性能判据仍按 py2rust 核心 §3 / §7 / §8；本文件只补该栈细节。目标项目已有约定优先于本专档模板。非 JSON 产物仍须遵守核心 §8 的无损比较与规范化登记规则。

# 非 JSON 产物的契约对齐（xlsx / zip / HTML / 文件流）

导出接口返回的是文件而不是 JSON 时，HTTP 双跑的 `status + body diff` 只能证明「请求成功了」，证明不了内容一致。真实项目里这类接口最容易出假通过：xlsx 看着差不多但单元格差 1 个 ULP、zip 下载能打开但条目名少一个前缀、HTML 渲染出来一样但空白字符不同。

本文件定义三类非 JSON 产物的判据。

## 1. 通用原则

1. **不比对二进制等价，比对「语义产物」**：xlsx 回读成单元格矩阵比、zip 解成条目名清单比、HTML 归一化后逐字节比。容器时间戳、压缩算法差异等不影响语义的部分不要求字节相同。
2. **先让两侧产出在同一可比较形态**：用同一个库回读（例如两侧 xlsx 都用同一个 reader），避免「用写侧的库读、读侧的库读」造成假差异。
3. **差异必须可定位到「第几格 / 第几条 / 第几个字节」**：只报「文件不一样」等于没报。
4. **保留 Python 参考值**：如果 Python 经 `pandas → openpyxl` 写数字只保留 16 位有效数字，Rust 仍按契约精度输出；把参考值替换成不同值的归一化属于有损变更，必须经用户批准并登记，不能因为落在容差内就视为通过。容差只吸收同一数值的二进制表示差，不接纳不同的业务值。

## 2. xlsx：逐格对照

判据：两侧文件都能被同一 reader 打开，单元格矩阵逐格一致（字符串 / 整数 / 日期 / 布尔按值比；浮点默认要求逐格相等，只有显式登记 `rel_tol` 才允许容差内差异）。

```python
# 比对脚本的核心（scripts/verify_artifacts.py xlsx）
import math
from openpyxl import load_workbook

REL_TOL = 0.0  # 默认必须相等；只有登记过容差才改成 > 0

a = list(load_workbook(py_path, data_only=True).active.iter_rows(values_only=True))
b = list(load_workbook(rs_path, data_only=True).active.iter_rows(values_only=True))
assert len(a) == len(b), f"行数 {len(a)} != {len(b)}"
for r, (ra, rb) in enumerate(zip(a, b), 1):
    assert len(ra) == len(rb), f"({r}) 列数 {len(ra)} != {len(rb)}"
    for c, (x, y) in enumerate(zip(ra, rb), 1):
        if isinstance(x, float) and isinstance(y, float):
            if not math.isclose(x, y, rel_tol=REL_TOL, abs_tol=0.0):
                raise AssertionError(f"({r},{c}) {x} != {y}")
        elif x != y:
            raise AssertionError(f"({r},{c}) {x!r} != {y!r}")
```

要点：

- 每个赛项 / 每种报表都要有 case；覆盖空结果、单行、多行、含中文、含浮点、含弃赛 / 过滤行。
- 浮点默认**精确比较**，任何 `ulp` 差都判 FAIL 并打出格子坐标与 `ulp=N`。确有二进制表示差需要放行时，用 `--rel-tol` 显式登记；放行项会被单独计数并在总结里列出，不能当作「值一致」，契约值仍以 Python 参考值为准。
- **过滤条件差异**是常见契约怪癖：分页列表可能排除弃赛行，导出接口不排除。两侧要分别记 SQL 布尔参数，不能因为「都是同一个报表」就复用一份查询。
- 日期、数字格式（千分位、百分比）要按**单元格值 + 显示格式**分别确认，别只看值。

## 3. zip：条目名逐条对照

判据：条目名集合与顺序语义一致，每个条目内容按上节规则比。

```python
import zipfile
za, zb = zipfile.ZipFile(py_path), zipfile.ZipFile(rs_path)
ia, ib = za.infolist(), zb.infolist()
assert len(ia) == len(ib), f"条目数不同: {len(ia)} != {len(ib)}"
for x, y in zip(ia, ib):
    assert x.filename == y.filename, f"条目名不同: {x.filename} != {y.filename}"
    assert za.read(x) == zb.read(y), f"内容不同: {x.filename}"
```

要点：

- 文件路径的构造规则（前缀、赛事 / 车队 ID、中文文件名、后缀）要**逐字符对齐**，这是最常出错的地方。
- 若条目顺序在契约上无意义，按集合比并登记，但**保留重名条目的重数**；有顺序意义就严格逐条比。按名字查 `read(name)` 会吞掉重名条目，必须按 `ZipInfo` 逐个比较。
- 空 zip、单文件 zip、含中文 / 空格文件名的 zip 都要有 case。

## 4. HTML / 文本：逐字节或归一化后逐字节

判据：Python 侧模板引擎产物与 Rust 侧手工展开的产物**逐字节一致**（或在明确登记的归一化后一致）。

- 覆盖：缺字段、可选字段为空、角色过滤、重复行、超长文本、HTML 特殊字符转义。
- 空白字符、换行符（CRLF vs LF）、尾部换行差异要显式处理，不能「看渲染结果一样」就算过。
- 如果 Python 侧用了模板引擎（Jinja 之类），把「模板 + 数据 → 输出」的映射逐段记录，Rust 侧按同一顺序展开。

## 5. 文件流响应

- 校验 HTTP 头：`content-type`、`content-disposition`（文件名、编码）、`content-length`。
- 文件内容按上面三节比。
- 大文件用流式 / 临时文件对比，不把二进制塞进 JSON 证据。
- 响应体里出现的真实数据必须先脱敏再落盘。

## 6. 动态值与集合语义

- 唯一 ID（ULID、UUID）每次都不同：比对**形态**（长度、字符集、前缀）而不是值；若需逐字符对照，让两侧用同一个固定 seed 或注入确定性生成器。
- 数据库 `DISTINCT` / 无 `ORDER BY` 的列：Python 侧取值不确定时，Rust 侧用确定性规则（如 `DISTINCT ON + ORDER BY id`），比对脚本按「该记录集里的真实集合」做集合校验，而不是要求逐行相同。
- 上述每一处归一化 / 集合比对都要在证据里登记，防止它掩盖真实的漏行。

## 7. 工具

`scripts/verify_artifacts.py` 提供三个通用子命令：

```bash
python scripts/verify_artifacts.py xlsx  <python.xlsx> <rust.xlsx> [--rel-tol 1e-15]
python scripts/verify_artifacts.py zip   <python.zip>  <rust.zip>  [--unordered]
python scripts/verify_artifacts.py bytes <python.file> <rust.file>
```

退出码 0 表示一致，非 0 表示找到第一个差异（并打印定位信息）。需要在特定项目里扩展（多 sheet、指定列容差）时，复制脚本改造即可，别把它塞进通用包。
