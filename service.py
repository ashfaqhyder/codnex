"""Local multi-language review service. Uploaded sources are data only."""
import io
import json
import sqlite3
import tokenize
import uuid
import zipfile
from contextlib import closing
from dataclasses import asdict
from pathlib import Path

import tree_sitter_javascript
from fastapi import FastAPI, HTTPException, UploadFile
from tree_sitter import Language, Parser

from engine import MAX_BYTES, review
from function_extraction import extract_javascript_functions, extract_python_functions
from local_model import model_evaluation, predict_functions
from native_analysis import GRAMMARS, analyze as native_analysis
from report_tools import compare_reports, comparison_groups, render_html
from fastapi.responses import FileResponse
from pydantic import BaseModel
from urllib.parse import quote
import os
import re
import requests
from local_model import model_directory
from fastapi.responses import HTMLResponse
from datetime import datetime, timezone

app = FastAPI(title="codnex", description="Multi-Language Code Quality Analyzer as a Service")
JS = Language(tree_sitter_javascript.language())
LANGUAGES = {".py": "Python", ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript"}
LIMIT = 20_000_000
LANGUAGES.update({".java": "Java", ".c": "C", ".h": "C", ".cc": "C++", ".cpp": "C++", ".cxx": "C++", ".hpp": "C++"})
DB = Path(__file__).with_name("reports.sqlite3")


class UploadLimit:
    """Bound the entire multipart request before FastAPI spools uploaded parts."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            return await self.app(scope, receive, send)
        body = bytearray()
        while True:
            part = await receive()
            if part["type"] == "http.disconnect":
                return
            chunk = part.get("body", b"")
            if len(body) + len(chunk) > LIMIT + 65536:
                from fastapi.responses import PlainTextResponse
                return await PlainTextResponse("Multipart upload too large.", status_code=413)(scope, receive, send)
            body.extend(chunk)
            if not part.get("more_body"):
                break
        delivered = False

        async def replay():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}
        await self.app(scope, replay, send)


app.add_middleware(UploadLimit)


def javascript(source):
    root = Parser(JS).parse(source.encode()).root_node
    findings = []
    stack = [root]
    while stack:
        node = stack.pop()
        if node.is_error or node.is_missing:
            rule, category, message, fix = "JS-SYN", "Syntax error", "Incomplete or invalid syntax.", "Check the indicated statement."
        elif node.type in ("==", "!="):
            rule, category, message, fix = "JS-EQ", "Quality warning", "Equality allows type coercion.", "Check whether strict equality is intended."
        elif node.type == "debugger_statement":
            rule, category, message, fix = "JS-DBG", "Quality warning", "Debugger statement in source.", "Remove the statement before release."
        else:
            stack.extend(reversed(node.children))
            continue
        findings.append(dict(line=node.start_point.row + 1, rule=rule, category=category,
                             message=message, fix=fix, evidence=node.text[:160].decode(errors="replace"),
                             origin="JavaScript parser"))
    return dict(findings=findings, metrics=[], growth=[], notices=[]), root.has_error, root


def _model_not_run(message, status="not_run"):
    return [], {"status": status, "inference_ran": False, "message": message}


def analyze_file(name, data):
    language = LANGUAGES.get(Path(name).suffix.lower(), "Unsupported")
    row = dict(file=name, language=language, status="Skipped", findings=[], metrics=[], growth=[],
               source="", notices=[], coverage=[], functions=[], model_predictions=[],
               function_coverage={"status": "not_run", "message": "Analysis did not start."},
               ai={"status": "not_run", "inference_ran": False, "message": "Analysis did not start."})
    if language == "Unsupported":
        row["notices"] = ["No analyzer registered for this extension."]
        row["function_coverage"] = {"status": "unsupported", "message": "No function extractor registered for this extension."}
        row["ai"] = {"status": "unsupported", "inference_ran": False,
                     "message": "Local model supports Python and JavaScript functions only."}
        return row
    try:
        if data is None or len(data) > MAX_BYTES:
            raise ValueError("File exceeds 250 KB.")
        codec = tokenize.detect_encoding(io.BytesIO(data).readline)[0] if language == "Python" else "utf-8-sig"
        source = data.decode(codec)
        row["source"] = source
        if language == "Python":
            result = asdict(review(source))
            partial = bool(result["notices"] or any(f["rule"] == "SYN" for f in result["findings"]))
            row["coverage"] = ["Compilation, Ruff and AST checks", "Function metrics and Big-O estimates for supported patterns"]
            extraction = extract_python_functions(name, source)
        elif language in GRAMMARS:
            result, partial, extraction = native_analysis(language, name, source)
            row["coverage"] = ["Tree-sitter syntax and empty if-body checks", "Function ranges", "Big-O unavailable"]
        else:
            result, partial, root = javascript(source)
            row["coverage"] = ["Syntax, loose equality and debugger statements", "JavaScript Big-O estimates unavailable"]
            extraction = extract_javascript_functions(name, source, root)
        row.update(result, status="Incomplete" if partial else "Analyzed")
        row["functions"] = extraction["functions"]
        row["function_coverage"] = {key: value for key, value in extraction.items() if key != "functions"}
        if language in GRAMMARS:
            row["model_predictions"], row["ai"] = _model_not_run("Classifier covers Python and JavaScript.", "unsupported")
        elif extraction["status"] == "complete":
            row["model_predictions"], row["ai"] = predict_functions(extraction["functions"])
        else:
            row["model_predictions"], row["ai"] = _model_not_run(extraction["message"])
    except Exception as exc:  # A single adapter failure must stay local to this file.
        row.update(status="Incomplete", notices=[str(exc)],
                   function_coverage={"status": "error", "message": "Function extraction did not complete."},
                   ai={"status": "not_run", "inference_ran": False, "message": "Static analysis did not complete."})
    return row


def project_report(name, data, *, strip_archive_root=False):
    if not name.lower().endswith(".zip"):
        return [analyze_file(name, data)]
    rows = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = [item for item in archive.infolist() if not item.is_dir()]
        if not entries or len(entries) > 100:
            raise ValueError("A project must contain 1–100 files.")
        if sum(i.file_size for i in entries) > LIMIT:
            raise ValueError("Expanded project exceeds 20 MB.")
        for entry in entries:
            filename = entry.filename.split("/", 1)[-1] if strip_archive_root else entry.filename
            try:
                payload = None
                if entry.file_size <= MAX_BYTES and Path(entry.filename).suffix.lower() in LANGUAGES:
                    with archive.open(entry) as stream:
                        payload = stream.read(MAX_BYTES + 1)
                rows.append(analyze_file(filename, payload))
            except Exception as exc:  # Unsupported compression and corrupt members stay per-file failures.
                row = analyze_file(filename, None)
                row.update(status="Incomplete", notices=[str(exc)])
                rows.append(row)
    return rows


def database():
    connection = sqlite3.connect(DB)
    connection.execute("CREATE TABLE IF NOT EXISTS reports (id TEXT PRIMARY KEY, body TEXT NOT NULL)")
    return connection


@app.post("/reports", status_code=201)
def create_report(file: UploadFile):
    data = file.file.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise HTTPException(413, "Upload exceeds 20 MB.")
    return save_report(file.filename or "source", data)


def save_report(name, data, commit=None, *, repository_snapshot=False):
    try:
        files = project_report("snapshot.zip" if repository_snapshot else name, data,
                               strip_archive_root=repository_snapshot)
    except (ValueError, zipfile.BadZipFile) as exc:
        raise HTTPException(422, str(exc)) from exc
    report = dict(id=uuid.uuid4().hex, files=files, project=name, created_at=datetime.now(timezone.utc).isoformat())
    if commit:
        report["commit"] = commit
    evaluation = model_evaluation()
    if evaluation is not None:
        report["model_evaluation"] = evaluation
    with closing(database()) as connection:
        connection.execute("INSERT INTO reports VALUES (?, ?)", (report["id"], json.dumps(report)))
        connection.commit()
    return report


@app.get("/reports/{report_id}")
def get_report(report_id: str):
    with closing(database()) as connection:
        row = connection.execute("SELECT body FROM reports WHERE id=?", (report_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Report not found.")
    return json.loads(row[0])


@app.get("/reports")
def history():
    with closing(database()) as connection:
        rows = connection.execute("SELECT id,json_extract(body,'$.project'),json_extract(body,'$.created_at') FROM reports ORDER BY rowid DESC LIMIT 200")
        return [dict(id=i, project=p or "Archived report", created_at=t) for i,p,t in rows]


@app.get("/compare/{before}/{after}")
def comparison(before: str, after: str):
    return compare_reports(get_report(before), get_report(after))


@app.get("/reports/{report_id}/html", response_class=HTMLResponse)
def html_report(report_id: str):
    return render_html(get_report(report_id))


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(Path(__file__).with_name("dashboard.html"), media_type="text/html")


@app.get("/workspace-info")
def workspace_info():
    try:
        metadata = json.loads((model_directory() / "metadata.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        metadata = {}
    return dict(languages=sorted(set(LANGUAGES.values())), model_languages=metadata.get("languages", []),
                device=os.getenv("QUALITY_DEVICE", "automatic"))


@app.post("/reports/demo", status_code=201)
def demo(revision: str = "baseline"):
    if revision not in {"baseline", "revised"}:
        raise HTTPException(404, "Unknown sample revision.")
    name = revision + ".zip"
    return save_report(name, (Path(__file__).with_name("examples") / name).read_bytes())


@app.get("/reports/{report_id}/changes/{earlier}")
def changes(report_id: str, earlier: str):
    return comparison_groups(get_report(earlier), get_report(report_id))


class Repository(BaseModel):
    repository: str
    ref: str = ""


def github_download(url, limit):
    from time import monotonic
    deadline = monotonic() + 25
    try:
        with requests.get(url, stream=True, allow_redirects=False, timeout=(5,10),
                          headers={"User-Agent": "codnex"}) as response:
            if response.status_code != 200:
                raise HTTPException(response.status_code if response.status_code in {404, 429} or
                                    (response.status_code == 403 and response.headers.get("X-RateLimit-Remaining") == "0") else 502,
                                    f"GitHub returned HTTP {response.status_code}.")
            content = bytearray()
            for chunk in response.iter_content(32768):
                if monotonic() > deadline:
                    raise HTTPException(504, "GitHub download timed out.")
                if len(content) + len(chunk) > limit:
                    raise HTTPException(413, "GitHub download exceeds the scan limit.")
                content.extend(chunk)
            return bytes(content)
    except requests.RequestException as exc:
        raise HTTPException(502, "Could not download the public GitHub snapshot.") from exc


@app.post("/reports/github", status_code=201)
def scan_repository(request: Repository):
    repo = request.repository.strip().removeprefix("https://github.com/").rstrip("/").removesuffix(".git")
    ref = request.ref.strip() or "HEAD"
    if not re.fullmatch(r"[A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100}", repo) or repo.split("/")[1] in {".",".."}:
        raise HTTPException(422, "Enter a public GitHub owner/repository.")
    if not re.fullmatch(r"[A-Za-z0-9_./-]{1,200}", ref) or any(p in {"",".",".."} for p in ref.split("/")):
        raise HTTPException(422, "Enter a valid branch, tag or commit.")
    try:
        metadata = github_download(f"https://api.github.com/repos/{repo}/commits/{quote(ref, safe='')}", 1_000_000)
    except HTTPException as exc:
        if exc.status_code not in {403, 429, 502, 504}:
            raise
        # The archive endpoint can resolve a revision independently of the GitHub REST quota.
        snapshot = github_download(f"https://codeload.github.com/{repo}/zip/{quote(ref, safe='')}", LIMIT)
        return save_report(repo, snapshot, repository_snapshot=True)
    try:
        commit = json.loads(metadata)["sha"]
        if not re.fullmatch(r"[a-f0-9]{40}", commit):
            raise ValueError("Invalid commit")
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(502, "GitHub returned invalid revision metadata.") from exc
    return save_report(repo, github_download(f"https://codeload.github.com/{repo}/zip/{commit}", LIMIT),
                       commit, repository_snapshot=True)
