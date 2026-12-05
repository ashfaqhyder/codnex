"""Inspect Python source without importing or executing it."""
import argparse
import ast
import json
import tokenize
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Finding:
    line: int
    rule: str
    category: str
    message: str


def analyze(source: str, *, syntax_only: bool = False) -> list[Finding]:
    try:
        # Compilation checks constraints that AST parsing alone can miss.
        compile(source, "<input>", "exec", dont_inherit=True)
        if syntax_only:
            return []
        tree = ast.parse(source)
    except SyntaxError as error:
        return [Finding(error.lineno or 1, "SYN", "syntax error", error.msg)]

    findings = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            defaults = node.args.defaults + node.args.kw_defaults
            for default in defaults:
                if isinstance(default, (ast.List, ast.Dict, ast.Set,
                                        ast.ListComp, ast.DictComp, ast.SetComp)):
                    findings.append(Finding(
                        default.lineno, "MUT", "potential defect",
                        "Mutable default is shared across calls. Use None and initialize inside."
                    ))
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            findings.append(Finding(
                node.lineno, "EXC", "quality warning",
                "Bare except catches all exceptions. Catch the expected exception type."
            ))
        if isinstance(node, ast.Compare):
            operands = [node.left, *node.comparators]
            for left, operator, right in zip(operands, node.ops, operands[1:]):
                values = [operand.value for operand in (left, right)
                          if isinstance(operand, ast.Constant)]
                if isinstance(operator, (ast.Is, ast.IsNot)) and any(
                    type(value) in (str, bytes, int, float, complex) for value in values
                ):
                    findings.append(Finding(
                        node.lineno, "IDN", "potential defect",
                        "Identity comparison with a value literal. Use == or != for value equality."
                    ))
                    break
    return sorted(set(findings), key=lambda item: (item.line, item.rule))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", help="Python source file")
    parser.add_argument("--syntax-only", action="store_true", help="Run the compiler baseline")
    args = parser.parse_args()
    try:
        with tokenize.open(args.file) as stream:
            findings = analyze(stream.read(), syntax_only=args.syntax_only)
    except (OSError, UnicodeError, SyntaxError) as error:
        parser.exit(2, f"Could not read source: {error}\n")
    print(json.dumps([asdict(item) for item in findings], indent=2))
    return int(bool(findings))


if __name__ == "__main__":
    raise SystemExit(main())
