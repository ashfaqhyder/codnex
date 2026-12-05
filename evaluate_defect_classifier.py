"""Evaluate an already-saved local classifier on the deterministic grouped split."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from local_model import create_classifier
from training_data import LABELS, dataset_is_demonstration, grouped_split, load_examples, split_summary


def parse_args():
    parser = argparse.ArgumentParser(description="Evaluate a saved local defect classifier.")
    parser.add_argument("--data", default="data/starter_defects.json")
    parser.add_argument("--model", default="models/defect_classifier")
    parser.add_argument("--eval-fraction", type=float, default=0.5)
    parser.add_argument("--seed", type=int, default=17)
    parser.add_argument("--cpu", action="store_true")
    return parser.parse_args()


def per_label_metrics(expected, predicted, label_count):
    matrix = [[0 for _ in range(label_count)] for _ in range(label_count)]
    for truth, prediction in zip(expected, predicted):
        matrix[truth][prediction] += 1
    rows = []
    for index, label in enumerate(LABELS):
        true_positive = matrix[index][index]
        false_positive = sum(matrix[row][index] for row in range(label_count)) - true_positive
        false_negative = sum(matrix[index]) - true_positive
        precision = true_positive / (true_positive + false_positive) if true_positive + false_positive else 0.0
        recall = true_positive / (true_positive + false_negative) if true_positive + false_negative else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        rows.append({"label": label, "precision": precision, "recall": recall, "f1": f1,
                     "samples": sum(matrix[index])})
    return matrix, rows


def aggregate(expected, predicted):
    _, values = per_label_metrics(expected, predicted, len(LABELS))
    return {"precision": round(sum(item["precision"] for item in values) / len(values), 6),
            "recall": round(sum(item["recall"] for item in values) / len(values), 6),
            "f1": round(sum(item["f1"] for item in values) / len(values), 6),
            "samples": len(expected)}


def main():
    args = parse_args()
    try:
        import torch
        from transformers import AutoModel, AutoTokenizer
    except ImportError as exc:
        raise SystemExit("Install requirements-training.txt before evaluating: " + str(exc)) from exc
    directory = Path(args.model)
    metadata = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
    labels = json.loads((directory / "label_mapping.json").read_text(encoding="utf-8"))["labels"]
    if labels != list(LABELS):
        raise ValueError("This evaluator expects the classifier's supported label mapping.")
    records = load_examples(args.data)
    train_records, evaluation_records = grouped_split(records, args.eval_fraction, args.seed)
    device = torch.device("cpu" if args.cpu or not torch.cuda.is_available() else "cuda")
    encoder = AutoModel.from_pretrained(directory / "encoder", local_files_only=True)
    tokenizer = AutoTokenizer.from_pretrained(directory / "tokenizer", local_files_only=True)
    model = create_classifier(torch, encoder, len(labels), metadata.get("dropout", 0.1)).to(device)
    target = model.classifier if metadata.get("classifier_format") == "head_only" else model
    target.load_state_dict(torch.load(directory / "classifier.pt", map_location=device, weights_only=True))
    model.eval()
    expected, predicted, languages = [], [], []
    max_tokens = int(metadata.get("max_tokens", 128))
    with torch.no_grad():
        for item in evaluation_records:
            encoded = tokenizer(item["source"], truncation=True, max_length=max_tokens, return_tensors="pt")
            output = model(**{key: value.to(device) for key, value in encoded.items()}).argmax(dim=-1).item()
            expected.append(labels.index(item["label"]))
            predicted.append(output)
            languages.append(item["language"])
    matrix, per_label = per_label_metrics(expected, predicted, len(labels))
    per_language = {}
    for language in sorted(set(languages)):
        indices = [index for index, value in enumerate(languages) if value == language]
        per_language[language] = aggregate([expected[i] for i in indices], [predicted[i] for i in indices])
    demonstration = dataset_is_demonstration(records)
    evaluation = {
        "evaluation_kind": "demonstration" if demonstration else "real",
        "warning": "Demonstration-data scores are smoke-test output, not real-world accuracy." if demonstration else None,
        "model": metadata.get("model_id", "local-defect-classifier"), "labels": labels,
        "samples": len(expected), "confusion_matrix": matrix, "per_label": per_label,
        "per_language": per_language, "grouped_split": split_summary(train_records, evaluation_records),
    }
    (directory / "evaluation.json").write_text(json.dumps(evaluation, indent=2), encoding="utf-8")
    print(json.dumps({"model": evaluation["model"], "device": str(device), "samples": len(expected),
                      "evaluation_kind": evaluation["evaluation_kind"]}, indent=2))


if __name__ == "__main__":
    main()
