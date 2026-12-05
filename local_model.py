"""Lazy local loading and inference for the optional defect classifier.

No ML package is imported at module import time.  The static-analysis API can
therefore operate from requirements.txt alone, even when no model has been
trained or downloaded.
"""
from __future__ import annotations

import json
import os
from threading import Lock
from pathlib import Path


DEFAULT_MODEL_DIR = Path(__file__).with_name("models") / "defect_classifier"
_RUNTIME = None
_LOAD_ERROR = None
_LOAD_LOCK = Lock()
_INFERENCE_LOCK = Lock()


def model_directory():
    return Path(os.environ.get("CODE_QUALITY_MODEL_DIR", DEFAULT_MODEL_DIR))


def _artifact_paths(directory):
    return {
        "metadata": directory / "metadata.json",
        "labels": directory / "label_mapping.json",
        "classifier": directory / "classifier.pt",
        "encoder": directory / "encoder",
        "tokenizer": directory / "tokenizer",
    }


def _missing_artifacts(directory):
    paths = _artifact_paths(directory)
    return [name for name, path in paths.items() if not path.exists()]


def create_classifier(torch, encoder, label_count, dropout=0.1):
    """Build the head used by both the trainer and inference loader."""
    class DefectClassifier(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.encoder = encoder
            hidden = getattr(encoder.config, "hidden_size")
            self.dropout = torch.nn.Dropout(dropout)
            self.classifier = torch.nn.Linear(hidden, label_count)

        def forward(self, input_ids, attention_mask):
            output = self.encoder(input_ids=input_ids, attention_mask=attention_mask)
            return self.classifier(self.dropout(output.last_hidden_state[:, 0, :]))
    return DefectClassifier()


def _load_runtime():
    global _RUNTIME, _LOAD_ERROR
    if _RUNTIME is not None:
        return _RUNTIME, None
    if _LOAD_ERROR is not None:
        return None, _LOAD_ERROR
    directory = model_directory()
    missing = _missing_artifacts(directory)
    if missing:
        _LOAD_ERROR = ("weights_missing", "Local model artifacts are missing: " + ", ".join(missing) + ".")
        return None, _LOAD_ERROR
    try:
        import torch
        from transformers import AutoModel, AutoTokenizer
    except (ImportError, OSError):
        _LOAD_ERROR = ("dependencies_missing", "Install requirements-training.txt to run local model inference.")
        return None, _LOAD_ERROR
    try:
        metadata = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
        label_mapping = json.loads((directory / "label_mapping.json").read_text(encoding="utf-8"))
        labels = label_mapping["labels"]
        encoder = AutoModel.from_pretrained(directory / "encoder", local_files_only=True)
        tokenizer = AutoTokenizer.from_pretrained(directory / "tokenizer", local_files_only=True)
        device = torch.device(os.getenv("QUALITY_DEVICE") or ("cuda" if torch.cuda.is_available() else "cpu"))
        model = create_classifier(torch, encoder, len(labels), metadata.get("dropout", 0.1))
        state = torch.load(directory / "classifier.pt", map_location=device, weights_only=True)
        if metadata.get("classifier_format") == "head_only":
            model.classifier.load_state_dict(state)
        else:
            model.load_state_dict(state)
        model.to(device).eval()
        _RUNTIME = {"torch": torch, "tokenizer": tokenizer, "model": model, "device": device,
                    "metadata": metadata, "labels": labels}
        return _RUNTIME, None
    except Exception as exc:  # The static report must survive any optional-model failure.
        _LOAD_ERROR = ("inference_failed", f"Local model could not load: {exc}")
        return None, _LOAD_ERROR


def predict_functions(functions):
    # The shared fast tokenizer reconfigures padding/truncation between calls.
    with _INFERENCE_LOCK:
        return _predict_functions(functions)


def _predict_functions(functions):
    """Predict labels locally, never claiming an exact defective source line."""
    if not functions:
        return [], {"status": "not_run", "inference_ran": False,
                     "message": "No parseable functions were available for model inference."}
    with _LOAD_LOCK:
        runtime, error = _load_runtime()
    if error:
        status, message = error
        return [], {"status": status, "inference_ran": False, "message": message}
    try:
        torch = runtime["torch"]
        tokenizer = runtime["tokenizer"]
        model = runtime["model"]
        metadata = runtime["metadata"]
        if any(item["language"] not in metadata.get("languages", []) for item in functions):
            return [], {"status": "unsupported", "inference_ran": False, "message": "Language outside model training coverage."}
        max_tokens = int(metadata.get("max_tokens", 128))
        batch_size = int(metadata.get("inference_batch_size", 2))
        predictions = []
        for first in range(0, len(functions), batch_size):
            batch = functions[first:first + batch_size]
            truncated = [len(tokenizer(item["source"], add_special_tokens=True,
                                       truncation=False, verbose=False)["input_ids"]) > max_tokens for item in batch]
            encoded = tokenizer([item["source"] for item in batch], padding=True, truncation=True,
                                max_length=max_tokens, return_tensors="pt")
            encoded = {key: value.to(runtime["device"]) for key, value in encoded.items()}
            with torch.no_grad():
                scores = torch.softmax(model(**encoded), dim=-1).detach().cpu().tolist()
            for item, was_truncated, probabilities in zip(batch, truncated, scores):
                index = max(range(len(probabilities)), key=probabilities.__getitem__)
                predictions.append({
                    "language": item["language"], "filename": item["filename"],
                    "function_name": item["function_name"], "start_line": item["start_line"],
                    "end_line": item["end_line"], "label": runtime["labels"][index],
                    "confidence": round(float(probabilities[index]), 6),
                    "model": metadata.get("model_id", "local-defect-classifier"),
                    "input_truncated": was_truncated,
                    "source": "Local classifier; function-level label only, not an exact defect line.",
                })
        return predictions, {"status": "completed", "inference_ran": True,
                             "device": str(runtime["device"]),
                             "dataset_kind": metadata.get("dataset_kind", "unknown"),
                             "model": metadata.get("model_id", "local-defect-classifier"),
                             "message": f"Ran local inference for {len(predictions)} function(s)."}
    except Exception as exc:
        return [], {"status": "inference_failed", "inference_ran": False,
                     "message": f"Local model inference failed: {exc}"}


def model_evaluation():
    """Expose saved evaluation metadata without loading PyTorch or weights."""
    path = model_directory() / "evaluation.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
