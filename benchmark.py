"""Run a controlled comparison and emit the complete results as JSON."""
import json
import platform
import statistics
import time

from engine import review

CASES = [
    ("syntax", "print(1\n", {(1, "SYN")}),
    ("unused import", "import os\n", {(1, "F401")}),
    ("undefined name", "print(total)\n", {(1, "F821")}),
    ("literal zero", "result = 10 / 0\n", {(1, "DIV")}),
    ("assigned zero", "count = 0\nresult = 10 / count\n", {(2, "DIV")}),
    ("unknown denominator", "def f(count):\n    return 10/count\n", set()),
    ("zero branch", "def f(count):\n    if count == 0:\n        return 10/count\n    return 10/count\n", {(3, "DIV")}),
    ("guarded division", "def f(count):\n    if count == 0:\n        return 0\n    return 10/count\n", set()),
    ("merged zero", "def f(flag):\n    if flag:\n        n = 0\n    else:\n        n = 0\n    return 10/n\n", {(6, "DIV")}),
    ("overwritten value", "n = 0\nn = 2\nresult = 10/n\n", set()),
    ("guarded None", "def f(obj):\n    if obj is None:\n        return ''\n    return obj.name\n", set()),
    ("None branch", "def f(obj):\n    if obj is None:\n        return obj.name\n    return ''\n", {(3, "NON")}),
    ("assigned None", "obj = None\nname = obj.name\n", {(2, "NON")}),
    ("literal index", "first = [1, 2][2]\n", {(1, "IDX")}),
    ("assigned index", "index = 2\nfirst = [1, 2][index]\n", {(2, "IDX")}),
    ("valid negative index", "first = [1, 2][-2]\n", set()),
    ("mutable default", "def f(items=[]):\n    items.append(1)\n", {(1, "MUT")}),
    ("bare handler", "try:\n    print(1)\nexcept:\n    pass\n", {(3, "EXC")}),
    ("unsupported loop", "for item in range(3):\n    result = item / 0\n", {(2, "DIV")}),
    ("clean helper", "def twice(value):\n    return value*2\n", set()),
]


def evaluate(mode):
    tp = fp = fn = 0
    elapsed, mismatches = [], []
    for name, source, expected in CASES:
        start = time.perf_counter()
        result = review(source, mode)
        elapsed.append((time.perf_counter() - start) * 1000)
        if result.notices:
            raise RuntimeError(result.notices[0])
        predicted = {(item.line, item.rule) for item in result.findings}
        tp += len(predicted & expected)
        fp += len(predicted - expected)
        fn += len(expected - predicted)
        if predicted != expected:
            mismatches.append({"case": name, "missed": sorted(expected - predicted),
                               "extra": sorted(predicted - expected)})
    return {"tp": tp, "fp": fp, "fn": fn, "precision": tp / (tp + fp),
            "recall": tp / (tp + fn), "f1": 2 * tp / (2 * tp + fp + fn),
            "median_ms": round(statistics.median(elapsed), 2), "mismatches": mismatches}


if __name__ == "__main__":
    print(json.dumps({"python": platform.python_version(), "snippets": len(CASES),
                      "configurations": {mode: evaluate(mode) for mode in ("ruff", "ast", "flow")}},
                     indent=2))
