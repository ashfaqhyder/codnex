"""Function extraction shared by the static service and local classifier.

The extractor deliberately works from the same parsers as the static checks.  A
function is only offered to the model after its file parsed successfully; this
keeps a partial parser recovery from being mistaken for a complete function.
"""
from __future__ import annotations

import ast


def _record(language, filename, name, node, source):
    start = node.lineno
    end = node.end_lineno or start
    lines = source.splitlines(keepends=True)
    return {
        "language": language,
        "filename": filename,
        "function_name": name,
        "start_line": start,
        "end_line": end,
        "source": "".join(lines[start - 1:end]),
    }


def extract_python_functions(filename, source):
    """Return source-preserving Python functions or an explicit coverage state."""
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return {"status": "syntax_error", "functions": [],
                "message": f"Function extraction skipped: {exc.msg}."}

    functions = []

    class Visitor(ast.NodeVisitor):
        def __init__(self):
            self.parents = []

        def visit_ClassDef(self, node):
            self.parents.append(node.name)
            self.generic_visit(node)
            self.parents.pop()

        def visit_FunctionDef(self, node):
            name = ".".join([*self.parents, node.name])
            functions.append(_record("Python", filename, name, node, source))
            self.parents.append(node.name)
            self.generic_visit(node)
            self.parents.pop()

        visit_AsyncFunctionDef = visit_FunctionDef

    Visitor().visit(tree)
    if not functions:
        return {"status": "no_functions", "functions": [],
                "message": "No Python functions were found."}
    return {"status": "complete", "functions": functions,
            "message": f"Extracted {len(functions)} Python function(s)."}


JS_FUNCTION_TYPES = {
    "function_declaration", "function_expression", "arrow_function",
    "method_definition", "generator_function",
}


def _javascript_name(node, source):
    named = node.child_by_field_name("name")
    if named is not None:
        return named.text.decode("utf-8", errors="replace")
    parent = node.parent
    if parent is not None and parent.type == "variable_declarator":
        variable = parent.child_by_field_name("name")
        if variable is not None:
            return variable.text.decode("utf-8", errors="replace")
    if parent is not None and parent.type == "pair":
        key = parent.child_by_field_name("key")
        if key is not None:
            return key.text.decode("utf-8", errors="replace")
    return f"<anonymous@{node.start_point.row + 1}>"


def extract_javascript_functions(filename, source, root):
    """Extract JavaScript functions from an already-parsed tree-sitter root."""
    if root.has_error:
        return {"status": "syntax_error", "functions": [],
                "message": "Function extraction skipped because JavaScript syntax is incomplete."}
    functions = []
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type in JS_FUNCTION_TYPES:
            start = node.start_point.row + 1
            end = node.end_point.row + 1
            functions.append({
                "language": "JavaScript",
                "filename": filename,
                "function_name": _javascript_name(node, source),
                "start_line": start,
                "end_line": end,
                "source": source.encode("utf-8")[node.start_byte:node.end_byte].decode(
                    "utf-8", errors="replace"
                ),
            })
        stack.extend(reversed(node.children))
    functions.sort(key=lambda item: (item["start_line"], item["end_line"], item["function_name"]))
    if not functions:
        return {"status": "no_functions", "functions": [],
                "message": "No JavaScript functions were found."}
    return {"status": "complete", "functions": functions,
            "message": f"Extracted {len(functions)} JavaScript function(s)."}
