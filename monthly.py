"""A small MCP host that reconciles monthly changes before writing a Markdown brief."""

import argparse
import asyncio
import json
import re
import sys
from decimal import Decimal
from pathlib import Path


def gbp(pence):
    sign = "-" if pence < 0 else ""
    return f"{sign}£{abs(Decimal(pence)) / 100:,.2f}"


def label(value):
    # Country names come from the source file. Keep Markdown and HTML inert.
    return re.sub(r"([^\w .-])", r"\\\1", value)


async def prepare(month, ask):
    if not re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", month):
        raise ValueError("use YYYY-MM")
    questions = []
    fingerprint = None

    async def query(task):
        nonlocal fingerprint
        question = f"{month} {task}"
        questions.append(question)
        data = await ask(question)
        if data["status"] != "ok":
            raise ValueError(data["answer"])
        if fingerprint is None:
            fingerprint = data["source_sha256"]
        if data["source_sha256"] != fingerprint:
            raise ValueError("ledger changed between queries")
        return data

    sales = await query("净销售额 为什么变化")
    if sum(sales["bridge"].values()) != sales["delta"]:
        raise ValueError("movement does not reconcile")
    invoices = await query("发票数 环比")
    units = await query("净销量 环比")
    lines = [
        f"# {month} · 零售月报",
        "",
        "| 指标 | 本月 | 上月 | 环比 |",
        "|---|---:|---:|---:|",
    ]
    for row in (sales, invoices, units):
        fmt = gbp if row["unit"] == "GBP pence" else lambda x: f"{x:,}"
        change = row["change_pct"]
        pct = "基数非正" if change is None else f"{change:+.2f}%"
        lines.append(
            f"| {row['metric']} | {fmt(row['current']['value'])} | {fmt(row['previous']['value'])} | {pct} |"
        )
    bridge = sales["bridge"]
    lines += [
        "",
        "## 净额变动",
        "",
        f"本月减上月为 **{gbp(sales['delta'])}**。正向交易金额变化贡献 {gbp(bridge['positive_effect'])}，冲减额变化贡献 {gbp(bridge['reduction_effect'])}。",
    ]
    if sales.get("drivers"):
        if sum(v for _, v in sales["drivers"]) + sales["other_delta"] != sales["delta"]:
            raise ValueError("country contributions do not reconcile")
        lines += ["", "| 市场 | 净额变化 |", "|---|---:|"]
        lines.extend(f"| {label(k)} | {gbp(v)} |" for k, v in sales["drivers"])
        lines.append(f"| 其他合计 | {gbp(sales['other_delta'])} |")
    if bridge["reduction_effect"] != 0:
        reductions = await query("冲减额 按国家前3")
        lines += [
            "",
            "## 本月冲减额较高的市场",
            "",
            "以下按当月冲减额排序。冲减可能涉及退款或其他会计调整，具体原因需要原始凭证。",
            "",
        ]
        lines.extend(f"- {label(k)} · {gbp(v)}" for k, v in reductions["ranking"])
    period = sales["current"]
    lines += [
        "",
        "## 数据覆盖",
        "",
        f"本月共 {period['rows']:,} 行，{period['calendar_days']} 个自然日中有 {period['active_days']} 天出现交易。无记录日需结合营业日历核查。",
        "",
        f"来源 SHA-256 `{fingerprint}`",
        "",
        "使用的 MCP 查询",
        "",
    ]
    lines.extend(f"- `{q}`" for q in questions)
    return "\n".join(lines) + "\n"


async def generate(db, month):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "retail_ledger", "serve", str(db)],
        env={"PYTHONUTF8": "1"},
    )
    async with stdio_client(server) as streams, ClientSession(*streams) as session:
        await session.initialize()

        async def ask(question):
            response = await session.call_tool("ask_retail", {"question": question})
            if response.isError:
                raise RuntimeError("ask_retail failed")
            return response.structuredContent or json.loads(response.content[0].text)

        return await prepare(month, ask)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("month")
    parser.add_argument("output", type=Path)
    a = parser.parse_args()
    report = asyncio.run(asyncio.wait_for(generate(a.database, a.month), timeout=120))
    with a.output.open("x", encoding="utf-8", newline="\n") as f:
        f.write(report)
