"""Streamlit dashboard for Python source review."""
import csv
import io
import json
import tokenize
from collections import Counter
from dataclasses import asdict
from pathlib import Path

import streamlit as st

from engine import MAX_BYTES, review

EXAMPLES = {
    "Compare growth rates": """def count_records(records):
    return len(records)

def total_points(scores):
    return sum(scores)

def pair_count(limit):
    count = 0
    for i in range(limit):
        for j in range(limit):
            count += 1
    return count

def positive_scores(scores):
    return [score for score in scores if score > 0]

def leaderboard(scores):
    return sorted(scores)

def shrink_capacity(capacity):
    while capacity > 1:
        capacity //= 2
    return capacity

def cross_team_pairs(home, away):
    return [(a, b) for a in home for b in away]
""",
    "Find Python defects": """import math

def average(total, count):
    if count == 0:
        return total / count
    return total / count

def first_label(record):
    if record is None:
        return record.label
    return record.label

invalid = (10, 20)[4]
""",
    "Review an unresolved estimate": """def ways(n):
    if n <= 1:
        return 1
    return ways(n - 1) + ways(n - 2)
""",
}
CATEGORIES = ("Syntax error", "Potential bug", "Quality warning")
DISPLAY_NAMES = ("Syntax errors", "Potential bugs", "Quality warnings")


def source_input():
    mode = st.radio("Source mode", ["Paste code", "Upload file", "Example"],
                    index=2, horizontal=True)
    if mode == "Paste code":
        return "pasted.py", st.text_area("Python source", height=290,
                                        placeholder="Paste Python code here.")
    if mode == "Upload file":
        uploaded = st.file_uploader("Python source file", type=["py"])
        if uploaded is None:
            return "", ""
        raw = uploaded.getvalue()
        if len(raw) > MAX_BYTES:
            st.error("Choose a file of 250 KB or less.")
            return "", ""
        try:
            encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
            return uploaded.name, raw.decode(encoding)
        except (SyntaxError, UnicodeError, LookupError):
            st.error("Check the file's encoding declaration and try again.")
            return "", ""
    example = st.selectbox("Example", list(EXAMPLES))
    return example.lower().replace(" ", "_") + ".py", EXAMPLES[example]


def show_findings(report, source):
    if not report.findings:
        st.success("The completed checks found no issues.")
        return
    category = st.selectbox("Category", ["All findings", *CATEGORIES])
    query = st.text_input("Search by rule or message").strip().casefold()
    matches = [item for item in report.findings
               if category in ("All findings", item.category)
               and query in f"{item.rule} {item.message}".casefold()]
    st.caption(f"{len(matches)} of {len(report.findings)} findings")
    if not matches:
        st.info("No findings match these filters.")
        return
    item = st.selectbox("Inspect finding", matches, format_func=lambda finding:
                        f"Line {finding.line} · {finding.rule} · {finding.message}")
    st.caption(f"{item.category} · {item.origin}")
    lines = source.splitlines()
    snippet = "\n".join(
        f"{'>' if n == item.line else ' '} {n:4} | {lines[n - 1]}"
        for n in range(max(1, item.line - 2), min(len(lines), item.line + 2) + 1)
    )
    if snippet:
        st.code(snippet, language=None)
    st.text(item.evidence)
    st.markdown("**Suggested fix**")
    st.text(item.fix)


def show_growth(report):
    st.caption("Static worst-case estimates under the assumptions below. Extra space includes allocated outputs.")
    if not report.growth:
        st.info("Growth estimates are available for functions in compilable Python source.")
        return
    st.dataframe([{key: value for key, value in row.items() if key != "Explanation"}
                  for row in report.growth], hide_index=True, width="stretch")
    row = st.selectbox("Inspect estimate", report.growth,
                       format_func=lambda item: f"{item['Function']} · line {item['Line']}")
    st.write(row["Explanation"])
    with st.expander("How estimates are calculated"):
        st.write("Nested iteration multiplies input sizes. Sequential work adds costs and keeps "
                 "the dominant terms. Materialized collections and copied slices can grow with input size. "
                 "Storage estimates can conservatively accumulate repeated allocations.")
        st.write("Estimates assume built-in collections, bounded-size scalar values and constant-time "
                 "scalar operations. Loop exits and filter selectivity do not reduce the bound. "
                 "While loops, recursion and unresolved calls can require manual analysis.")


def show_report(filename, source, report):
    st.subheader("Analysis results")
    for notice in report.notices:
        st.warning(notice)
    counts = Counter(item.category for item in report.findings)
    columns = st.columns(4)
    for column, category, label in zip(columns, CATEGORIES, DISPLAY_NAMES):
        column.metric(label, counts[category])
    columns[3].metric("Functions", len(report.metrics))
    findings, growth, quality, export = st.tabs(
        ["Findings", "Time & space", "Code metrics", "Export & coverage"]
    )
    with findings:
        show_findings(report, source)
    with growth:
        show_growth(report)
    with quality:
        if report.metrics:
            st.dataframe(report.metrics, hide_index=True, width="stretch",
                         column_config={"Complexity": "Cyclomatic complexity"})
            st.caption("Cyclomatic complexity counts decision points. Nesting shows the deepest decision level.")
        else:
            st.info("Code metrics are available for functions in compilable Python source.")
    with export:
        stem = Path(filename).stem
        st.download_button("Download JSON report", json.dumps(
            {"application":"codnex","subtitle":"Multi-Language Code Quality Analyzer as a Service","file": filename, **asdict(report)}, indent=2),
            file_name=f"codnex-{stem}.json", mime="application/json")
        if report.growth:
            output = io.StringIO()
            writer = csv.DictWriter(output, fieldnames=list(report.growth[0]))
            writer.writeheader()
            writer.writerows(report.growth)
            st.download_button("Download complexity CSV", output.getvalue(),
                               file_name=f"{stem}_complexity.csv", mime="text/csv")
        st.write("Checks include Python compilation, selected Ruff rules, custom AST rules and "
                 "limited value tracking across assignments, selected conditions and early returns.")


st.set_page_config(page_title="codnex · Python", layout="wide")
st.title("codnex")
st.caption("Multi-Language Code Quality Analyzer as a Service")
inputs, preview = st.columns([2, 3], gap="large")
with inputs:
    st.subheader("Source")
    filename, source = source_input()
    if source:
        st.caption(f"{filename} · {len(source.splitlines()):,} lines")
    run = st.button("Analyze code", type="primary", disabled=not source.strip())
with preview:
    st.subheader("Source preview")
    if source.strip():
        st.code(source, language="python", line_numbers=True, height=280)
    else:
        st.info("Add Python code to preview it here.")

if run:
    st.session_state.pop("result", None)
    try:
        with st.spinner("Analyzing source…"):
            st.session_state.result = (filename, source, review(source))
    except (ValueError, RecursionError, OverflowError) as error:
        st.error(str(error) or "The source could not be analyzed.")

st.divider()
result = st.session_state.get("result")
if result is not None and result[:2] == (filename, source):
    show_report(*result)
elif not run:
    st.info("Choose an example, paste code or upload a file, then select Analyze code.")
