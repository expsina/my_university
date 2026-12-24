import argparse
import ast
import cProfile
from pathlib import Path
from time import perf_counter


def transpose(a):
    n, m = len(a), len(a[0])
    b = [[0]*n for _ in range(m)]
    for col in range(0, m, 16):
        for row in range(0, n, 16):
            for j in range(col, min(col+16, m)):
                for i in range(row, min(row+16, n)):
                    b[j][i] = a[i][j]
    return b


def pairs(a, target):
    result = []
    for i in range(len(a)):
        need = target - a[i]
        j = i + 1
        while j+1 < len(a):
            if a[j] == need:
                result.append((a[i], a[j]))
            if a[j+1] == need:
                result.append((a[i], a[j+1]))
            j += 2
        if j < len(a) and a[j] == need:
            result.append((a[i], a[j]))
    return result


def blur(image):
    n, m = len(image), len(image[0])
    rows = [[0]*m for _ in range(n+2)]
    for i in range(n):
        line = [0] + image[i] + [0]
        for j in range(m):
            rows[i+1][j] = line[j] + 2*line[j+1] + line[j+2]
    result = [[0]*m for _ in range(n)]
    for i in range(n):
        for j in range(m):
            result[i][j] = (rows[i][j] + 2*rows[i+1][j] + rows[i+2][j])/16
    return result


class LoopGPT(ast.NodeTransformer):
    depth = 0

    def visit_For(self, loop):
        self.depth += 1
        if isinstance(loop, ast.For):
            var = ast.unparse(loop.target)
            header = var + " in " + ast.unparse(loop.iter)
        else:
            header = ast.unparse(loop.test)
            var = next((x.id for x in ast.walk(loop.test) if isinstance(x, ast.Name)), "")
        print(loop.lineno, self.depth, header)
        reads, writes = {}, {}
        for node in ast.walk(loop):
            if isinstance(node, ast.Subscript):
                index = ast.unparse(node.slice)
                name = ast.unparse(node.value)
                if isinstance(node.value, ast.Subscript) and index != var and var in name:
                    print("Обход столбца. Проверить перестановку (1–2×), важен порядок записи")
                if index in (var, var+" - 1", var+" + 1"):
                    shift = {var: 0, var+" - 1": -1, var+" + 1": 1}[index]
                    table = writes if isinstance(node.ctx, ast.Store) else reads
                    table.setdefault(name, set()).add(shift)
            if isinstance(node, ast.BinOp) and not any(
                isinstance(x, ast.Name) and x.id == var for x in ast.walk(node)
            ):
                print(node.lineno, "Проверить вынос выражения (до 2×), операнды должны быть постоянны")
        for name in reads.keys() & writes.keys():
            for w in writes[name]:
                for r in reads[name]:
                    if w > r:
                        print(name, "RAW, сохранить порядок (1×), иначе изменится результат")
                    if w < r:
                        print(name, "WAR, попробовать копию (1–2×), потребуется память")
        self.generic_visit(loop)
        self.depth -= 1
        return loop

    visit_While = visit_For

    def visit_BinOp(self, node):
        self.generic_visit(node)
        if not self.depth:
            return node
        a, b = node.left, node.right
        if isinstance(a, ast.Constant) and isinstance(b, ast.Constant):
            if type(a.value) is int and type(b.value) is int:
                if isinstance(node.op, ast.Mult):
                    return ast.Constant(a.value * b.value)
                if isinstance(node.op, ast.Add):
                    return ast.Constant(a.value + b.value)
        if not self.safe and isinstance(node.op, ast.Mult) and isinstance(b, ast.Constant) and b.value == 1:
            return a
        return node


def kmeans(points, fast):
    centers = points[:4]
    squares = [x*x + y*y for x,y in points] if fast else []
    for iteration in range(100):
        clusters = [[], [], [], []]
        if fast:
            distances = []
            for x, y in centers:
                norm = x*x + y*y
                distances.append([squares[i] + norm - 2*(x*u + y*v)
                                  for i, (u,v) in enumerate(points)])
            for i, row in enumerate(zip(*distances)):
                clusters[row.index(min(row))].append(i)
        else:
            for i, point in enumerate(points):
                best = float("inf")
                for j, center in enumerate(centers):
                    distance = 0
                    for d in range(2):
                        diff = point[d] - center[d]
                        distance += diff*diff
                    if distance < best:
                        best, label = distance, j
                clusters[label].append(i)
        new = centers.copy()
        for j, ids in enumerate(clusters):
            if ids:
                new[j] = [sum(points[i][d] for i in ids)/len(ids) for d in range(2)]
        if centers == new:
            break
        centers = new
    return centers, clusters, iteration+1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", nargs="?", choices=["analyze"])
    parser.add_argument("--file", type=Path)
    parser.add_argument("--function")
    parser.add_argument("--safe", action="store_true")
    args = parser.parse_args()
    if args.action:
        if not args.file:
            parser.error("Нужен --file")
        tree = ast.parse(args.file.read_text())
        analyzer = LoopGPT()
        analyzer.safe = args.safe
        targets = [tree] if not args.function else [
            f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and f.name == args.function]
        if not targets:
            parser.error("Функция не найдена")
        for node in targets:
            analyzer.visit(node)
        comment = "# В циклах заранее вычислены суммы и произведения целых констант.\n"
        if not args.safe:
            comment += "# Убрано умножение на 1. Проверить типы и перегрузку операторов.\n"
        output = args.file.with_stem(args.file.stem + "_optimized")
        output.write_text(comment + ast.unparse(tree) + "\n")
        print(output)
        raise SystemExit

    import numpy as np
    from scipy.signal import convolve2d
    from memory_profiler import memory_usage
    from line_profiler import LineProfiler

    rng = np.random.default_rng(42)
    a = rng.integers(0, 10, (35, 29)).tolist()
    assert transpose(a) == np.array(a).T.tolist()
    for line in a + [a[0][:-1]]:
        assert pairs(line, 9) == [(x,y) for i,x in enumerate(line) for y in line[i+1:] if x+y == 9]
    kernel = np.outer([1,2,1], [1,2,1])/16
    np.testing.assert_allclose(blur(a), convolve2d(a, kernel, mode="same"))

    points = rng.random((3000, 2)).tolist()
    for fast in [False, True]:
        start = perf_counter()
        result = kmeans(points, fast)
        elapsed = perf_counter()-start
        if not fast:
            original = result
        assert original == result
        memory = memory_usage((kmeans, (points, fast)), interval=0.005, max_iterations=1)
        print(fast, result[2], elapsed, max(memory), max(memory)-min(memory))
    profile = cProfile.Profile()
    profile.runcall(kmeans, points, False)
    profile.print_stats("time")
    lines = LineProfiler(kmeans)
    lines.runcall(kmeans, points, False)
    for key, stats in lines.get_stats().timings.items():
        total = sum(t for _, _, t in stats)
        print("Строки и доля времени", [(i, round(100*t/total, 1)) for i, _, t in stats if t > total*0.08])
