"""Tree-sitter source review. No compiler, preprocessor or build system is invoked."""
from tree_sitter import Language, Parser
import tree_sitter_java
import tree_sitter_c
import tree_sitter_cpp

GRAMMARS = {name: Language(module.language()) for name, module in
            [("Java", tree_sitter_java), ("C", tree_sitter_c), ("C++", tree_sitter_cpp)]}


def analyze(language, filename, source):
    root = Parser(GRAMMARS[language]).parse(source.encode()).root_node
    findings, functions = [], []
    pending = [root]
    while pending:
        node = pending.pop()
        pending.extend(reversed(node.children))
        if node.type in {"function_definition", "method_declaration", "constructor_declaration"} and not root.has_error:
            name = node.child_by_field_name("name") or node.child_by_field_name("declarator")
            while name and name.child_by_field_name("declarator"):
                name = name.child_by_field_name("declarator")
            if name:
                functions.append(dict(language=language, filename=filename, function_name=name.text.decode(),
                                      start_line=node.start_point.row + 1, end_line=node.end_point.row + 1,
                                      source=node.text.decode()))
        if node.is_error or node.is_missing:
            rule, category, message, fix = "SYN", "Syntax error", "Invalid or missing syntax.", "Review the indicated statement."
        elif node.type == "if_statement":
            body = node.child_by_field_name("consequence")
            if body is None or body.text.strip() != b";":
                continue
            rule, category = "EMPTY-IF", "Quality warning"
            message, fix = "Conditional body is an empty statement.", "Check the semicolon and place the intended work inside the branch."
        else:
            continue
        findings.append(dict(line=node.start_point.row+1, rule=f"{language}-{rule}", category=category,
                             message=message, fix=fix, evidence=node.text[:160].decode(errors="replace") or node.type,
                             origin=f"{language} tree-sitter parser"))
    status = "syntax_error" if root.has_error else "complete" if functions else "no_functions"
    return dict(findings=findings, metrics=[], growth=[], notices=[]), root.has_error, dict(
        functions=functions, status=status, message=f"{len(functions)} functions extracted ({status}).")
