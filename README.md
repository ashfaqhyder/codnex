<div align="center">

# codnex

**Multi-Language Code Quality Analyzer as a Service**

<img src="https://readme-typing-svg.demolab.com?font=Fira+Code&amp;size=19&amp;duration=2600&amp;pause=1100&amp;color=C09FFF&amp;center=true&amp;vCenter=true&amp;width=600&amp;lines=Scan+a+mixed-language+project.;Trace+a+finding+to+its+source.;See+what+changed+after+a+fix." alt="Scan a project, inspect the source, and compare revisions." width="600">

![Python 3.12](https://img.shields.io/badge/Python-3.12-7357A8?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/API-FastAPI-236D68?style=flat-square&logo=fastapi&logoColor=white)
![SQLite](https://img.shields.io/badge/History-SQLite-395577?style=flat-square&logo=sqlite&logoColor=white)
![Local inference](https://img.shields.io/badge/CodeBERTa-CPU_%2F_CUDA-815244?style=flat-square&logo=pytorch&logoColor=white)

[Quick start](#quick-start) · [Three-minute demo](#three-minute-demo) · [Language coverage](#language-coverage) · [Local model](#local-model) · [API](#api)

</div>

Codnex reviews a source file, project ZIP, or public GitHub repository on your Windows workstation. Open a finding to see the original line, select a Python function to inspect its estimated time and space complexity, or compare two saved scans to see what changed. The analyzer reads submitted source without executing programs or build scripts.

## Three-minute demo

**Six findings become three. How many disappeared?** In the bundled demo, four findings disappear, one new finding appears, and two carry over. You can trace each change back to the code.

1. **Scan the baseline.** Open the baseline sample or upload [baseline.zip](examples/baseline.zip). The overview shows 12 files: ten analyzed, one incomplete JavaScript file, and one skipped text file.
2. **Follow the evidence.** Select the `quality/scores.py` bar and open its unused-import finding. The inspector highlights the source line. Select `total` to review its complexity estimate and function-level model prediction.
3. **Check the model.** Open **Evaluation** to explore the confusion matrix and per-language metrics for the 16 held-out demonstration functions.
4. **Compare revisions.** Upload [revised.zip](examples/revised.zip), choose the baseline as the earlier scan, and select **Compare static findings**. Open **Added** to inspect the issue you would miss by looking only at the totals.

| Added | Resolved | Carried over |
|:---:|:---:|:---:|
| **1** | **4** | **2** |

Comparison matches file path, rule, message, evidence, and occurrence count. A finding can move to another line and still match. Check both scans’ coverage before treating a disappeared finding as a confirmed fix.

## Quick start

Use **Windows PowerShell** and **64-bit Python 3.12**. For a Git checkout, install Git LFS, then run:

~~~powershell
git lfs install
git clone https://github.com/ashfaqhyder/codnex.git
cd codnex
git lfs pull
~~~

If you downloaded the release ZIP, extract it fully and open PowerShell in the extracted project folder. The archive includes the encoder, classifier, and tokenizer.

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-training.txt
.\start.ps1
~~~

Open the [local dashboard](http://127.0.0.1:8000/) or [interactive API docs](http://127.0.0.1:8000/docs). For static analysis alone, install `requirements.txt`. The report indicates when local AI is unavailable.

| Mode | Start | Stop | Port |
|---|---|---|---|
| CPU | `.\start.ps1` | `.\start.ps1 -Stop` | 8000 |
| GPU | `.\start.ps1 -Gpu` | `.\start.ps1 -Gpu -Stop` | 8001 |

Set up the CUDA environment before using GPU mode. The launcher selects the verified GPU checkpoint when available and can load the portable weights onto CUDA. Restart after upgrading the backend. [GPU setup and training guide](SERVICE.md)

## Language coverage

| Language | Static checks | Function review | Time and extra space | Local ML |
|---|---|---|---|---|
| Python · `.py` | Compiler, selected Ruff rules, AST patterns, bounded value tracking | Named and async functions, cyclomatic complexity, nesting, length | Supported Python patterns | Yes |
| JavaScript · `.js`, `.mjs`, `.cjs` | Tree-sitter syntax, loose equality, debugger statements | Declarations, methods, function expressions, arrows | — | Yes |
| Java · `.java` | Syntax and empty conditional bodies such as `if (ready);` | Methods and constructors | — | — |
| C · `.c`, `.h` | Syntax and empty conditional bodies | Function definitions | — | — |
| C++ · `.cc`, `.cpp`, `.cxx`, `.hpp` | Syntax and empty conditional bodies | Function definitions | — | — |

**Reading a complexity estimate.** For `sum(scores)`, Codnex can report linear time and constant extra space under bounded-cost scalar operations. The input size is the number of scores. Building a new output list counts toward extra space. Supported patterns include loops, comprehensions, selected built-ins, and simple halving loops. Unresolved calls or recursion can yield **Undetermined**. Growth plots illustrate theoretical scaling.

<details>
<summary><strong>Scan limits, coverage, and local storage</strong></summary>

- Up to 100 project files, 250,000 bytes per source file, and 20,000,000 bytes each for the project payload and expanded data.
- Unsupported extensions appear as **Skipped**. Invalid syntax or interrupted analysis can produce **Incomplete** coverage.
- Native parsers use the C grammar for `.h` files. Macro expansion and cross-file symbol resolution are outside their scope.
- FastAPI serves the browser dashboard and JSON API. SQLite stores reports locally, including source text. The application is designed for a trusted, single-user workstation.
- Public GitHub inputs require network access. Local file review and inference can run offline once dependencies and model artifacts are installed.

</details>

## Local model

Codnex uses a frozen **CodeBERTa-small-v1** encoder and a trained four-class head for Python and JavaScript. Each prediction applies to a whole function. Static findings supply line-specific evidence.

| Input | Output labels |
|---|---|
| Function source, up to 128 tokens | No labeled defect · off-by-one boundary · reversed condition · premature return |

**Evaluation scope.** The demonstration dataset contains 32 functions split into 16 training and 16 held-out examples, keeping related variants together. The CPU checkpoint classified 6/16 correctly and the GPU checkpoint classified 7/16 correctly. The majority-class baseline was 10/16. The RTX 3050 Ti run verified eight optimizer steps on CUDA. Use these results to inspect the pipeline and its limitations. [Dataset](data/starter_defects.json) · [CPU evaluation](models/defect_classifier/evaluation.json) · [GPU evaluation](models/defect_classifier_gpu_smoke/evaluation.json)

## API

With the CPU service running, submit the baseline, retrieve the report, and export a standalone HTML copy:

~~~powershell
$api = 'http://127.0.0.1:8000'
$r = curl.exe -s -F "file=@examples/baseline.zip" "$api/reports" | ConvertFrom-Json
Invoke-RestMethod "$api/reports/$($r.id)"
Invoke-RestMethod "$api/reports"
curl.exe "$api/reports/$($r.id)/html" -o report.html
~~~

Use `GET /compare/{before}/{after}` for revision differences. History lists the latest 200 reports. Older reports remain available by ID.

## Verification

~~~powershell
.\.venv\Scripts\python.exe -m unittest discover -v
.\.venv\Scripts\python.exe verify_live.py --widgets
.\.venv-gpu\Scripts\python.exe verify_live.py --gpu
~~~

Run each live check with its corresponding service running. The optional `verify_browser.py` uses Playwright and Edge. Recorded desktop and mobile checks at 1366×820 and 390×844 covered chart navigation, source markers, comparison filters, and the evaluation heatmap. Streamlit tests cover clean and partial reports, history, and missing evaluation data.

<details>
<summary><strong>Release packaging and earlier interfaces</strong></summary>

The release builder creates `dist/codnex.zip` and checks offline inference from a fresh extraction. Git LFS stores the two checkpoints’ large weight files. Tokenizers, metadata, and evaluation files accompany each checkpoint.

The main dashboard is served by FastAPI. To open the earlier Streamlit workspace from the project environment, run `python -m streamlit run dashboard.py`. The original single-file Python view is available with `python -m streamlit run app.py`.

</details>
