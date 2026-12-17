# Retail Ledger Agent

面向零售月报的受约束中文问数工具。按月份生成只读查询，校验时间覆盖，拆分正金额和冲减额的变化，并按国家核对贡献。支持固定句式和 MCP 调用。

### 已验证

[独立对账记录](evidence/uci-audit.json) 来自 541,909 行公开交易的实际计算。12 个完整月份的 48 项检查一致。2011 年 12 月仅有截至 9 日的记录，因此拒绝给出整月数值。金额按每行四舍五入到便士后求和，保留负向调整。数据边界检查无法保证月份内部没有漏单。

数据来源为 D. Chen, [Online Retail](https://doi.org/10.24432/C5BW33), UCI Machine Learning Repository, 2015, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。仓库仅含汇总结果。

### 从源码复现

```bash
python -m pip install ".[excel,mcp]"
python -m retail_ledger download online-retail.zip
python -m retail_ledger ingest online-retail.zip ledger.sqlite
python -m retail_ledger ask ledger.sqlite "2011-11 净销售额 为什么变化"
python -m retail_ledger.audit online-retail.zip ledger.sqlite
python check_mcp.py ledger.sqlite
```


使用 Python 3.11 或更高版本。在仓库根目录执行 `python -m unittest discover -s tests -v` 运行离线测试。
