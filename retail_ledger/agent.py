"""Convert a narrow business question to a typed plan, then reconcile its answer."""

from __future__ import annotations

import calendar
import re
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

METRICS = {
    "净销售额": "sum(cents)",
    "冲减额": "sum(CASE WHEN cents<0 THEN -cents ELSE 0 END)",
    "净销量": "sum(units)",
    "发票数": "count(DISTINCT invoice)",
}
PATTERN = re.compile(
    r"(?P<year>[0-9]{4})[-年](?P<month>[0-9]{1,2})月?\s*(?P<metric>净销售额|冲减额|净销量|发票数)\s*(?P<mode>环比|按国家前\s*[0-9]{1,2}|是多少|为什么变化)?[?？]?"
)


def span(y, m):
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def period(db, metric, dates, trace):
    start, end = map(str, dates)
    # Only metric keys validated by the planner may select an expression.
    expr = METRICS[metric]
    stmt = f"SELECT count(*), {expr}, count(DISTINCT day) FROM ledger WHERE day BETWEEN ? AND ?"
    args = (start, end)
    n, value, days = db.execute(stmt, args).fetchone()
    trace.append(dict(tool="measure", sql=stmt, params=args, rows=n))
    if not n:
        return None
    # Missing days can be closures or missing extracts. Do not invent zero-value days.
    return dict(
        start=start,
        end=end,
        rows=n,
        value=value,
        active_days=days,
        calendar_days=(dates[1] - dates[0]).days + 1,
    )


def groups(db, metric, period, trace):
    stmt = f"SELECT country,{METRICS[metric]} FROM ledger WHERE day BETWEEN ? AND ? GROUP BY country ORDER BY country"
    args = (period["start"], period["end"])
    values = dict(db.execute(stmt, args))
    trace.append(dict(tool="group", sql=stmt, params=args, groups=len(values)))
    if sum(values.values()) != period["value"]:
        raise ValueError("group sum differs from ledger total")
    trace.append({"tool": "reconcile", "difference": 0})
    return values


def fmt(v, money):
    if money:
        return f"£{Decimal(v) / 100:,.2f}"
    return f"{v:,}"


def ask(path, question):
    text = question.strip()
    match = PATTERN.fullmatch(text)
    help_text = "请指定完整月份、一个指标和可选操作。例如 2011-11 净销售额 环比"
    if not match:
        return dict(status="clarify", answer=help_text)
    metric, mode = match["metric"], match["mode"] or "是多少"
    explain = mode == "为什么变化"
    if explain:
        if metric != "净销售额":
            return dict(status="clarify", answer="正负金额拆分只适用于净销售额。")
        mode = "环比"
    try:
        now = span(int(match["year"]), int(match["month"]))
        last = now[0] - timedelta(days=1)
    except (ValueError, OverflowError):
        return dict(status="clarify", answer=help_text)
    top = int(mode[4:].strip()) if mode.startswith("按国家前") else None
    if top is not None and not 1 <= top <= 20:
        return dict(status="clarify", answer="前 N 名仅支持 1 到 20。")
    # A shared invoice may appear in more than one country.
    if top and metric == "发票数":
        return dict(
            status="clarify", answer="去重发票数不可直接跨国家相加，请改查总量或环比。"
        )
    money = metric in ("净销售额", "冲减额")
    trace = []
    with closing(
        sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        sha, n, first, end = db.execute("SELECT * FROM provenance").fetchone()
        out = dict(
            metric=metric,
            unit="GBP pence" if money else "count",
            source_sha256=sha,
            trace=trace,
        )
        trace.append(dict(tool="coverage", rows=n, first=first, last=end))
        dates = [now]
        if mode == "环比":
            dates.append(span(last.year, last.month))
        for a, b in dates:
            if str(a) < first or str(b) > end:
                return dict(
                    out,
                    status="insufficient_data",
                    answer=f"不能覆盖完整的 {a:%Y-%m}，数据边界为 {first} 至 {end}。",
                )
        current = period(db, metric, now, trace)
        if not current:
            return dict(
                out, status="insufficient_data", answer="当月无记录，不能视为零。"
            )
        out.update(
            status="ok",
            current=current,
            answer=f"{now[0]:%Y-%m} {metric}为 {fmt(current['value'], money)}。",
        )
        if top:
            values = groups(db, metric, current, trace)
            out["ranking"] = sorted(values.items(), key=lambda x: (-x[1], x[0]))[:top]
            out["answer"] += " ".join(f"{k} {fmt(v, money)}" for k, v in out["ranking"])
        elif mode == "环比":
            previous = period(db, metric, dates[1], trace)
            if previous is None:
                return dict(
                    out, status="insufficient_data", answer="上月无记录，不能计算环比。"
                )
            base = previous["value"]
            delta = current["value"] - base
            pct = round(delta * 100 / base, 2) if base > 0 else None
            out.update(previous=previous, delta=delta, change_pct=pct)
            if explain:
                bridge = []
                for item in (current, previous):
                    sql = "SELECT sum(max(cents,0)),sum(max(-cents,0)) FROM ledger WHERE day BETWEEN ? AND ?"
                    bounds = (item["start"], item["end"])
                    pos, neg = db.execute(sql, bounds).fetchone()
                    if pos - neg != item["value"]:
                        raise ValueError("gross and reductions do not reconcile")
                    bridge.append((pos, neg))
                    trace.append(
                        dict(
                            tool="bridge",
                            sql=sql,
                            params=bounds,
                            positive=pos,
                            negative_magnitude=neg,
                        )
                    )
                gain = bridge[0][0] - bridge[1][0]
                reduction = bridge[1][1] - bridge[0][1]
                if gain + reduction != delta:
                    raise ValueError("movement mismatch")
                out["bridge"] = dict(positive_effect=gain, reduction_effect=reduction)
                out["answer"] += (
                    f"正金额变化贡献 {fmt(gain, True)}，冲减额变化贡献 {fmt(reduction, True)}。"
                )
            out["answer"] += (
                f"环比 {pct:+.2f}%。"
                if pct is not None
                else f"上期基数非正，较上月变化 {fmt(delta, money)}，不计算环比百分比。"
            )
            if metric != "发票数" and delta:
                a = groups(db, metric, current, trace)
                b = groups(db, metric, previous, trace)
                diff = {k: a.get(k, 0) - b.get(k, 0) for k in a.keys() | b.keys()}
                ordered = sorted(diff.items(), key=lambda x: (-abs(x[1]), x[0]))
                out["drivers"] = ordered[:5]
                residual = delta - sum(v for _, v in ordered[:5])
                out["other_delta"] = residual
                if sum(diff.values()) != delta:
                    raise ValueError("unreconciled movement")
                k, v = ordered[0]
                out["answer"] += f"绝对变化最大的国家为 {k}，变化 {fmt(v, money)}。"
        return out
