# Step 9: a tool that returns a user interface. This uses MCP Apps through Prefab.
#   fastmcp dev apps code9_ui_server.py     -> preview the tool in a browser, no agent needed
#   python code9_ui_server.py --html        -> save the same UI as dashboard.html (for a plugin or a web page)
import sys
from collections import Counter
from pathlib import Path

from fastmcp import FastMCP
from prefab_ui.app import PrefabApp
from prefab_ui.components import H3, Card, CardContent, Column, DataTable, DataTableColumn, Grid, Metric, Muted
from prefab_ui.components.charts import BarChart, ChartSeries

import ticket_api

mcp = FastMCP("ticket-ui")
TOKEN = "demo-api-token"  # the fake class token


def build_dashboard(title: str) -> PrefabApp:
    tickets = ticket_api.list_tickets(TOKEN)
    open_tickets = [t for t in tickets if t["status"] != "resolved"]
    by_status = Counter(t["status"] for t in tickets)

    with PrefabApp(title=title) as app:
        with Column(gap=4, css_class="p-6"):
            H3(title)
            Muted("Built by a tool. The model chose the tool and the title.")
            with Grid(columns=3, gap=4):
                for label, value in [
                    ("Not resolved", len(open_tickets)),
                    ("High priority", sum(t["priority"] == "high" for t in open_tickets)),
                    ("Amount at stake", f"Rs {sum(t['amount'] for t in open_tickets):,}"),
                ]:
                    with Card():
                        with CardContent(css_class="p-4"):
                            Metric(label=label, value=value)
            BarChart(
                data=[{"status": s, "tickets": n} for s, n in by_status.items()],
                series=[ChartSeries(data_key="tickets", label="Tickets")],
                x_axis="status",
                height=180,
                animate=False,
            )
            DataTable(
                columns=[DataTableColumn(key=k, header=k.capitalize(), sortable=True) for k in ("id", "customer", "subject", "status", "priority", "amount")],
                rows=tickets,
                search=True,
            )
    return app


@mcp.tool(app=True)
def show_ticket_dashboard(title: str = "Support tickets") -> PrefabApp:
    """Show all support tickets to the user as an interactive dashboard with a chart and a table."""
    return build_dashboard(title)


if __name__ == "__main__":
    if "--html" in sys.argv:
        page = Path(__file__).parent / "dashboard.html"
        page.write_text(build_dashboard("Support tickets").html(), encoding="utf-8")
        print("Saved", page.name, "- open it in a browser")
    else:
        mcp.run()  # stdio
