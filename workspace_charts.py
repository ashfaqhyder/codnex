"""Plotly views of recorded analysis data."""

import math
import re
from collections import Counter
import plotly.graph_objects as go

TEAL = "#64cdb9"
AMBER = "#efb964"
COLORS = {
    "Syntax error": "#ed897d",
    "Quality warning": AMBER,
    "Potential bug": "#b59ae7",
    "Added": AMBER,
    "Resolved": TEAL,
    "Carried over": "#94a4b5",
}
MONO = "Consolas, monospace"


def canvas(fig, height):
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="#1b1e21",
        plot_bgcolor="#1b1e21",
        font=dict(family="Segoe UI, sans-serif", color="#e6eae8", size=12),
        height=height,
        margin=dict(l=12, r=14, t=20, b=12),
        clickmode="event+select",
        legend=dict(orientation="h", y=1.02, yanchor="bottom"),
        hoverlabel=dict(bgcolor="#292d31", font_color="#ffffff"),
    )
    fig.update_xaxes(gridcolor="#33383b", automargin=True)
    fig.update_yaxes(gridcolor="#33383b", automargin=True)
    return fig


def ranked(rows):
    order = sorted(
        range(len(rows)), key=lambda i: (-len(rows[i]["findings"]), rows[i]["file"])
    )
    counts = [Counter(f["category"] for f in rows[i]["findings"]) for i in order]
    fig = go.Figure()
    for category in sorted(set().union(*counts)):
        fig.add_bar(
            name=category,
            orientation="h",
            y=list(range(len(order))),
            x=[c[category] for c in counts],
            customdata=[[i, rows[i]["file"]] for i in order],
            marker_color=COLORS.get(category, "#9aaab5"),
            hovertemplate="%{customdata[1]}<br>" + category + " · %{x}<extra></extra>",
        )
    fig.update_layout(barmode="stack", bargap=0.40)
    fig.update_yaxes(
        tickmode="array",
        tickvals=list(range(len(order))),
        ticktext=[
            rows[i]["file"]
            if len(rows[i]["file"]) <= 24
            else "…" + rows[i]["file"][-23:]
            for i in order
        ],
        autorange="reversed",
        tickfont_family=MONO,
    )
    fig.update_xaxes(title="Static findings", dtick=1)
    return canvas(fig, 130 + 32 * len(order))


def finding_map(findings, line_count):
    fig = go.Figure()
    for category in sorted({f["category"] for f in findings}):
        group = [(i, f) for i, f in enumerate(findings) if f["category"] == category]
        fig.add_scatter(
            name=category,
            mode="markers",
            x=[f["line"] for _, f in group],
            y=[category] * len(group),
            customdata=[[i, f["rule"]] for i, f in group],
            marker=dict(size=13, color=COLORS.get(category, AMBER), symbol="diamond"),
            hovertemplate="Line %{x} · %{customdata[1]}<extra>%{y}</extra>",
        )
    fig.update_layout(showlegend=False)
    fig.update_xaxes(
        title="Source line", range=[0.5, max(line_count, 1) + 0.5], tickformat="d"
    )
    return canvas(fig, 135)


def growth_values(expression):
    """Evaluate only the symbolic grammar emitted by complexity.big_o."""
    if not expression.startswith("O(") or not expression.endswith(")"):
        return None
    terms, variables = [], set()
    for term in expression[2:-1].split(" + "):
        factors = []
        for factor in term.split(" · "):
            if factor == "1":
                continue
            m = re.fullmatch(r"(log )?([^\W\d]\w*)(?:\^(\d+))?", factor)
            if not m:
                return None
            variables.add(m[2])
            factors.append((bool(m[1]), int(m[3] or 1)))
        terms.append(factors)
    if len(variables) > 1:
        return None
    try:
        values = [
            sum(
                math.prod(
                    (math.log2(n) if log else float(n)) ** power for log, power in term
                )
                for term in terms
            )
            for n in range(2, 33)
        ]
        return next(iter(variables), None), [v / values[0] for v in values]
    except OverflowError:
        return None
