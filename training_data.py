"""Labeled-example validation and leakage-safe splitting for defect training."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path


LABELS = (
    "no_labeled_defect",
    "off_by_one_boundary",
    "reversed_condition",
    "premature_return",
)
SUPPORTED_LANGUAGES = ("Python", "JavaScript")
REQUIRED_FIELDS = ("id", "group_id", "language", "label", "source", "intended_behavior")


def load_examples(path):
    """Load either a readable JSON array or JSONL and validate its public format."""
    content = Path(path).read_text(encoding="utf-8")
    parsed = json.loads(content) if content.lstrip().startswith("[") else [
        json.loads(line) for line in content.splitlines() if line.strip()
    ]
    if not isinstance(parsed, list) or not parsed:
        raise ValueError("Training data must contain a non-empty JSON array or JSONL records.")
    ids = set()
    for index, item in enumerate(parsed, start=1):
        missing = [field for field in REQUIRED_FIELDS if not item.get(field)]
        if missing:
            raise ValueError(f"Example {index} is missing: {', '.join(missing)}.")
        if item["id"] in ids:
            raise ValueError(f"Duplicate example id: {item['id']}.")
        ids.add(item["id"])
        if item["language"] not in SUPPORTED_LANGUAGES:
            raise ValueError(f"Unsupported training language: {item['language']}.")
        if item["label"] not in LABELS:
            raise ValueError(f"Unknown label: {item['label']}.")
        if not isinstance(item["source"], str):
            raise ValueError(f"Example {item['id']} source must be text.")
    return parsed


def dataset_kind(records):
    """Return one declared kind; mixed or unknown provenance cannot be called real."""
    kinds = {item.get("dataset_kind", "demonstration") for item in records}
    if kinds not in ({"demonstration"}, {"real"}):
        raise ValueError("All examples must declare one dataset_kind: 'demonstration' or 'real'.")
    return next(iter(kinds))


def dataset_is_demonstration(records):
    return dataset_kind(records) == "demonstration"


def grouped_split(records, eval_fraction=0.5, seed=17):
    """Create deterministic train/evaluation partitions without sharing a group.

    Groups are stratified by language and the non-clean label in the group.  A
    corrected example can therefore sit beside its buggy counterpart without
    leaking into the other partition.
    """
    if not 0 < eval_fraction < 1:
        raise ValueError("eval_fraction must be between 0 and 1.")
    groups = defaultdict(list)
    for item in records:
        groups[item["group_id"]].append(item)
    if len(groups) < 2:
        raise ValueError("At least two group_id values are needed for a grouped split.")

    strata = defaultdict(list)
    for group_id, members in groups.items():
        languages = {item["language"] for item in members}
        if len(languages) != 1:
            raise ValueError(f"Group {group_id} mixes languages; use one language per related group.")
        defect_labels = sorted({item["label"] for item in members if item["label"] != "no_labeled_defect"})
        strata[(next(iter(languages)), defect_labels[0] if defect_labels else "no_labeled_defect")].append(group_id)

    eval_groups = set()
    for key, group_ids in strata.items():
        ranked = sorted(group_ids, key=lambda value: hashlib.sha256(
            f"{seed}:{key}:{value}".encode("utf-8")
        ).hexdigest())
        if len(ranked) == 1:
            # A one-group stratum cannot be split while preserving the group.
            continue
        count = max(1, min(len(ranked) - 1, round(len(ranked) * eval_fraction)))
        eval_groups.update(ranked[:count])
    if not eval_groups or len(eval_groups) == len(groups):
        ranked = sorted(groups, key=lambda value: hashlib.sha256(f"{seed}:{value}".encode()).hexdigest())
        eval_groups = set(ranked[:max(1, min(len(ranked) - 1, round(len(ranked) * eval_fraction)))])
    train = [item for item in records if item["group_id"] not in eval_groups]
    evaluation = [item for item in records if item["group_id"] in eval_groups]
    assert not {item["group_id"] for item in train} & {item["group_id"] for item in evaluation}
    return train, evaluation


def split_summary(train, evaluation):
    train_groups = {item["group_id"] for item in train}
    evaluation_groups = {item["group_id"] for item in evaluation}
    return {
        "train_samples": len(train), "evaluation_samples": len(evaluation),
        "train_groups": len(train_groups), "evaluation_groups": len(evaluation_groups),
        "group_overlap": sorted(train_groups & evaluation_groups),
    }
