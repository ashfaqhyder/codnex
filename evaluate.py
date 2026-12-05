"""Evaluate rule-level findings on manually labeled snippets."""
import warnings

from analyzer import analyze

# Expected findings are (line number, rule ID).
CASES = [
    ("unclosed call", "print(1\n", {(1, "SYN")}),
    ("invalid return", "return 1\n", {(1, "SYN")}),
    ("list default", "def add(x, items=[]):\n    items.append(x)\n", {(1, "MUT")}),
    ("keyword-only dict", "def get(*, cache={}):\n    return cache\n", {(1, "MUT")}),
    ("bare handler", "try:\n    int('x')\nexcept:\n    pass\n", {(3, "EXC")}),
    ("string identity", "def check(x):\n    return x is 'ok'\n", {(2, "IDN")}),
    ("numeric identity", "def check(x):\n    return 8 is not x\n", {(2, "IDN")}),
    ("safe default", "def f(items=None):\n    return [] if items is None else items\n", set()),
    ("typed handler", "try:\n    int('x')\nexcept ValueError:\n    pass\n", set()),
    ("value equality", "def check(x):\n    return x == 'ok'\n", set()),
    ("boolean identity", "def check(x):\n    return x is True\n", set()),
    ("several issues", "def f(x, y=[]):\n    try:\n        return x is 1\nexcept:\n    pass\n",
     {(4, "SYN")}),
    ("mixed findings", "def f(x, y=[]):\n    try:\n        return x is 1\n    except:\n        pass\n",
     {(1, "MUT"), (3, "IDN"), (4, "EXC")}),
    ("constructor default", "def f(x=list()):\n    x.append(1)\n", {(1, "MUT")}),
    ("division by zero", "result = 5 / 0\n", {(1, "DIV")}),
]


def evaluate(syntax_only: bool) -> None:
    tp = fp = fn = 0
    for name, source, expected in CASES:
        with warnings.catch_warnings():
            # Baseline uses exceptions from compile, excluding compiler warnings.
            warnings.simplefilter("ignore", SyntaxWarning)
            predicted = {(f.line, f.rule) for f in analyze(source, syntax_only=syntax_only)}
        tp += len(predicted & expected)
        fp += len(predicted - expected)
        fn += len(expected - predicted)
        if predicted != expected:
            print(f"  {name}: missing={sorted(expected - predicted)}, extra={sorted(predicted - expected)}")

    precision = tp / (tp + fp) if tp + fp else 0
    recall = tp / (tp + fn) if tp + fn else 0
    f1 = 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else 0
    print(f"  TP={tp} FP={fp} FN={fn} Precision={precision:.3f} Recall={recall:.3f} F1={f1:.3f}")


if __name__ == "__main__":
    print(f"{len(CASES)} hand-written snippets")
    print("Compile errors only")
    evaluate(syntax_only=True)
    print("Compile errors and AST rules")
    evaluate(syntax_only=False)
