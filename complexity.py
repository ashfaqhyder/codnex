"""Conservative AST-based growth estimates for common Python patterns."""
import ast
from collections import Counter

ONE = frozenset({()})
SEQUENCE_LITERALS = (ast.List, ast.Tuple)
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def product(left, right):
    if len(left) * len(right) > 512:
        raise Unsupported("Too many independent growth terms.")
    return frozenset(tuple(sorted(a + b, key=lambda term: (term.startswith("log "), term))) for a in left for b in right)


def big_o(terms):
    if len(terms) > 512:
        raise Unsupported("Too many independent growth terms.")
    dominant = [
        term for term in terms
        if not any(term != other and Counter(term) <= Counter(other) for other in terms)
    ]
    rendered = []
    for term in sorted(dominant):
        rendered.append(" · ".join(
            factor if count == 1 else f"{factor}^{count}"
            for factor, count in Counter(term).items()
        ) or "1")
    return "O(" + " + ".join(rendered or ["1"]) + ")"


class Unsupported(Exception):
    pass


class Estimate:
    def __init__(self, name, parameters, bindings):
        self.name = name
        self.parameters = parameters
        self.bindings = bindings
        self.invalid_sizes = set()
        self.halving_loops = {}
        self.notes = set()
        self.uncertain_space = set()

    def size(self, node, *, numeric=False):
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)) and not any(
            isinstance(value, ast.Starred) for value in node.elts
        ):
            return ONE
        if isinstance(node, ast.Constant) and type(node.value) in (str, bytes, int):
            return ONE
        if (isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd))
                and isinstance(node.operand, ast.Constant) and type(node.operand.value) is int):
            return ONE
        if isinstance(node, ast.Name) and node.id in self.parameters and node.id not in self.invalid_sizes:
            label = node.id if numeric else f"n_{node.id}"
            meaning = "magnitude" if numeric else "length"
            self.notes.add(f"{label} = {meaning} of {node.id}")
            return frozenset({(label,)})
        if self.builtin(node, "len") and len(node.args) == 1:
            return self.size(node.args[0])
        raise Unsupported(f"Input size unresolved at line {node.lineno}.")

    def builtin(self, node, name):
        return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == name and name not in self.bindings and not node.keywords)

    def iterations(self, node):
        if self.builtin(node, "range"):
            if len(node.args) in (1, 2, 3):
                step = node.args[2] if len(node.args) == 3 else ast.Constant(1)
                if isinstance(step, ast.Constant) and type(step.value) is int and step.value:
                    return frozenset().union(*(self.size(arg, numeric=True) for arg in node.args[:2]))
        return self.size(node)

    def sequence(self, nodes, repeat):
        time, space = set(ONE), set(ONE)
        for node in nodes:
            cost, storage = self.visit(node, repeat)
            time.update(cost)
            space.update(storage)
        return frozenset(time), frozenset(space)

    def visit(self, node, repeat=ONE):
        if isinstance(node, ast.While) and node in self.halving_loops:
            name = self.halving_loops[node]
            self.notes.add(f"{name} = initial value of {name}")
            self.notes.add(f"Line {node.lineno} repeatedly divides {name} by a constant")
            return frozenset({(f"log {name}",)}), ONE
        if isinstance(node, (*SCOPES, ast.While, ast.AsyncFor, ast.With, ast.AsyncWith,
                             ast.Await, ast.Yield, ast.YieldFrom, ast.Import, ast.ImportFrom,
                             ast.Global, ast.Nonlocal, ast.GeneratorExp, ast.Dict, ast.DictComp, ast.SetComp, ast.Set, ast.Starred)):
            raise Unsupported(f"{type(node).__name__} requires manual analysis at line {node.lineno}.")
        if isinstance(node, ast.For):
            count = self.iterations(node.iter)
            self.notes.add(f"Line {node.lineno} loops over its input bound")
            body_time, body_space = self.sequence(node.body, product(repeat, count))
            tail_time, tail_space = self.sequence(node.orelse, repeat)
            if not self.builtin(node.iter, "range"):
                self.visit(node.iter, repeat)
            return product(count, body_time) | tail_time, body_space | tail_space
        if isinstance(node, ast.ListComp):
            count, time, space = ONE, ONE, ONE
            for generator in node.generators:
                if generator.is_async:
                    raise Unsupported(f"Async comprehension at line {node.lineno}.")
                count = product(count, self.iterations(generator.iter))
                filter_time, filter_space = self.sequence(generator.ifs, product(repeat, count))
                time |= product(count, filter_time)
                space |= filter_space
            self.notes.add(f"Line {node.lineno} builds a list from the comprehension")
            value_time, value_space = self.visit(node.elt, product(repeat, count))
            return time | product(count, value_time), space | product(repeat, count) | value_space
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            for sequence, multiplier in ((node.left, node.right), (node.right, node.left)):
                if isinstance(sequence, SEQUENCE_LITERALS) or (
                    isinstance(sequence, ast.Constant) and type(sequence.value) in (str, bytes)
                ):
                    count = self.size(multiplier, numeric=True)
                    time, space = self.visit(sequence, repeat)
                    self.notes.add(f"Line {node.lineno} allocates a repeated sequence")
                    return time | count, space | product(repeat, count)
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id == self.name:
                raise Unsupported(f"Recursive call at line {node.lineno}. Analyze the recurrence and stack depth.")
            if self.builtin(node, "len") and len(node.args) == 1:
                self.iterations(node.args[0])
                return ONE, ONE
            if len(node.args) == 1:
                for name in ("list", "tuple", "sorted", "sum", "min", "max"):
                    if self.builtin(node, name):
                        count = self.iterations(node.args[0]) if name != "sorted" else self.size(node.args[0])
                        self.notes.add(f"Line {node.lineno} uses {name} over its input")
                        if name == "sorted":
                            logarithms = frozenset({tuple(f"log {factor}" for factor in term)
                                                    for term in count})
                            return product(count, logarithms), product(repeat, count)
                        return count, product(repeat, count) if name in {"list", "tuple"} else ONE
            if (isinstance(node.func, ast.Attribute) and node.func.attr == "append"
                    and isinstance(node.func.value, ast.Name) and len(node.args) == 1
                    and not node.keywords):
                if node.func.value.id not in self.empty_lists:
                    raise Unsupported(f"List receiver unresolved at line {node.lineno}.")
                time, space = self.visit(node.args[0], repeat)
                if space != ONE:
                    self.uncertain_space.add(f"Growing nested values at line {node.lineno}.")
                self.notes.add(f"Line {node.lineno} can add one element per iteration")
                return time, repeat | space
            raise Unsupported(f"Call cost unresolved at line {node.lineno}.")
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
            count = self.size(node.value)
            visit_time, visit_space = self.sequence(ast.iter_child_nodes(node.slice), repeat)
            return count | visit_time, product(repeat, count) | visit_space
        if isinstance(node, ast.Compare) and any(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops):
            time, space = self.sequence(ast.iter_child_nodes(node), repeat)
            for op, comparator in zip(node.ops, node.comparators):
                if isinstance(op, (ast.In, ast.NotIn)):
                    time |= self.size(comparator)
            return time, space
        if isinstance(node, (ast.Attribute, ast.JoinedStr)) or (
            isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Pow, ast.MatMult))
        ):
            raise Unsupported(f"Operation requires manual analysis at line {getattr(node, 'lineno', '?')}.")
        return self.sequence(ast.iter_child_nodes(node), repeat)


def halving_parameter(loop, parameters, stores):
    """Recognize a loop whose only operation shrinks a numeric parameter."""
    if not isinstance(loop, ast.While) or loop.orelse or len(loop.body) != 1:
        return None
    test, update = loop.test, loop.body[0]
    if not (isinstance(update, ast.AugAssign) and isinstance(update.op, ast.FloorDiv)
            and isinstance(update.target, ast.Name) and isinstance(update.value, ast.Constant)
            and type(update.value.value) is int and update.value.value >= 2):
        return None
    name = update.target.id
    if (name in parameters and stores[name] == 1 and isinstance(test, ast.Compare)
            and isinstance(test.left, ast.Name) and test.left.id == name
            and len(test.ops) == 1 and isinstance(test.ops[0], ast.Gt)
            and isinstance(test.comparators[0], ast.Constant)
            and type(test.comparators[0].value) is int and test.comparators[0].value >= 0):
        return name
    return None


def growth_estimates(tree):
    rows = []
    global_bindings = {node.id for node in ast.walk(tree)
                       if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}
    global_bindings.update(node.name for node in ast.walk(tree) if isinstance(node, SCOPES[:-1]))
    global_bindings.update(alias.asname or alias.name.split(".")[0]
                           for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
                           for alias in node.names)
    for node in sorted(ast.walk(tree), key=lambda item: getattr(item, "lineno", 0)):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        parameters = {arg.arg for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)}
        stores = Counter(child.id for statement in node.body for child in ast.walk(statement)
                         if isinstance(child, ast.Name) and isinstance(child.ctx, (ast.Store, ast.Del)))
        variadics = {arg.arg for arg in (node.args.vararg, node.args.kwarg) if arg is not None}
        estimator = Estimate(node.name, parameters, global_bindings | parameters | variadics | stores.keys())
        estimator.invalid_sizes = stores.keys()
        estimator.halving_loops = {
            statement: parameter for statement in node.body
            if (parameter := halving_parameter(statement, parameters, stores)) is not None
        }
        estimator.empty_lists = {
            target.id for statement in node.body if isinstance(statement, ast.Assign)
            and isinstance(statement.value, ast.List) and not statement.value.elts
            for target in statement.targets if isinstance(target, ast.Name) and stores[target.id] == 1
        }
        try:
            time, space = estimator.sequence(node.body, ONE)
            time_label = big_o(time)
            space_label = "Undetermined" if estimator.uncertain_space else big_o(space)
            detail = "; ".join(sorted(estimator.notes | estimator.uncertain_space))
        except Unsupported as error:
            time_label = space_label = "Undetermined"
            detail = str(error)
        rows.append({"Function": node.name, "Line": node.lineno, "Time": time_label,
                     "Extra space": space_label, "Explanation": detail or "Fixed-size work and storage."})
    return rows
