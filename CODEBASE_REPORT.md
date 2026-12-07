# codnex Source Code Report

## Project summary

codnex is a local, multi-language source-review application. Its core path accepts an individual source file, ZIP archive, or public GitHub repository; runs static checks on supported files; optionally applies a locally stored function-level defect classifier; saves the resulting report in SQLite; and displays or exports the report in a browser dashboard.

The project is intentionally an analyzer, not a build or execution sandbox: uploaded program files are parsed and inspected as source rather than run. The main implementation is in the FastAPI service and the analysis modules. User interfaces, model-training tools, release utilities, tests, and sample programs support that core.

## Most relevant files

| Priority | File | Role and how it works |
|---|---|---|
| Core | [service.py](service.py) | FastAPI application and analysis coordinator. It maps extensions to languages, accepts uploads and ZIP projects, enforces project/file limits, and calls the language-specific analysis and extraction code. It builds per-file and project reports, stores JSON report bodies in `reports.sqlite3`, and serves report retrieval, history, comparisons, HTML export, demo scans, workspace metadata, and public GitHub snapshot scans. A file-level failure is recorded as incomplete rather than preventing other project files from being reviewed. |
| Core | [engine.py](engine.py) | Python-review orchestrator. `review()` validates the requested mode and source-size limit, combines the compiler/AST findings from `analyzer.py` with selected Ruff checks, applies optional AST or bounded flow checks, and attaches function-quality metrics and growth estimates. It returns a `Review` containing findings, metrics, notices, and growth data. |
| Core | [analyzer.py](analyzer.py) | Python compiler baseline and small standalone analyzer. It compiles and parses source without importing it, and detects syntax errors, mutable default values, bare `except`, and identity comparisons against value literals. `engine.py` reuses its findings as the baseline for Python analysis. |
| Core | [complexity.py](complexity.py) | Conservative Python time and extra-space estimator. It walks function ASTs and handles a deliberately limited set of loops, comprehensions, collection operations, sorting, slicing, and simple halving loops. It produces symbolic Big-O labels and explanations; unresolved or unsupported constructs yield `Undetermined` rather than a guessed estimate. |
| Core | [native_analysis.py](native_analysis.py) | Tree-sitter-based checks and function extraction for Java, C, and C++. It reports parser errors and empty `if` statement bodies, and records function/method source ranges. It does not invoke compilers, preprocessors, or build systems. |
| Core | [function_extraction.py](function_extraction.py) | Shared Python and JavaScript function extraction. It preserves source and line ranges, reports explicit extraction states, and avoids offering functions from files with incomplete syntax to the classifier. |
| Core | [local_model.py](local_model.py) | Optional offline classifier loader and inference adapter. It lazily loads local tokenizer/model artifacts, batches extracted Python or JavaScript functions, and returns a label, confidence, and function range. Missing weights or inference errors are reported as AI status, separately from static findings. Predictions are function-level, not exact defect locations. |
| Core | [report_tools.py](report_tools.py) | Report utilities used by the API and dashboard: occurrence-aware grouping of added, resolved, and carried-over static findings, simple comparison results, and escaped standalone HTML export. |
| Main UI | [dashboard.html](dashboard.html) | Browser-based workspace served by `service.py` at `/`. Its HTML/CSS and inline JavaScript provide source selection, report overview, file/function inspection, scan history, comparison, evaluation, and downloads by calling the service API. |
| Alternate UI | [dashboard.py](dashboard.py) | Streamlit report workspace that talks to the FastAPI service. It provides Overview, Inspector, Comparison, and Evaluation views, including interactive charts and model evaluation visuals. |
| Alternate UI support | [workspace_charts.py](workspace_charts.py) | Plotly chart builders and formatting shared by `dashboard.py`, including finding counts, source-line maps, and visualization of supported growth expressions. |
| Python-only UI | [app.py](app.py) | Standalone Streamlit interface for reviewing one Python source file. It accepts pasted code, `.py` uploads, or built-in examples; presents findings, metrics, and growth estimates; and exports JSON/CSV. It calls `engine.review()` directly rather than using the saved multi-language report workflow. |

### End-to-end flow

1. [start.ps1](start.ps1) selects the CPU or GPU environment and starts/checks the local processes through [worker.py](worker.py).
2. The browser UI sends an upload, demo request, saved-report request, or repository request to [service.py](service.py).
3. `project_report()` expands a ZIP within the configured limits and sends each file to `analyze_file()`. Unsupported extensions are explicitly marked skipped.
4. Python files go through [engine.py](engine.py), which uses [analyzer.py](analyzer.py), Ruff, and [complexity.py](complexity.py). JavaScript uses Tree-sitter checks in the service; Java/C/C++ use [native_analysis.py](native_analysis.py).
5. [function_extraction.py](function_extraction.py) extracts supported functions. When local model artifacts are available, [local_model.py](local_model.py) adds function-level predictions; otherwise the static report remains available with a clear model status.
6. The service stores the report JSON in SQLite. The dashboard can retrieve it, show findings and coverage, compare it with another report, and export JSON or HTML.

## Supporting Python source files

These are part of the project, but are generally development, training, build, demonstration, or verification tools rather than the normal analysis path.

| File | Role and working |
|---|---|
| [worker.py](worker.py) | Project-local process entry point used by the Windows launcher. It selects API or Streamlit dashboard mode, sets the CPU/GPU model and port configuration, and starts the corresponding process. |
| [training_data.py](training_data.py) | Loads and validates labeled JSON/JSONL examples, restricts supported labels/languages and dataset provenance, and creates deterministic group-aware train/evaluation splits so related examples stay together. |
| [train_defect_classifier.py](train_defect_classifier.py) | Optional trainer for the local CodeBERTa-based classifier. It loads validated records, trains a classifier head (freezing the encoder by default), evaluates a grouped split, and writes model, tokenizer, metadata, and evaluation artifacts. |
| [evaluate_defect_classifier.py](evaluate_defect_classifier.py) | Loads a saved local classifier and evaluates it on the deterministic grouped split, writing confusion-matrix and per-label/per-language metrics. |
| [test_milestone.py](test_milestone.py) | Focused `unittest` coverage for mixed-project results, missing-model behavior, file upload/retrieval compatibility, and leakage-safe group splitting. |
| [evaluate.py](evaluate.py) | Runs hand-labeled snippets against the standalone Python analyzer in compile-only and AST-check modes, reporting precision, recall, and F1. |
| [benchmark.py](benchmark.py) | Exercises the full Python review pipeline with controlled snippets in `ruff`, `ast`, and `flow` modes; records expected-finding mismatches, basic quality scores, and median run time. |
| [verify_live.py](verify_live.py) | End-to-end checks against a running API; optionally drives Streamlit widgets. It verifies sample reports, findings, growth data, comparisons, exports, and supported language behavior. |
| [verify_browser.py](verify_browser.py) | Optional Playwright checks of the rendered browser UI using the installed Windows Edge channel. |
| [build_examples.py](build_examples.py) | Rebuilds the baseline and revised sample ZIPs from readable source files, applying the intended example fixes to create the revised set. |
| [build_release.py](build_release.py) | Creates the distributable ZIP from an explicit file list, packages model assets, verifies the archive from a fresh extraction, runs local inference, and runs the tests. |
| [demo.py](demo.py) | Tiny intentionally problematic Python example (mutable default, identity comparison, and bare exception); a demonstration input, not a production module. |

The non-Python [start.ps1](start.ps1) script wraps `worker.py`: it checks the requested ports, starts the API and Streamlit processes, polls their readiness endpoints, opens the browser dashboard, and can stop only the matching project workers.

## Sample source files

The `examples/course/` tree supplies inputs for demos and tests rather than code used by the service itself:

- Python: [clean/double.py](examples/course/clean/double.py) is a clean example; [quality/scores.py](examples/course/quality/scores.py) exercises Python quality and complexity reporting.
- JavaScript: [clean/label.js](examples/course/clean/label.js) and [quality/match.js](examples/course/quality/match.js) provide clean and quality-warning cases; [broken/incomplete.js](examples/course/broken/incomplete.js) tests incomplete syntax handling.
- Java: [clean/Clamp.java](examples/course/clean/Clamp.java) and [quality/Grades.java](examples/course/quality/Grades.java) provide clean and quality-warning cases.
- C: [clean/double.c](examples/course/clean/double.c) and [quality/score.c](examples/course/quality/score.c) provide clean and quality-warning cases.
- C++: [clean/square.cpp](examples/course/clean/square.cpp) and [quality/size.cpp](examples/course/quality/size.cpp) provide clean and quality-warning cases.
- [notes.txt](examples/course/notes.txt) is an unsupported-extension fixture and should be reported as skipped.

The `examples/*.zip` archives package these fixtures for the demo and live checks. `baseline.zip` and `revised.zip` enable finding comparisons; `mixed.zip` demonstrates mixed-language and partial-coverage behavior.

## Operational observations

- The normal application path is the FastAPI service plus the served browser dashboard. The Streamlit workspace is a separate API client, while `app.py` is a direct, Python-only reviewer.
- Static checks are language-specific and intentionally bounded; a file can be marked incomplete when parsing or an adapter fails. Coverage fields and notices are part of the report and should be considered when interpreting “no findings.”
- The optional classifier supports Python and JavaScript functions only. Its evaluation metadata distinguishes demonstration data from real data; the included starter dataset is explicitly demonstration data.
- The project also contains configuration, documentation, a research paper, sample data, SQLite state, virtual-environment files, and model artifacts. These are not application source modules and were not treated as source files in this module-by-module inventory.

