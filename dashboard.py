"""codnex • local report workspace."""

import json
import os
from collections import Counter
from pathlib import Path

import plotly.graph_objects as go
import requests
import streamlit as st
from report_tools import comparison_groups, render_html
from workspace_charts import (
    AMBER,
    COLORS,
    TEAL,
    canvas,
    finding_map,
    growth_values,
    ranked,
)

API = os.getenv("QUALITY_API", "http://127.0.0.1:8000")
SUBTITLE = "Multi-Language Code Quality Analyzer as a Service"
PAGES = ["Overview", "Inspector", "Comparison", "Evaluation"]
S = st.session_state
st.set_page_config(
    page_title="codnex", page_icon=":material/code_blocks:", layout="wide"
)
st.markdown(
    """<style>
.block-container{padding-top:3.2rem;max-width:1480px}
[data-testid="stSidebar"]{background:#191c1e;border-right:1px solid #33383b}
h1{font-size:clamp(1.5rem,3vw,2.05rem)!important;letter-spacing:-.045em}
h2,h3{letter-spacing:-.025em} code,pre,[data-testid="stSelectbox"] [data-baseweb="select"]{font-family:Consolas,monospace}
.brand{font:700 22px/1.3 'Segoe UI',sans-serif;letter-spacing:-1px}.brand b{color:#64cdb9}
.kicker{font:600 11px/1.4 Consolas,monospace;letter-spacing:.13em;color:#92b4aa;margin-bottom:.35rem}
@media(max-width:700px){.block-container{padding:3rem .8rem 1rem}}
</style>""",
    unsafe_allow_html=True,
)


def fetch(route):
    response = requests.get(API + route, timeout=20)
    response.raise_for_status()
    return response.json()


def upload(name, data):
    response = requests.post(
        API + "/reports", files={"file": (name, data)}, timeout=300
    )
    response.raise_for_status()
    return response.json()


def activate(report):
    if S.get("report", {}).get("id") != report["id"]:
        S["review"] = {}
        S["page"] = "Overview"
    S["report"] = report


def plot(fig, **kwargs):
    return st.plotly_chart(
        fig, theme=None, width="stretch", config={"displayModeBar": False}, **kwargs
    )


def selected_point(key):
    points = S.get(key, {}).get("selection", {}).get("points", [])
    return points[-1]["customdata"][0] if points else None


def jump(file_index):
    if file_index is not None:
        S.review["file"] = int(file_index)
        S["page"] = "Inspector"


def show_overview(report):
    rows = report["files"]
    counts = Counter(r["status"] for r in rows)
    total = sum(len(r["findings"]) for r in rows)
    coverage, action = st.columns([3, 1], vertical_alignment="center")
    coverage.caption(
        "   ·   ".join(
            f"{counts[s]} {s.lower()}" for s in ("Analyzed", "Incomplete", "Skipped")
        )
    )
    if not rows:
        st.info("This report contains no files.")
        return
    if total:
        first = max(range(len(rows)), key=lambda i: len(rows[i]["findings"]))
        action.button(
            "Inspect findings",
            icon=":material/arrow_forward:",
            type="primary",
            on_click=jump,
            args=(first,),
        )
        heading, search = st.columns([3, 2], vertical_alignment="center")
        heading.subheader("Findings by file")
        heading.caption(
            f"{total} static findings across {sum(bool(r['findings']) for r in rows)} files"
        )
        query = search.text_input(
            "Filter paths",
            placeholder="Filter paths…",
            label_visibility="collapsed",
            key="query" + report["id"],
        )
        indices = [
            i
            for i, r in enumerate(rows)
            if r["findings"] and query.casefold() in r["file"].casefold()
        ]
        if indices:
            key = "rank" + report["id"] + query

            def open_bar():
                pos = selected_point(key)
                if pos is not None:
                    jump(indices[int(pos)])

            plot(
                ranked([rows[i] for i in indices]),
                key=key,
                on_select=open_bar,
                selection_mode="points",
            )
        else:
            st.info("No files with findings match this path.")
    else:
        st.subheader("No static findings reported")
        st.caption(f"Analysis completed for {counts['Analyzed']} of {len(rows)} files.")
    with st.expander("Checks and file coverage", expanded=not total):
        st.dataframe(
            [
                {
                    "Path": r["file"],
                    "Language": r["language"],
                    "Status": r["status"],
                    "Checks": " · ".join(r["coverage"]) or "Unavailable",
                }
                for r in rows
            ],
            hide_index=True,
        )
    left, right = st.columns(2)
    left.download_button(
        "Download JSON",
        json.dumps(dict(report, application="codnex", subtitle=SUBTITLE), indent=2),
        f"codnex-{report['id']}.json",
        mime="application/json",
    )
    right.download_button(
        "Download HTML",
        render_html(report),
        f"codnex-{report['id']}.html",
        mime="text/html",
    )


def function_analysis(row, fn):
    st.subheader("Function analysis")
    st.text(f"{fn['function_name']}   L{fn['start_line']}–{fn['end_line']}")
    estimate = next((g for g in row["growth"] if g["Line"] == fn["start_line"]), None)
    if estimate:
        st.markdown(
            f"Time  `{estimate['Time']}`　 Extra space  `{estimate['Extra space']}`"
        )
        st.caption(estimate["Explanation"])
        curves = [
            (key, growth_values(estimate[key])) for key in ("Time", "Extra space")
        ]
        variables = {value[0] for _, value in curves if value and value[0]}
        if len(variables) == 1:
            fig = go.Figure()
            for label, value in curves:
                if value:
                    fig.add_scatter(
                        x=list(range(2, 33)),
                        y=value[1],
                        name=label,
                        mode="lines",
                        line=dict(
                            color=TEAL if label == "Time" else AMBER,
                            dash="solid" if label == "Time" else "dot",
                        ),
                    )
            var = variables.pop()
            fig.update_xaxes(title=f"Input size · {var}")
            fig.update_yaxes(title="Relative growth (size 2 = 1)")
            st.caption(
                "Theoretical growth · bounded scalar operations · extra space includes output"
            )
            plot(canvas(fig, 245))
    else:
        st.caption(f"No Big-O estimate recorded for this {row['language']} function.")
    metrics = next((m for m in row["metrics"] if m["Line"] == fn["start_line"]), None)
    if metrics:
        st.caption(
            f"Cyclomatic complexity {metrics['Complexity']}　·　Nesting {metrics['Nesting']}　·　{metrics['Source lines']} source lines"
        )
    with st.container(border=True):
        st.markdown("**Local model prediction**")
        pred = next(
            (
                p
                for p in row.get("model_predictions", [])
                if (p["function_name"], p["start_line"], p["end_line"])
                == (fn["function_name"], fn["start_line"], fn["end_line"])
            ),
            None,
        )
        ai = row.get("ai", {})
        if pred:
            st.write(pred["label"].replace("_", " "))
            st.text(pred["model"])
            st.caption(
                f"{ai.get('device', 'Device unrecorded')} · {ai.get('dataset_kind', 'Unrecorded')} training data · "
                + ("Input truncated" if pred["input_truncated"] else "Full input")
            )
        else:
            st.caption(ai.get("message", "Model status unavailable in this report."))


def inspector(report):
    rows = report["files"]
    if not rows:
        st.info("This report contains no files.")
        return
    memory = S.review
    index = st.selectbox(
        "Choose file",
        range(len(rows)),
        index=memory.get("file", 0),
        format_func=lambda i: rows[i]["file"],
        key="file" + report["id"],
    )
    memory["file"] = index
    row = rows[index]
    prefix = f"{report['id']}/{index}"
    state = memory.setdefault(prefix, {})
    st.caption(
        f"{row['language']} · {row['status']} · {len(row['findings'])} static findings"
    )
    with st.expander("File coverage"):
        st.write(" · ".join(row["coverage"]) or "No checks recorded.")
    for notice in row["notices"]:
        st.warning(notice)
    funcs = row.get("functions", [])
    findings = row["findings"]
    lines = row["source"].splitlines()
    fnkey, findkey = "fn" + prefix, "finding" + prefix

    def focus_finding(i):
        if i is None:
            return
        i = int(i)
        state.update(finding=i, focus="finding")
        S[findkey] = i
        line = findings[i]["line"]
        containing = [
            j for j, f in enumerate(funcs) if f["start_line"] <= line <= f["end_line"]
        ]
        if containing:
            j = min(
                containing, key=lambda j: funcs[j]["end_line"] - funcs[j]["start_line"]
            )
            S[fnkey] = state["function"] = j

    def choose_function():
        state.update(function=S[fnkey], focus="function")

    fn = None
    if funcs:
        j = st.selectbox(
            "Function",
            range(len(funcs)),
            index=state.get("function", 0),
            key=fnkey,
            format_func=lambda i: (
                f"{funcs[i]['function_name']} · L{funcs[i]['start_line']}–{funcs[i]['end_line']}"
            ),
            on_change=choose_function,
        )
        fn = funcs[j]
    if findings:
        mapkey = "map" + prefix
        plot(
            finding_map(findings, len(lines)),
            key=mapkey,
            selection_mode="points",
            on_select=lambda: focus_finding(selected_point(mapkey)),
        )
    left, right = st.columns([1.55, 1])
    with right:
        st.subheader("Static evidence")
        if findings:
            i = st.selectbox(
                "Finding",
                range(len(findings)),
                index=state.get("finding", 0),
                key=findkey,
                format_func=lambda j: (
                    f"L{findings[j]['line']} · {findings[j]['rule']} · {findings[j]['category']}"
                ),
                on_change=lambda: focus_finding(S[findkey]),
            )
            f = findings[i]
            st.text(f"L{f['line']}  ·  {f['rule']}")
            st.badge(
                f["category"],
                color={
                    "Quality warning": "orange",
                    "Potential bug": "violet",
                    "Syntax error": "red",
                }.get(f["category"], "gray"),
            )
            st.write(f["message"])
            st.code(f["evidence"], language=None, wrap_lines=True)
            st.markdown("**Suggested fix**")
            st.write(f["fix"])
            st.caption(f["origin"])
        else:
            st.caption("No static findings recorded.")
    with left:
        st.subheader("Source")
        focus = (
            findings[i]["line"]
            if findings and state.get("focus") != "function"
            else fn["start_line"]
            if fn
            else 1
        )
        start = max(1, focus - 5)
        st.code(
            "\n".join(
                f"{'›' if n == focus else ' '} {n:4}  {lines[n - 1]}"
                for n in range(start, min(len(lines), focus + 12) + 1)
            )
            or "Source unavailable",
            language=row["language"].lower(),
        )
        if len(lines) > 18:
            with st.expander("Full source"):
                st.code(
                    row["source"], language=row["language"].lower(), line_numbers=True
                )
    if fn:
        function_analysis(row, fn)
    else:
        st.info(
            row.get("function_coverage", {}).get(
                "message", "Function data unavailable."
            )
        )
        st.caption(row.get("ai", {}).get("message", "Model status unavailable."))


def compare(report, history):
    st.subheader("What changed?")
    ids = [i for i in history if i != report["id"]]
    if not ids:
        st.info("Save another report to compare findings.")
        return
    older = st.selectbox(
        "Earlier report", ids, format_func=lambda i: f"{history[i]} · {i[:8]}"
    )
    if st.button("Compare static findings"):
        S["comparison"] = (
            older,
            report["id"],
            comparison_groups(fetch("/reports/" + older), report),
        )
    pair = S.get("comparison")
    if not pair or pair[:2] != (older, report["id"]):
        return
    st.caption(
        f"{history[older]} ({older[:8]}) → {report.get('project', 'Current report')} ({report['id'][:8]})"
    )
    groups = pair[2]
    key = "changes" + older + report["id"]
    fig = go.Figure(
        go.Bar(
            x=list(groups),
            y=[len(v) for v in groups.values()],
            text=[len(v) for v in groups.values()],
            textposition="auto",
            marker_color=[COLORS[k] for k in groups],
            customdata=[[k] for k in groups],
        )
    )
    fig.update_yaxes(title="Static findings", dtick=1)

    def choose():
        category = selected_point(key)
        if category in groups:
            S[key + "filter"] = category

    plot(canvas(fig, 240), key=key, on_select=choose, selection_mode="points")
    change = st.radio(
        "Show findings", list(groups), horizontal=True, key=key + "filter"
    )
    if groups[change]:
        st.dataframe(
            [
                {k: i.get(k) for k in ("file", "line", "rule", "category", "message")}
                for i in groups[change]
            ],
            hide_index=True,
        )
    else:
        st.caption(f"0 {change.lower()} findings.")


def evaluation(report):
    ev = report.get("model_evaluation")
    st.subheader("Which labels did the model confuse?")
    if not ev:
        st.info("Evaluation data unavailable for this saved report.")
        return
    st.badge(f"{ev.get('evaluation_kind', 'Unknown').title()} dataset", color="orange")
    st.caption(
        f"{ev.get('samples', 'Unknown')} evaluation samples · {ev.get('model', 'Model unrecorded')}"
    )
    labels = [s.replace("_", " ") for s in ev.get("labels", [])]
    if labels and ev.get("confusion_matrix"):
        fig = go.Figure(
            go.Heatmap(
                x=labels,
                y=labels,
                z=ev["confusion_matrix"],
                texttemplate="%{z}",
                colorscale=[[0, "#272e32"], [1, "#37796e"]],
                showscale=False,
                textfont_color="white",
                hovertemplate="Actual %{y}<br>Predicted %{x}<br>%{z} samples<extra></extra>",
            )
        )
        fig.update_xaxes(title="Predicted class", tickangle=-35)
        fig.update_yaxes(title="Actual class", autorange="reversed")
        plot(canvas(fig, 370))
    else:
        st.caption("Confusion matrix unavailable.")
    st.subheader("How do metrics compare by language?")
    langs = ev.get("per_language", {})
    if langs:
        fig = go.Figure()
        for k, color in [("precision", TEAL), ("recall", "#a5afca"), ("f1", "#d3c691")]:
            fig.add_bar(
                name=k.upper() if k == "f1" else k.title(),
                x=[f"{lang} (n={m['samples']})" for lang, m in langs.items()],
                y=[m[k] for m in langs.values()],
                marker_color=color,
            )
        fig.update_yaxes(title="Macro average", range=[0, 1])
        plot(canvas(fig, 265))
    else:
        st.caption("Per-language metrics unavailable.")


with st.sidebar:
    st.markdown('<div class="brand"><b>⌘</b> codnex</div>', unsafe_allow_html=True)
    st.caption(SUBTITLE)
    st.divider()
    mode = st.radio("Report source", ["Upload", "Report History"], horizontal=True)
    try:
        if mode == "Upload":
            file = st.file_uploader("Source file or project ZIP")
            if st.button("Analyze project", disabled=file is None, type="primary"):
                activate(upload(file.name, file.getvalue()))
        else:
            history = {r["id"]: r["project"] for r in fetch("/reports")}
            saved = st.selectbox(
                "Saved reports",
                list(history),
                format_func=lambda i: f"{history[i]} · {i[:8]}",
            )
            rid = st.text_input("Report ID override") or saved
            if st.button("Open report", disabled=not rid):
                activate(fetch("/reports/" + rid))
    except requests.RequestException as exc:
        st.error(f"Local API request failed. {exc}")

if "report" not in S:
    st.title("codnex")
    st.write(SUBTITLE)
    st.subheader("Open a project review")
    st.write(
        "Upload source in the sidebar, reopen a saved report, or inspect the five-language demo."
    )
    if st.button("Open mixed-language demo", type="primary"):
        try:
            activate(
                upload(
                    "baseline.zip",
                    (Path(__file__).parent / "examples/baseline.zip").read_bytes(),
                )
            )
            st.rerun()
        except requests.RequestException as exc:
            st.error(str(exc))
    st.stop()
report = S.report
S.setdefault("review", {})
st.title(report.get("project") or "Archived project")
st.caption(f"codnex　/　{report['id'][:12]}")
page = st.radio(
    "Workspace", PAGES, key="page", horizontal=True, label_visibility="collapsed"
)
if page == "Overview":
    show_overview(report)
elif page == "Inspector":
    inspector(report)
elif page == "Comparison":
    try:
        compare(report, {r["id"]: r["project"] for r in fetch("/reports")})
    except requests.RequestException as exc:
        st.error(str(exc))
else:
    evaluation(report)
