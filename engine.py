"""Static diagnostics and per-function quality metrics."""
import ast
import json
import subprocess
import sys
import warnings
from dataclasses import dataclass, field

from analyzer import analyze
from complexity import growth_estimates

MAX_BYTES = 250_000
RUFF_RULES = "F401,F821,F841,E722,B006,F632,B018,F811"
RUFF_ALIASES = {"E722": "EXC", "B006": "MUT", "F632": "IDN"}
UNKNOWN = object()


@dataclass(frozen=True)
class Diagnostic:
    line: int
    rule: str
    category: str
    message: str
    evidence: str
    fix: str
    origin: str


@dataclass
class Review:
    findings: list[Diagnostic]
    metrics: list[dict]
    notices: list[str]
    growth: list[dict] = field(default_factory=list)


def literal(node, facts):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return facts.get(node.id, UNKNOWN)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = literal(node.operand, facts)
        if type(value) in (int, float, complex):
            return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, (ast.Tuple, ast.List)) and not any(
        isinstance(item, ast.Starred) for item in node.elts
    ):
        # Track only length. Mutable list names are not tracked.
        return ("sequence", len(node.elts))
    return UNKNOWN


def inspect_expression(node, facts, findings, *, recursive=True):
    if not isinstance(node, (ast.BinOp, ast.Subscript, ast.Attribute, ast.UnaryOp,
                             ast.Name, ast.Constant, ast.Tuple, ast.List)):
        return
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.FloorDiv)):
        value = literal(node.right, facts)
        if type(value) in (int, float, complex, bool) and value == 0:
            findings.add(Diagnostic(node.lineno, "DIV", "Potential bug",
                "Division with a zero denominator.",
                f"{ast.unparse(node.right)} is inferred to be zero on this path.",
                "Handle the zero case before evaluating this expression.", "Custom"))
    if isinstance(node, ast.Subscript):
        value, index = literal(node.value, facts), literal(node.slice, facts)
        if type(value) is tuple and type(index) is int:
            length = value[1]
            if not -length <= index < length:
                findings.add(Diagnostic(node.lineno, "IDX", "Potential bug",
                    "Index is outside the known sequence bounds.",
                    f"Index {index}, sequence length {length}.",
                    "Check the index against the sequence length.", "Custom"))
    if isinstance(node, (ast.Attribute, ast.Subscript)) and literal(node.value, facts) is None:
        findings.add(Diagnostic(node.lineno, "NON", "Potential bug",
            "Operation on a value that resolves to None.",
            f"{ast.unparse(node.value)} is None on this path.",
            "Handle None before accessing the value.", "Custom"))
    if recursive:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                inspect_expression(child, facts, findings)


def value_guard(test):
    if (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name)
        and len(test.ops) == 1 and isinstance(test.comparators[0], ast.Constant)):
        value = test.comparators[0].value
        op = test.ops[0]
        if value is None and isinstance(op, (ast.Is, ast.IsNot)):
            return test.left.id, value, isinstance(op, ast.Is)
        if type(value) is int and value == 0 and isinstance(op, (ast.Eq, ast.NotEq)):
            return test.left.id, value, isinstance(op, ast.Eq)
    return None


def block(statements, facts, findings):
    facts = facts.copy()
    for node in statements:
        if isinstance(node, ast.If):
            inspect_expression(node.test, facts, findings)
            guard = value_guard(node.test)
            branch_facts = []
            for taken, body in ((True, node.body), (False, node.orelse)):
                start = facts.copy()
                if guard is not None:
                    name, value, equality = guard
                    known = start.get(name, UNKNOWN)
                    matches = known is None if value is None else known == value
                    if known is not UNKNOWN and matches != (taken == equality):
                        continue
                    if taken == equality:
                        start[name] = value
                end = block(body, start, findings)
                if end is not None:
                    branch_facts.append(end)
            if not branch_facts:
                return None
            facts = {name: value for name, value in branch_facts[0].items()
                     if all(type(other.get(name)) is type(value) and other[name] == value
                            for other in branch_facts)}
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.Expr, ast.Return)):
            if node.value is not None:
                inspect_expression(node.value, facts, findings)
            if isinstance(node, ast.Return):
                return None
            targets = node.targets if isinstance(node, ast.Assign) else (
                [node.target] if isinstance(node, ast.AnnAssign) else []
            )
            value = literal(node.value, facts)
            # Carry only immutable scalars between statements.
            if type(value) not in (int, float, complex, bool, type(None)):
                value = UNKNOWN
            if any(isinstance(n, ast.NamedExpr) for n in ast.walk(node)):
                facts.clear()
                continue
            if any(not isinstance(target, ast.Name) for target in targets):
                facts.clear()
            for target in targets:
                if isinstance(target, ast.Name) and node.value is not None:
                    facts.pop(target.id, None)
                    if value is not UNKNOWN:
                        facts[target.id] = value
        elif isinstance(node, ast.Raise):
            return None
        elif not isinstance(node, ast.Pass):
            facts.clear()
    return facts


def quality_metrics(tree):
    rows = []
    branching = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.IfExp,
                 ast.ExceptHandler, ast.match_case)
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)

    def measure(node, depth):
        if isinstance(node, (*functions, ast.ClassDef, ast.Lambda)):
            return 0, depth
        decision = isinstance(node, branching)
        depth += decision
        score = int(decision)
        if isinstance(node, ast.BoolOp):
            score += len(node.values) - 1
        peak = depth
        for child in ast.iter_child_nodes(node):
            increment, child_depth = measure(child, depth)
            score += increment
            peak = max(peak, child_depth)
        return score, peak

    for node in ast.walk(tree):
        if isinstance(node, functions):
            counts = [measure(statement, 0) for statement in node.body]
            rows.append({"Function": node.name, "Line": node.lineno,
                         "Complexity": 1 + sum(x for x, _ in counts),
                         "Nesting": max((d for _, d in counts), default=0),
                         "Source lines": node.end_lineno - node.lineno + 1})
    return sorted(rows, key=lambda row: (-row["Complexity"], row["Line"]))


def lint(source):
    result = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--no-cache",
         "--select", RUFF_RULES, "--output-format", "json", "--stdin-filename", "source.py", "-"],
        input=source, encoding="utf-8", capture_output=True, timeout=10, check=False,
    )
    if result.returncode not in (0, 1):
        raise ValueError("Ruff could not complete the scan.")
    issues = json.loads(result.stdout)
    for issue in issues:
        rule = issue["code"]
        if rule is None:
            continue
        quality = rule in {"F401", "F841", "E722", "B018"}
        yield Diagnostic(issue["location"]["row"], RUFF_ALIASES.get(rule, rule),
            "Quality warning" if quality else "Potential bug", issue["message"],
            f"Ruff rule {rule} matched this source line.",
            (issue.get("fix") or {}).get("message") or "Review the flagged expression or statement.",
            "Ruff")


def review(source, mode="flow"):
    if mode not in {"ruff", "ast", "flow"}:
        raise ValueError("Unknown analysis mode.")
    if len(source.encode("utf-8")) > MAX_BYTES:
        raise ValueError("Source exceeds the 250 KB analysis limit.")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        basic = analyze(source, syntax_only=mode == "ruff")
        tree = None if basic and basic[0].rule == "SYN" else ast.parse(source)

    categories = {"syntax error": "Syntax error", "potential defect": "Potential bug",
                  "quality warning": "Quality warning"}
    findings = {(item.line, item.rule): Diagnostic(item.line, item.rule,
                categories[item.category], item.message, "Python compiler" if tree is None
                else "AST rule matched this source line.", "Review the flagged line.", "Custom")
                for item in basic}
    notices = []
    if tree is None:
        return Review(list(findings.values()), [], notices)
    try:
        for item in lint(source):
            findings.setdefault((item.line, item.rule), item)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        notices.append("Ruff checks did not complete. Results include the available custom checks.")

    custom = set()
    if mode == "ast":
        for node in ast.walk(tree):
            if isinstance(node, (ast.BinOp, ast.Attribute, ast.Subscript)):
                inspect_expression(node, {}, custom, recursive=False)
    if mode == "flow":
        block(tree.body, {}, custom)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                block(node.body, {}, custom)
    for item in sorted(custom, key=lambda entry: (entry.line, entry.rule, entry.evidence)):
        findings.setdefault((item.line, item.rule), item)
    return Review(sorted(findings.values(), key=lambda item: (item.line, item.rule)),
                  quality_metrics(tree), notices, growth_estimates(tree))
