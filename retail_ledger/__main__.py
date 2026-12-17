import argparse
import json

from .agent import ask
from .ingest import download, ingest


def main():
    p = argparse.ArgumentParser(description="Reconciled monthly retail metrics")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("download").add_argument("target")
    i = sub.add_parser("ingest")
    i.add_argument("source")
    i.add_argument("database")
    for name in ("ask", "serve"):
        s = sub.add_parser(name)
        s.add_argument("database")
        if name == "ask":
            s.add_argument("question")
    a = p.parse_args()
    if a.cmd == "download":
        return download(a.target)
    if a.cmd == "serve":
        from mcp.server.fastmcp import FastMCP

        app = FastMCP("retail-ledger")

        @app.tool()
        def ask_retail(question: str) -> dict:
            """Use YYYY-MM followed by 净销售额/净销量/冲减额/发票数, optionally 环比 or 按国家前5. Use 净销售额 为什么变化 for a signed revenue bridge. Amounts in integer pence. No SQL."""
            return ask(a.database, question)

        return app.run()
    out = (
        ingest(a.source, a.database)
        if a.cmd == "ingest"
        else ask(a.database, a.question)
    )
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
