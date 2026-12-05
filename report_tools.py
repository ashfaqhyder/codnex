"""Offline report export and duplicate-aware comparison of static findings."""
from collections import defaultdict
from html import escape


def comparison_groups(before, after):
    def indexed(report):
        result = defaultdict(list)
        for row in report["files"]:
            for f in row["findings"]:
                key = (row["file"], f["rule"], f["message"], f.get("evidence", ""))
                result[key].append(dict(file=row["file"], **f))
        return result
    old, new = indexed(before), indexed(after)
    def excess(left, right):
        return [item for key, items in left.items() for item in items[len(right.get(key, [])):]]
    return {"Added": excess(new, old), "Resolved": excess(old, new),
            "Carried over": [item for key, items in new.items() for item in items[:len(old.get(key, []))]]}


def compare_reports(before, after):
    groups = comparison_groups(before, after)
    return {"added": groups["Added"], "resolved": groups["Resolved"]}


def render_html(report):
    def e(value):
        return escape(str(value))
    parts = ['<!doctype html><html lang="en"><meta charset="utf-8"><title>codnex · Project report</title>',
             '<style>body{max-width:58rem;margin:3rem auto;font:16px/1.5 system-ui;color:#193044}section{border-top:2px solid #168477}pre{white-space:pre-wrap;background:#eef3f4;padding:1rem}</style>',
             f'<h1>codnex</h1><p>Multi-Language Code Quality Analyzer as a Service</p><h2>{e(report.get("project","Project"))}</h2><p>{e(report["id"])}</p>']
    for r in report["files"]:
        parts.append(f'<section><h2>{e(r["file"])}</h2><p>{e(r["language"])} · {e(r["status"])}</p><p>{e(" · ".join(r["coverage"] + r["notices"]))}</p><h3>Static findings ({len(r["findings"])})</h3>')
        for f in r["findings"]:
            parts.append(f'<p>Line {e(f["line"])} · {e(f["rule"])} · {e(f["message"])}<br>{e(f["evidence"])}<br>{e(f["fix"])}</p>')
        parts.append(f'<h3>Local classifier</h3><p>{e(r.get("ai", {}).get("message", "Status unavailable"))}</p>')
        for p in r.get("model_predictions", []):
            parts.append(f'<p>{e(p["function_name"])} (lines {e(p["start_line"])}–{e(p["end_line"])}) · {e(p["label"])} · {e(p["model"])} · {e(r["ai"].get("dataset_kind", "unknown provenance"))}</p>')
        for g in r["growth"]:
            parts.append(f'<p>{e(g["Function"])} · time {e(g["Time"])} · extra space {e(g["Extra space"])} · {e(g["Explanation"])}</p>')
        parts.append(f'<details><summary>Source</summary><pre>{e(r["source"])}</pre></details></section>')
    return "".join(parts) + "</html>"
