"""Exercise the running API and Streamlit widget workflow. Creates local demo reports."""
import argparse
from pathlib import Path
import os
import requests


def verify(api, device, widgets):
    def get(path):
        response = requests.get(api + path, timeout=30)
        response.raise_for_status()
        return response

    def upload(name, content):
        response = requests.post(api + "/reports", files={"file": (name, content)}, timeout=150)
        assert response.status_code == 201, response.text
        return response.json()

    baseline = upload("baseline.zip", Path("examples/baseline.zip").read_bytes())
    revised = upload("revised.zip", Path("examples/revised.zip").read_bytes())
    assert get("/reports/" + baseline["id"]).json() == baseline
    assert revised["id"] in {r["id"] for r in get("/reports").json()}
    for row in baseline["files"]:
        path = row["file"]
        if path.startswith("quality/"):
            assert row["status"] == "Analyzed" and row["findings"], path
            for item in row["findings"]:
                assert 0 < item["line"] <= len(row["source"].splitlines()) and item["fix"] and item["evidence"]
        elif path.startswith("clean/"):
            assert row["status"] == "Analyzed" and not row["findings"], path
        elif path.startswith("broken/"):
            assert row["status"] == "Incomplete"
        else:
            assert row["status"] == "Skipped"
        if row["status"] == "Analyzed":
            assert row["functions"], path
            if row["language"] in {"Python", "JavaScript"}:
                assert row["ai"]["device"] == device and row["model_predictions"], row["ai"]
            else:
                assert row["ai"]["status"] == "unsupported"
        if path == "quality/scores.py":
            assert row["growth"][0]["Time"] == "O(n_scores)"
    assert len(baseline["files"]) == 12
    assert baseline["model_evaluation"]["evaluation_kind"] == "demonstration"
    changes = get(f"/compare/{baseline['id']}/{revised['id']}").json()
    assert len(changes["added"]) == 1 and len(changes["resolved"]) == 4, changes
    html = get(f"/reports/{baseline['id']}/html").text
    assert "quality/Grades.java" in html and "Java-EMPTY-IF" in html
    assert upload("one.cpp", b"int ok() { return 1; }")["files"][0]["status"] == "Analyzed"
    if widgets:
        from streamlit.testing.v1 import AppTest
        os.environ["QUALITY_API"] = api
        at = AppTest.from_file("dashboard.py", default_timeout=120).run()
        at.file_uploader[0].upload("baseline.zip", Path("examples/baseline.zip").read_bytes()).run()
        next(b for b in at.button if b.label == "Analyze project").click().run()
        next(b for b in at.button if b.label == "Inspect findings").click().run()
        assert not at.exception, at.exception
        picker = next(s for s in at.selectbox if s.label == "Choose file")
        picker.select_index(picker.options.index("quality/scores.py")).run()
        assert not at.exception and any("unused" in s.value.lower() for s in at.markdown)
        next(r for r in at.radio if r.label == "Report source").set_value("Report History").run()
        at.text_input[0].set_value(revised["id"]).run()
        next(b for b in at.button if b.label == "Open report").click().run()
        at.radio(key="page").set_value("Comparison").run()
        next(s for s in at.selectbox if s.label == "Earlier report").set_value(baseline["id"]).run()
        next(b for b in at.button if b.label == "Compare static findings").click().run()
        for change, count in [("Added",1), ("Resolved",4), ("Carried over",2)]:
            next(r for r in at.radio if r.label=="Show findings").set_value(change).run()
            assert not at.exception and len(at.dataframe[0].value)==count
        at.radio(key="page").set_value("Evaluation").run()
        assert not at.exception and len(at.get("plotly_chart"))==2
        clean = upload("clean.py", b"def square(x):\n    return x*x\n")
        at.text_input[0].set_value(clean["id"]).run()
        next(b for b in at.button if b.label=="Open report").click().run()
        assert not at.exception and any("No static findings" in h.value for h in at.subheader)
        # Older report schema, using the real analyzed file and no evaluation snapshot.
        at.session_state["report"] = {"id":"legacy", "files":clean["files"]}
        at.radio(key="page").set_value("Evaluation").run()
        assert not at.exception and any("unavailable" in msg.value for msg in at.info)
    print(device, "verified", baseline["id"], revised["id"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--gpu", action="store_true")
    parser.add_argument("--widgets", action="store_true")
    args = parser.parse_args()
    verify("http://127.0.0.1:" + ("8001" if args.gpu else "8000"), "cuda:0" if args.gpu else "cpu", args.widgets)
