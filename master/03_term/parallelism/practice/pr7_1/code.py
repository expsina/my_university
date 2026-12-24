import ast
import sys
from pathlib import Path
from timeit import repeat


def doctor(file):
    tree = ast.parse(Path(file).read_text())
    loops = [n for n in ast.walk(tree) if isinstance(n, (ast.For, ast.While))]
    for loop in sorted(loops, key=lambda n: n.lineno):
        print(f"Строки {loop.lineno}–{loop.end_lineno}")
        writes, reads = {}, {}
        for node in ast.walk(loop):
            if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
                table = writes if isinstance(node.ctx, ast.Store) else reads
                table.setdefault(node.value.id, []).append((ast.unparse(node.slice), node.lineno))
            if isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
                if isinstance(loop, ast.While) and node.target.id in ast.unparse(loop.test).split():
                    print("Счётчик", node.target.id, "определяет завершение цикла")
                else:
                    print("Накопление", node.target.id, "— проверить возможность редукции")
        for name in writes.keys() & reads.keys():
            for index, line in writes[name]:
                for other, pos in reads[name]:
                    if index != other or line != pos:
                        print(name, index, line, "и", other, pos, "— проверить порядок")
        if len(writes) > 1 and not writes.keys() & reads.keys():
            print("Можно разделить независимые записи", *writes)
        if sum(isinstance(n, ast.BinOp) for n in ast.walk(loop)) >= 2:
            print("Для числового цикла проверить @njit")

    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if not isinstance(body, list):
            continue
        for a, b in zip(body, body[1:]):
            if not isinstance(a, ast.For) or not isinstance(b, ast.For):
                continue
            if ast.unparse(a.iter) != ast.unparse(b.iter) or ast.unparse(a.target) != ast.unparse(b.target):
                continue
            left = [x for x in ast.walk(a) if isinstance(x, ast.Subscript)]
            right = [x for x in ast.walk(b) if isinstance(x, ast.Subscript)]
            conflicts = [(x,y) for x in left for y in right
                         if ast.unparse(x.value) == ast.unparse(y.value)
                         and (isinstance(x.ctx, ast.Store) or isinstance(y.ctx, ast.Store))]
            if any(ast.unparse(x.slice) != ast.unparse(y.slice) for x,y in conflicts):
                print(a.lineno, b.lineno, "— разные индексы, не сливать без проверки")
            elif conflicts:
                print(a.lineno, b.lineno, "— кандидаты на слияние при независимых итерациях")


def original(x, y, z):
    for i in range(1, len(x)):
        x[i] = y[i-1] * 2
        y[i] = z[i] + x[i]
        z[i] = x[i-1] - y[i]
        if i % 10 == 0:
            print(i, x[i], y[i])
    return x, y, z


def split(x, y, z):
    for i in range(1, len(x)):
        x[i] = y[i-1] * 2
        y[i] = z[i] + x[i]
    for i in range(1, len(x)):
        z[i] = x[i-1] - y[i]
    for i in range(10, len(x), 10):
        print(i, x[i], y[i])
    return x, y, z


if __name__ == "__main__":
    if len(sys.argv) > 1:
        doctor(sys.argv[1])
        sys.exit()

    import numpy as np
    from scipy.ndimage import gaussian_filter
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    assert original([1]*21, [2]*21, list(range(21))) == split([1]*21, [2]*21, list(range(21)))
    data = [-2, 1, 3, 5]
    result = []
    total = 0
    for i in range(len(data)):
        data[i] = max(0, data[i])
        result.append(data[i]**2)
        total += int(result[i] > 4)
    assert result == [0, 1, 9, 25] and total == 2

    rng = np.random.default_rng(42)
    speed = []
    for n in [32, 256, 1024]:
        image = rng.random((n, n, 3))
        def separate():
            return np.stack([gaussian_filter(image[:,:,i], 1) for i in range(3)], axis=2)

        def together():
            return gaussian_filter(image, 1, axes=(0, 1))

        np.testing.assert_allclose(separate(), together())
        t1 = np.median(repeat(separate, number=1, repeat=5))
        t2 = np.median(repeat(together, number=1, repeat=5))
        print(n, t1, t2, t1/t2)
        speed.append(t1/t2)
    plt.bar(["32", "256", "1024"], speed)
    plt.axhline(1, color="black", linestyle="--")
    plt.xlabel("Сторона изображения, пиксели")
    plt.ylabel("Ускорение обработки RGB")
    plt.savefig(Path(__file__).with_name("speedup.png"))
