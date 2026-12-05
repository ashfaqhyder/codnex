"""Train and evaluate a compact local CodeBERTa defect classifier.

The starter data is explicitly demonstration data. Its metrics are smoke-test
artifacts, never estimates of production or real-world accuracy.
"""
from __future__ import annotations

import argparse
import json
import random
import time
from datetime import datetime, timezone
from pathlib import Path

from local_model import create_classifier
from training_data import LABELS, dataset_is_demonstration, grouped_split, load_examples, split_summary


DEFAULT_CHECKPOINT = "huggingface/CodeBERTa-small-v1"


def parse_args():
    parser = argparse.ArgumentParser(description="Train a local function-level defect classifier.")
    parser.add_argument("--data", default="data/starter_defects.json")
    parser.add_argument("--output", default="models/defect_classifier")
    parser.add_argument("--checkpoint", default=DEFAULT_CHECKPOINT)
    parser.add_argument("--epochs", type=int, default=4)
    parser.add_argument("--learning-rate", type=float, default=2e-4)
    parser.add_argument("--max-tokens", type=int, default=128)
    parser.add_argument("--batch-size", type=int, default=2)
    parser.add_argument("--eval-fraction", type=float, default=0.5)
    parser.add_argument("--seed", type=int, default=17)
    parser.add_argument("--unfreeze-encoder", action="store_true",
                        help="Fine-tune encoder weights instead of the default frozen encoder.")
    parser.add_argument("--cpu", action="store_true", help="Force CPU for a portable smoke test.")
    parser.add_argument("--require-cuda", action="store_true",
                        help="Fail instead of falling back to CPU; use for a GPU verification run.")
    parser.add_argument("--local-files-only", action="store_true",
                        help="Use an already cached checkpoint and do not contact Hugging Face.")
    return parser.parse_args()


def _metrics(true_labels, predicted_labels, label_count):
    matrix = [[0 for _ in range(label_count)] for _ in range(label_count)]
    for truth, prediction in zip(true_labels, predicted_labels):
        matrix[truth][prediction] += 1
    per_label = []
    for index, label in enumerate(LABELS):
        tp = matrix[index][index]
        fp = sum(matrix[row][index] for row in range(label_count)) - tp
        fn = sum(matrix[index]) - tp
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_label.append({"label": label, "precision": precision, "recall": recall, "f1": f1,
                          "samples": sum(matrix[index])})
    return matrix, per_label


def _aggregate(true_labels, predicted_labels):
    _, rows = _metrics(true_labels, predicted_labels, len(LABELS))
    return {
        "precision": round(sum(row["precision"] for row in rows) / len(rows), 6),
        "recall": round(sum(row["recall"] for row in rows) / len(rows), 6),
        "f1": round(sum(row["f1"] for row in rows) / len(rows), 6),
        "samples": len(true_labels),
    }


def main():
    args = parse_args()
    if args.cpu and args.require_cuda:
        raise SystemExit("--cpu and --require-cuda cannot be used together.")
    try:
        import torch
        from torch.utils.data import DataLoader, Dataset
        from transformers import AutoModel, AutoTokenizer
    except ImportError as exc:
        raise SystemExit("Install requirements-training.txt before training: " + str(exc)) from exc

    records = load_examples(args.data)
    demonstration = dataset_is_demonstration(records)
    train_records, evaluation_records = grouped_split(records, args.eval_fraction, args.seed)
    summary = split_summary(train_records, evaluation_records)
    if summary["group_overlap"]:
        raise RuntimeError("Related examples leaked across the group split.")

    random.seed(args.seed)
    torch.manual_seed(args.seed)
    device = torch.device("cpu" if args.cpu or not torch.cuda.is_available() else "cuda")
    if args.require_cuda and device.type != "cuda":
        raise SystemExit("GPU verification requires CUDA, but torch.cuda.is_available() is False. No CPU fallback was used.")
    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats(device)
    tokenizer = AutoTokenizer.from_pretrained(args.checkpoint, local_files_only=args.local_files_only)
    encoder = AutoModel.from_pretrained(args.checkpoint, local_files_only=args.local_files_only)
    for parameter in encoder.parameters():
        parameter.requires_grad = args.unfreeze_encoder
    model = create_classifier(torch, encoder, len(LABELS)).to(device)
    model_device = str(next(model.parameters()).device)
    if args.require_cuda and not model_device.startswith("cuda:"):
        raise RuntimeError(f"GPU verification expected a CUDA model, got {model_device}.")
    labels = {name: index for index, name in enumerate(LABELS)}

    class CodeDataset(Dataset):
        def __init__(self, rows):
            self.rows = rows
        def __len__(self):
            return len(self.rows)
        def __getitem__(self, index):
            item = self.rows[index]
            tokenized = tokenizer(item["source"], truncation=True, max_length=args.max_tokens)
            return {"input_ids": tokenized["input_ids"], "attention_mask": tokenized["attention_mask"],
                    "label": labels[item["label"]], "language": item["language"]}

    def collate(rows):
        encoded = tokenizer.pad({"input_ids": [row["input_ids"] for row in rows],
                                 "attention_mask": [row["attention_mask"] for row in rows]}, return_tensors="pt")
        encoded["labels"] = torch.tensor([row["label"] for row in rows], dtype=torch.long)
        encoded["languages"] = [row["language"] for row in rows]
        return encoded

    train_loader = DataLoader(CodeDataset(train_records), batch_size=args.batch_size, shuffle=True, collate_fn=collate)
    evaluation_loader = DataLoader(CodeDataset(evaluation_records), batch_size=args.batch_size, shuffle=False, collate_fn=collate)
    optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=args.learning_rate)
    loss_fn = torch.nn.CrossEntropyLoss()
    model.train()
    training_started = time.perf_counter()
    optimizer_steps = 0
    batch_devices = set()
    for _ in range(args.epochs):
        for batch in train_loader:
            inputs = {key: batch[key].to(device) for key in ("input_ids", "attention_mask")}
            target = batch["labels"].to(device)
            batch_devices.add(str(inputs["input_ids"].device))
            if args.require_cuda and not all(value.startswith("cuda:") for value in batch_devices):
                raise RuntimeError(f"GPU verification found a non-CUDA training batch: {sorted(batch_devices)}.")
            optimizer.zero_grad()
            loss = loss_fn(model(**inputs), target)
            loss.backward()
            optimizer.step()
            optimizer_steps += 1

    model.eval()
    expected, predicted, languages = [], [], []
    with torch.no_grad():
        for batch in evaluation_loader:
            inputs = {key: batch[key].to(device) for key in ("input_ids", "attention_mask")}
            output = model(**inputs).argmax(dim=-1).cpu().tolist()
            predicted.extend(output)
            expected.extend(batch["labels"].tolist())
            languages.extend(batch["languages"])
    matrix, per_label = _metrics(expected, predicted, len(LABELS))
    per_language = {}
    for language in sorted(set(languages)):
        indices = [index for index, value in enumerate(languages) if value == language]
        per_language[language] = _aggregate([expected[i] for i in indices], [predicted[i] for i in indices])
    training_run = {
        "requested_cuda": args.require_cuda,
        "actual_model_device": model_device,
        "training_batch_devices": sorted(batch_devices),
        "optimizer_steps": optimizer_steps,
        "elapsed_seconds": round(time.perf_counter() - training_started, 3),
        "peak_gpu_memory_allocated_bytes": (
            int(torch.cuda.max_memory_allocated(device)) if device.type == "cuda" else None
        ),
    }

    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    model.encoder.save_pretrained(output / "encoder")
    tokenizer.save_pretrained(output / "tokenizer")
    torch.save(model.state_dict(), output / "classifier.pt")
    (output / "label_mapping.json").write_text(json.dumps({"labels": list(LABELS)}, indent=2), encoding="utf-8")
    model_id = f"local-codeberta-defect-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    metadata = {
        "model_id": model_id, "checkpoint": args.checkpoint, "max_tokens": args.max_tokens,
        "training_batch_size": args.batch_size, "inference_batch_size": args.batch_size,
        "dropout": 0.1, "encoder_frozen": not args.unfreeze_encoder, "device": str(device),
        "trained_at": datetime.now(timezone.utc).isoformat(), "languages": ["Python", "JavaScript"],
        "dataset_kind": "demonstration" if demonstration else "real",
        "training_run": training_run,
    }
    (output / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    evaluation = {
        "evaluation_kind": "demonstration" if demonstration else "real",
        "warning": "Demonstration-data scores are smoke-test output, not real-world accuracy." if demonstration else None,
        "model": model_id, "labels": list(LABELS), "samples": len(expected),
        "confusion_matrix": matrix, "per_label": per_label, "per_language": per_language,
        "grouped_split": summary,
    }
    (output / "evaluation.json").write_text(json.dumps(evaluation, indent=2), encoding="utf-8")
    (output / "training_run.json").write_text(json.dumps(training_run, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(output), "device": str(device), "encoder_frozen": not args.unfreeze_encoder,
                      "max_tokens": args.max_tokens, "batch_size": args.batch_size,
                      "grouped_split": summary, "evaluation_kind": evaluation["evaluation_kind"],
                      "training_run": training_run}, indent=2))


if __name__ == "__main__":
    main()
