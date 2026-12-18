# Retail Ledger Agent · 零售问数与月度对账

[![checks](https://github.com/shangdangejuyuan/retail-ledger-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/shangdangejuyuan/retail-ledger-agent/actions/workflows/ci.yml) · Python 3.11+ · MCP stdio · [Agent Skill](skills/reconcile-retail/SKILL.md)

财务复盘时，销售额的增长有多少来自正向交易增加，又有多少来自冲减减少？这个工具把月份和指标转换为受限的只读查询，按金额和国家各核对一次，保留 SQL、参数与输入文件指纹。

[查看生成的月报](evidence/2011-11.md) · [逐月核对记录](evidence/uci-audit.json) · [MCP 实际返回](evidence/mcp.json)

## 一笔可以核验的账

在 UCI Online Retail 的 541,909 行交易记录上，2011 年 11 月净销售额为 **£1,461,756.25**，比 10 月增长 **36.52%**。

| 组成 | 10 月 | 11 月 | 对净额变化的贡献 |
|---|---:|---:|---:|
| 正向交易金额 | £1,154,979.30 | £1,509,496.33 | +£354,517.03 |
| 冲减额的绝对值 | £84,274.63 | £47,740.08 | +£36,534.55 |
| 净销售额 | £1,070,704.67 | £1,461,756.25 | **+£391,051.58** |

英国贡献 £405,367.59，超过整体增量。荷兰、澳大利亚等市场的下降抵消了部分增长。账本只支持金额归因，判断促销效果还需要活动记录和对照数据。

## 从头复现

在仓库根目录使用独立 Python 环境。以下命令下载原始 ZIP，校验 SHA-256 并导入新账本。重新运行时为账本和报告指定新文件名。

```bash
python -m pip install ".[excel,mcp]"
python -m retail_ledger download online-retail.zip
python -m retail_ledger ingest online-retail.zip ledger.sqlite
python -m retail_ledger ask ledger.sqlite "2011-11 净销售额 为什么变化"
python monthly.py ledger.sqlite 2011-11 november.md
python -m retail_ledger.audit online-retail.zip ledger.sqlite
```

[月报程序](monthly.py) 启动真实 MCP 子进程。它先查净额与归因，再检查发票数和净销量，冲减额发生变化时追加国家排名。来源不一致、归因不平或缺月时停止生成。本地流程无需模型密钥。

## 自有账本与口径

`python -m retail_ledger ingest sales.csv sales.sqlite` 接收 UTF-8 CSV。请先统一为英镑，保留交易的正负号。只使用标准库即可导入 CSV 和运行 `ask`。目标文件系统需要支持硬链接，导入过程中不会覆盖现有账本。

| 必填列 | 约定 |
|---|---|
| `InvoiceNo` | 非空发票标识。统计发票数时包括冲销票据 |
| `Quantity` | 整数。退回的数量可以为负 |
| `InvoiceDate` | ISO 8601 日期或时间，取输入中的本地日期 |
| `UnitPrice` | 以英镑计的有限十进制单价 |
| `Country` | 国家或市场标签 |

每行先把数量乘单价，四舍五入到便士，再对整数求和。冲减额包含所有负向金额，可能涉及会计调整。输出中 `GBP pence` 表示便士。去重发票数只支持总量和环比。上期基数非正时百分比为 `null`。

[查询规划器](retail_ledger/agent.py) 接受固定句式，月份后接净销售额、冲减额、净销量或发票数。可附加「环比」「按国家前 3」或仅用于净销售额的「为什么变化」。排名支持 1–20 名。超出范围返回 `clarify`。

数据只到 2011-12-09，因此查询 2011 年 12 月整月会返回 `insufficient_data`。11 月 30 个自然日中有 26 天发生交易。边界校验不能证明月内没有漏数。

## 接入 Agent

在 MCP 客户端添加 stdio 服务，命令为安装依赖的 Python 解释器，参数为下方数组。使用绝对账本路径。把 [Skill](skills/reconcile-retail/SKILL.md) 提供给宿主模型，即可将自然语言问题映射到受支持的口径。

```json
["-m", "retail_ledger", "serve", "/absolute/path/ledger.sqlite"]
```

调用 `ask_retail` 时可传 `{"question":"2011-11 冲减额 按国家前3"}`。服务只读取启动时指定的数据库。模型不能提交任意 SQL。账本仍含发票号，实际业务数据应保留在本地。

## 验证与数据来源

```bash
python -m unittest discover -s tests -v
python check_mcp.py ledger.sqlite
```

[独立校验脚本](retail_ledger/audit.py) 直接遍历原始工作簿，以 Python 聚合结果对照 SQLite。12 个完整月份各核验净销售额、去重发票数、冲减额、净销售额前三市场，共 48 项均一致。该结果衡量两条计算路径的一致性。CI 使用小型构造账本检查边界及协议，工作簿全量核对在本地执行。

D. Chen (2015), [Online Retail](https://doi.org/10.24432/C5BW33), UCI Machine Learning Repository, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。仓库发布按行舍入后的聚合值及核对结果，省略客户和发票明细。
