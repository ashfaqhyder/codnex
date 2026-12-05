# codnex

Multi-Language Code Quality Analyzer as a Service

This is a localhost-only Python service and Streamlit report workspace. Uploaded source is parsed and inspected without being executed. Static analysis is always available from `requirements.txt`; the optional local defect classifier is isolated in `requirements-training.txt` and never calls a hosted AI API during analysis.

## Setup

Open PowerShell in this folder. The commands below use `python` because it is available on standard Windows PATH; replace it with `py -3.12` if that is how Python 3.12 is installed on your laptop.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Check CUDA before local training

The normal API and dashboard do not need PyTorch. Install the optional training stack only when preparing the local classifier.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-training.txt
.\.venv\Scripts\python.exe -c "import torch; print({'torch': torch.__version__, 'cuda_available': torch.cuda.is_available(), 'cuda_version': torch.version.cuda, 'device': torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU'})"
```

The existing `.venv` is intentionally the CPU environment. Do not replace its wheel if you want to preserve the CPU-trained model workflow. Create the isolated `.venv-gpu` environment below for CUDA verification and GPU training.

## Verified GPU environment (Windows)

Verification on 3 December 2026 used Python 3.12.10, an **NVIDIA GeForce RTX 3050 Ti Laptop GPU**, NVIDIA driver **617.42**, and CUDA UMD **13.4**. At the baseline check, `nvidia-smi` reported 4,096 MiB total VRAM with 3,882 MiB available. No NVIDIA driver change was needed.

The CUDA 13.4 candidate is valid: PyTorch publishes the CPython 3.12 / Windows x64 `torch-2.15.0+cu134` wheel. Create the isolated environment and install it as follows:

```powershell
python -m venv .venv-gpu
.\.venv-gpu\Scripts\python.exe -m pip install -r requirements.txt
.\.venv-gpu\Scripts\python.exe -m pip install -r requirements-training.txt
.\.venv-gpu\Scripts\python.exe -m pip install --upgrade --force-reinstall "torch==2.15.0+cu134" --index-url https://download.pytorch.org/whl/cu134
```

Verify the installed build and a real CUDA operation before training:

```powershell
.\.venv-gpu\Scripts\python.exe -c "import torch; d=torch.device('cuda:0'); x=torch.arange(1024, device=d, dtype=torch.float32); print({'torch': torch.__version__, 'torch_cuda': torch.version.cuda, 'gpu': torch.cuda.get_device_name(0), 'tensor_device': str(x.device), 'sum_of_squares': x.square().sum().item()})"
```

For the verified RTX 3050 Ti configuration, that command reported `torch 2.15.0+cu134`, CUDA `13.4`, and `cuda:0`. An RTX 3050 Ti with 4 GB VRAM should begin with the frozen encoder, 128 tokens, and batch size 2.

## Prepare labelled data

`data\starter_defects.json` is a small, explicitly **demonstration** dataset. Each record has `id`, `group_id`, `language`, `label`, `source`, and `intended_behavior`. Supported labels are `no_labeled_defect`, `off_by_one_boundary`, `reversed_condition`, and `premature_return`. Related buggy/corrected examples use one `group_id` and are always kept in one split.

```powershell
Copy-Item .\data\starter_defects.json .\data\my_defects.json
.\.venv\Scripts\python.exe -c "from training_data import load_examples; rows=load_examples('data/my_defects.json'); print('Validated', len(rows), 'examples; labels=', sorted({r['label'] for r in rows}))"
```

Use `dataset_kind: "real"` in every record of a separately collected, representative dataset before producing an evaluation that the dashboard will show as real. Demonstration/smoke metrics are deliberately not presented as real-world accuracy.

## Train and evaluate locally

The first run downloads the compact `huggingface/CodeBERTa-small-v1` checkpoint and saves a fully local copy under `models\defect_classifier` along with the tokenizer, classifier, label mapping, metadata, and evaluation JSON. Subsequent API inference loads only those local artifacts.

After the first checkpoint download, add `--local-files-only` to a training command to force an offline/cache-only rerun.

CPU smoke test (one epoch; diagnostic only, not an accuracy claim):

```powershell
.\.venv\Scripts\python.exe .\train_defect_classifier.py --data .\data\starter_defects.json --output .\models\defect_classifier --cpu --epochs 1 --max-tokens 128 --batch-size 2 --eval-fraction 0.5
.\.venv\Scripts\python.exe .\evaluate_defect_classifier.py --data .\data\starter_defects.json --model .\models\defect_classifier --cpu --eval-fraction 0.5
```

Verified GPU smoke run (one epoch, frozen encoder, 128 tokens, batch size 2). `--require-cuda` makes the command fail rather than silently use CPU. It writes a new model and does not alter `models\defect_classifier`:

```powershell
.\.venv-gpu\Scripts\python.exe .\train_defect_classifier.py --data .\data\starter_defects.json --output .\models\defect_classifier_gpu_smoke --epochs 1 --max-tokens 128 --batch-size 2 --eval-fraction 0.5 --local-files-only --require-cuda
$env:CODE_QUALITY_MODEL_DIR = (Resolve-Path .\models\defect_classifier_gpu_smoke).Path
.\.venv-gpu\Scripts\python.exe -c "from function_extraction import extract_python_functions; from local_model import predict_functions; f=extract_python_functions('smoke.py', 'def ok(x):\n    return x + 1\n')['functions']; print(predict_functions(f)[1])"
```

The successful 3 December 2026 run recorded: `cuda:0` model and training batches, 8 optimizer steps, 0.672 seconds training/evaluation time, and 342,551,040 bytes peak allocated GPU memory. The saved `training_run.json` and `metadata.json` in the GPU-smoke artifact contain this runtime evidence. The data remains labelled **demonstration** and its resulting metrics are not real-world accuracy.

Full GPU training command for the laptop (no `--cpu`; `--require-cuda` prevents fallback):

```powershell
.\.venv-gpu\Scripts\python.exe .\train_defect_classifier.py --data .\data\my_defects.json --output .\models\defect_classifier_gpu --epochs 12 --max-tokens 128 --batch-size 2 --eval-fraction 0.2 --require-cuda
.\.venv-gpu\Scripts\python.exe .\evaluate_defect_classifier.py --data .\data\my_defects.json --model .\models\defect_classifier_gpu --eval-fraction 0.2
```

The trainer freezes the encoder by default. `--unfreeze-encoder` is intentionally opt-in and may exceed 4 GB VRAM. Change `--max-tokens` or `--batch-size` only if hardware testing supports it. If batch size 2 runs out of memory, retry the same guarded command with `--batch-size 1`. Model location can be changed for the API with `$env:CODE_QUALITY_MODEL_DIR = 'D:\models\defect_classifier'` before starting Uvicorn.

## Start API and dashboard

Open two PowerShell terminals in this directory.

```powershell
# Terminal 1
.\.venv\Scripts\python.exe -m uvicorn service:app --host 127.0.0.1 --port 8000
```

```powershell
# Terminal 2
.\.venv\Scripts\python.exe -m streamlit run dashboard.py --server.address 127.0.0.1
```

The report workspace leads from project overview to a file and then its extracted functions. Static findings and local model labels remain separate. A missing or failed model never prevents the available static report from being returned.

## Analyze the included mixed project

```powershell
curl.exe -F "file=@examples/mixed.zip" http://127.0.0.1:8000/reports
```

Copy the returned `id` and retrieve the saved report:

```powershell
curl.exe http://127.0.0.1:8000/reports/REPLACE_WITH_REPORT_ID
```

The included archive demonstrates Python static complexity estimates, JavaScript parser checks, a broken JavaScript file with partial coverage, and an unsupported text file. Before a local model is trained, parseable Python/JavaScript functions report `ai.status: "weights_missing"`; that is expected and does not remove any static fields. Reports saved before this milestone still retrieve unchanged.

## Local checks

```powershell
.\.venv\Scripts\python.exe -m unittest -v test_milestone.py
.\.venv\Scripts\python.exe -m py_compile service.py dashboard.py function_extraction.py local_model.py training_data.py train_defect_classifier.py evaluate_defect_classifier.py
```
