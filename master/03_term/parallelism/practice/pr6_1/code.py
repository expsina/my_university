import argparse
import ast
from dataclasses import dataclass
from itertools import combinations
from textwrap import dedent


@dataclass(frozen=True)
class Access:
    array: str
    offsets: tuple[int, ...]
    statement: int
    write: bool


@dataclass(frozen=True)
class Dependency:
    source: Access
    sink: Access
    distance: tuple[int, ...]

    @property
    def kind(self):
        if not self.source.write:
            return "Anti"
        return "Output" if self.sink.write else "Flow"

    @property
    def direction(self):
        return tuple("<" if d > 0 else ">" if d < 0 else "=" for d in self.distance)


def offset(index, variable):
    if isinstance(index, ast.Name) and index.id == variable:
        return 0
    if isinstance(index, ast.BinOp) and isinstance(index.op, (ast.Add, ast.Sub)):
        if isinstance(index.left, ast.Name) and index.left.id == variable:
            value = ast.literal_eval(index.right)
            if type(value) is int:
                return value if isinstance(index.op, ast.Add) else -value
    raise ValueError(f"Ожидается индекс {variable} с целым смещением")


def access(node, variables, statement):
    write = isinstance(node.ctx, ast.Store)
    indices = []
    while isinstance(node, ast.Subscript):
        indices.append(node.slice)
        node = node.value
    if not isinstance(node, ast.Name) or len(indices) != len(variables):
        raise ValueError("Ожидается один индекс на каждую ось")
    return Access(node.id, tuple(offset(i, v) for i, v in zip(reversed(indices), variables)),
                  statement, write)


def reads(node, variables, statement):
    if isinstance(node, ast.Subscript):
        yield access(node, variables, statement)
    elif isinstance(node, ast.BinOp) and isinstance(
        node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod)
    ):
        yield from reads(node.left, variables, statement)
        yield from reads(node.right, variables, statement)
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        yield from reads(node.operand, variables, statement)
    elif not isinstance(node, ast.Name) and (
        not isinstance(node, ast.Constant) or type(node.value) not in (int, float)
    ):
        raise ValueError("В выражениях поддерживается простая арифметика")


def bound(node, sizes):
    if isinstance(node, ast.Name):
        return sizes[node.id]
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
        left, right = bound(node.left, sizes), bound(node.right, sizes)
        return left + right if isinstance(node.op, ast.Add) else left - right
    value = ast.literal_eval(node)
    if type(value) is not int:
        raise ValueError("Ожидается целая граница range")
    return value


class NestedLoopAnalyzer:
    def __init__(self, source):
        self.source = dedent(source)
        self.variables = []
        self.limits = []
        body = ast.parse(self.source).body
        while len(body) == 1 and isinstance(body[0], ast.For):
            loop = body[0]
            args = loop.iter
            if (not isinstance(loop.target, ast.Name) or loop.orelse
                    or not isinstance(args, ast.Call) or args.keywords
                    or not isinstance(args.func, ast.Name) or args.func.id != "range"
                    or len(args.args) not in (1, 2)):
                raise ValueError("Поддерживаются циклы for по range с шагом 1")
            self.variables.append(loop.target.id)
            self.limits.append((ast.Constant(0), *args.args) if len(args.args) == 1 else args.args)
            body = loop.body
        if not self.variables or len(set(self.variables)) != len(self.variables):
            raise ValueError("Ожидается гнездо с различными переменными цикла")
        for limits in self.limits:
            for node in limits:
                names = {name.id for name in ast.walk(node) if isinstance(name, ast.Name)}
                if names.intersection(self.variables):
                    raise ValueError("Границы гнезда должны быть независимы от индексов циклов")
                bound(node, dict.fromkeys(names, 0))

        self.statements = body
        self.accesses = []
        for number, line in enumerate(body):
            if (not isinstance(line, ast.Assign) or len(line.targets) != 1
                    or not isinstance(line.targets[0], ast.Subscript)):
                raise ValueError("Ожидается простое присваивание элементу массива")
            self.accesses.extend(reads(line.value, self.variables, number))
            self.accesses.append(access(line.targets[0], self.variables, number))
        self.accesses = list(dict.fromkeys(self.accesses))

    def bounds(self, sizes):
        return [(bound(start, sizes), bound(stop, sizes)) for start, stop in self.limits]

    def dependencies(self, sizes=None):
        bounds = self.bounds(sizes) if sizes is not None else None
        zero = (0,) * len(self.variables)
        for source, sink in combinations(self.accesses, 2):
            if source.array != sink.array or not (source.write or sink.write):
                continue
            distance = tuple(a - b for a, b in zip(source.offsets, sink.offsets))
            if bounds is not None and any(stop - start <= abs(d)
                                          for (start, stop), d in zip(bounds, distance)):
                continue
            if distance < zero:
                source, sink = sink, source
                distance = tuple(-d for d in distance)
            yield Dependency(source, sink, distance)


TASKS = (
    """
    for i in range(1, n):
        for j in range(1, m):
            a[i][j] = a[i-1][j] + b[i][j-1]
    """,
    """
    for i in range(n-1):
        for j in range(m-1):
            a[i][j] = a[i+1][j+1] * 2 + i * j
    """,
    """
    for i in range(1, n):
        for j in range(1, m):
            x[i][j] = y[i-1][j] + z[i][j-1]
            y[i][j] = x[i][j] * 2 + j
            z[i][j] = y[i][j-1] + x[i-1][j]
    """,
)


def demo(color=False):
    for number, source in enumerate(TASKS, 1):
        dependencies = list(NestedLoopAnalyzer(source).dependencies({"n": 3, "m": 3}))
        assert len(dependencies) == (1, 1, 5)[number - 1]
        print(f"Задача {number} · тип | массив | операторы | расстояние | направление")
        for dep in dependencies:
            kind = dep.kind
            if color:
                kind = f"\x1b[{33 if kind == 'Anti' else 34}m{kind}\x1b[0m"
            pair = f"S{dep.source.statement + 1}→S{dep.sink.statement + 1}"
            print(f"{kind:6}  {dep.source.array}  {pair}  {dep.distance}  {dep.direction}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=("analysis", "convolution", "all"),
                        nargs="?", default="all")
    parser.add_argument("--color", action="store_true")
    args = parser.parse_args()
    if args.task in ("analysis", "all"):
        demo(args.color)
    if args.task in ("convolution", "all"):
        from pr5_2.code import benchmark_convolution

        benchmark_convolution()
