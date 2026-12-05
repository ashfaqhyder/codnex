"""Build the course release from named inputs and verify it from a fresh extraction."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

import torch
from safetensors import safe_open

ROOT = Path(__file__).resolve().parent
FILES = """
README.md SERVICE.md requirements.txt requirements-training.txt start.ps1 worker.py .streamlit/config.toml
dashboard.html dashboard.py workspace_charts.py service.py report_tools.py native_analysis.py function_extraction.py local_model.py
analyzer.py engine.py complexity.py app.py demo.py benchmark.py benchmark_results.json evaluate.py paper.tex
train_defect_classifier.py evaluate_defect_classifier.py training_data.py data/starter_defects.json
test_milestone.py verify_live.py verify_browser.py build_examples.py build_release.py
examples/baseline.zip examples/revised.zip examples/mixed.zip
""".split()
MODEL = Path("models/defect_classifier")
MODEL_FILES = """encoder/model.safetensors encoder/config.json tokenizer/tokenizer.json tokenizer/vocab.json
tokenizer/merges.txt tokenizer/tokenizer_config.json tokenizer/special_tokens_map.json label_mapping.json evaluation.json""".split()


def main():
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    archive_path = dist / "codnex.zip"
    with tempfile.TemporaryDirectory(dir=dist) as staging:
        candidate = Path(staging) / archive_path.name
        files = [Path(name) for name in FILES] + [MODEL / name for name in MODEL_FILES]
        with zipfile.ZipFile(ROOT / "examples/baseline.zip") as demo:
            files.extend(Path("examples/course") / name for name in demo.namelist())
        state = torch.load(ROOT / MODEL / "classifier.pt", map_location="cpu", weights_only=True)
        meta = json.loads((ROOT / MODEL / "metadata.json").read_text())
        if meta.get("classifier_format") == "head_only":
            head = state
        else:
            with safe_open(ROOT / MODEL / "encoder/model.safetensors", framework="pt") as encoder:
                for key in encoder.keys():
                    if not torch.equal(encoder.get_tensor(key), state.pop("encoder." + key)):
                        raise ValueError(f"Encoder mismatch: {key}")
            head = {key.removeprefix("classifier."): value for key, value in state.items()}
        assert set(head) == {"weight", "bias"}
        head_bytes = io.BytesIO()
        torch.save(head, head_bytes)
        meta["classifier_format"] = "head_only"
        evidence = ROOT / "models/defect_classifier_gpu_smoke/training_run.json"
        if not evidence.exists():
            evidence = ROOT / "evidence/gpu_training_run.json"
        generated = {(MODEL / "classifier.pt").as_posix(): head_bytes.getvalue(),
                     (MODEL / "metadata.json").as_posix(): json.dumps(meta, indent=2),
                     "evidence/gpu_training_run.json": evidence.read_bytes()}
        with zipfile.ZipFile(candidate, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
            for path in files:
                archive.write(ROOT / path, path.as_posix())
            for name, content in generated.items():
                archive.writestr(name, content)
        with tempfile.TemporaryDirectory(prefix="quality-release-") as extracted:
            with zipfile.ZipFile(candidate) as archive:
                assert sorted(archive.namelist()) == sorted([p.as_posix() for p in files] + list(generated))
                archive.extractall(extracted)
            env = os.environ.copy()
            env.pop("CODE_QUALITY_MODEL_DIR", None)
            env.pop("PYTHONPATH", None)
            env.update(QUALITY_DEVICE="cpu", HF_HUB_OFFLINE="1")
            check = """from pathlib import Path
import service, local_model
from importlib.metadata import version
from packaging.requirements import Requirement
for manifest in ('requirements.txt','requirements-training.txt'):
    for line in Path(manifest).read_text().splitlines():
        if line.strip() and not line.startswith('#'):
            req = Requirement(line)
            assert version(req.name) in req.specifier
assert local_model.model_directory().resolve().is_relative_to(Path.cwd())
rows = service.project_report('baseline.zip', Path('examples/baseline.zip').read_bytes())
assert len(rows) == 12
assert all(r['model_predictions'] and r['ai']['device']=='cpu' for r in rows if r['status']=='Analyzed' and r['language'] in {'Python','JavaScript'})
print('Extracted model verified:', next(r['ai']['model'] for r in rows if r['model_predictions']))
"""
            subprocess.run([sys.executable, "-c", check], cwd=extracted, env=env, check=True)
            subprocess.run([sys.executable, "-m", "unittest", "discover"], cwd=extracted, env=env, check=True)
        candidate.replace(archive_path)
    print(archive_path, archive_path.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
