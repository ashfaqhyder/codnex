# codnex

Multi-Language Code Quality Analyzer as a Service

A Windows localhost application for reviewing a source file or mixed-language ZIP. The dashboard sends source to FastAPI, which selects a parser by extension, runs static checks, and classifies supported functions with a local CodeBERTa encoder. SQLite stores the resulting JSON, including source text, beside the API. Open this application on a trusted single-user workstation.

## Everyday startup

For a Git checkout, install Git LFS and run `git lfs install` and `git lfs pull` before launching. Both supplied checkpoints use Git LFS for trained model weights. The tokenizer, metadata and evaluation files travel with each checkpoint. Use a remote with Git LFS enabled.

Open PowerShell in the project folder and run **`.\start.ps1`**. The launcher opens the FastAPI-served dashboard at http://127.0.0.1:8000/. GPU mode uses **`.\start.ps1 -Gpu`** and port 8001. Use `.\start.ps1 -Stop` or `.\start.ps1 -Gpu -Stop` to stop the corresponding project processes. After upgrading a running copy, stop and relaunch it to load the new routes. The original Streamlit view remains available via `python -m streamlit run dashboard.py` in the project environment.

## First-time setup after extraction

Extract the ZIP fully into its own folder. In PowerShell there, using 64-bit Python 3.12, run:

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-training.txt
.\start.ps1
~~~

The archive includes the fitted classifier, encoder and tokenizer. Training is optional. Installing only requirements.txt enables static analysis with an explicit AI status. For CUDA installation, hardware verification and training, see [SERVICE.md](SERVICE.md). The GPU launcher selects the verified GPU artifact when present and otherwise loads the bundled portable weights onto CUDA.

## Coverage

| Language and extensions | Static checks | Function review | Time and extra space | Local classifier |
|---|---|---|---|---|
| Python (.py) | Compiler, selected Ruff rules, AST patterns, bounded value tracking | Named and async functions, cyclomatic complexity, nesting, length | Supported loops, comprehensions, built-ins and simple halving loops | Yes |
| JavaScript (.js, .mjs, .cjs) | Tree-sitter syntax, loose equality, debugger statements | Declarations, methods, function expressions and arrows | Unavailable | Yes |
| Java (.java) | Tree-sitter syntax, if statements with a semicolon for the branch body | Methods and constructors | Unavailable | Outside training coverage |
| C (.c, .h) | Tree-sitter syntax, same empty-branch rule | Function definitions | Unavailable | Outside training coverage |
| C++ (.cc, .cpp, .cxx, .hpp) | Tree-sitter syntax, same empty-branch rule | Function definitions | Unavailable | Outside training coverage |

The native parsers inspect source without expanding macros or resolving symbols. Headers ending in .h use C grammar. Unsupported extensions appear as skipped. Invalid syntax or an interrupted check can produce incomplete coverage. File size is capped at 250,000 bytes, project payload and expanded data at 20,000,000 bytes, and project files at 100. Uploaded programs and build scripts are never run.

Python Big-O estimates assume built-in types and constant-cost scalar operations. A term such as n_scores is the length of scores. Extra space includes allocated output. Unresolved calls and recursion can yield Undetermined. The chart illustrates mathematical growth as input size increases. Classifier predictions cover a whole function. The model's four labels and its evaluation metrics describe the grouped demonstration dataset.

## College demo (about three minutes)

The animated dashboard accepts files, ZIPs, saved scans, and public GitHub repositories. GitHub revisions resolve to a commit before download. The same project limits apply to snapshots.

1. Upload examples/baseline.zip and click **Analyze project**. Expect ten analyzed files, one broken JavaScript file and one skipped text file.
2. Click the **quality/scores.py** bar on Overview. In Inspector, click a marker on the source-line map or choose a finding. The source window marks its original line. Select the function to review normalized theoretical growth and its local model prediction.
3. Open **Evaluation** for the held-out confusion matrix and per-language macro metrics (16 demonstration examples). JSON and standalone HTML exports are available on Overview.
4. Upload examples/revised.zip. Open **Comparison**, select the baseline as the earlier report and click **Compare static findings**. Select a bar to inspect one added, four resolved or two carried-over findings. Matching uses file, rule, message, evidence and occurrence counts. Review file coverage when interpreting differences.

## API and verification

~~~powershell
$api = 'http://127.0.0.1:8000'
$r = curl.exe -s -F "file=@examples/baseline.zip" "$api/reports" | ConvertFrom-Json
Invoke-RestMethod "$api/reports/$($r.id)"
Invoke-RestMethod "$api/reports"
curl.exe "$api/reports/$($r.id)/html" -o report.html
~~~

Use GET /compare/{before}/{after} for static finding changes and /docs for the interactive schema. History lists the latest 200 reports. Older reports remain retrievable by ID. Run the following with the application running:

~~~powershell
.\.venv\Scripts\python.exe -m unittest discover -v
.\.venv\Scripts\python.exe verify_live.py --widgets
.\.venv-gpu\Scripts\python.exe verify_live.py --gpu
~~~

The release builder produces **dist/codnex.zip** and tests local inference from a fresh extraction. The supplied model has a 16-example demonstration evaluation. The recorded GPU training run completed eight optimizer steps on the RTX 3050 Ti. The original single-file Python dashboard remains available via streamlit run app.py.

The redesign was checked in Edge at 1366×820 and 390×844. Browser checks covered bar-to-file navigation, source-line marker selection, comparison filters and the evaluation heatmap. The optional verify_browser.py script uses Playwright with the installed Edge browser. The Streamlit tests also exercise clean and partial reports, report reopening and missing evaluation data.
