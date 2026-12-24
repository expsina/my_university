import argparse
import ast
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from multiprocessing import get_context
from pathlib import Path
from textwrap import indent

import numpy as np

from pr5_2.code import blocks, measure
from pr6_1.code import NestedLoopAnalyzer


def diagonal_original(n, m):
    a = np.zeros((n, m), dtype=np.int64)
    for i in range(1, n):
        for j in range(1, m):
            a[i, j] = a[i-1, j-1] + 1
    return a


def diagonal_independent(n, m):
    return np.minimum(np.arange(n)[:, None], np.arange(m)[None, :])


def apply_filter(job):
    from scipy.signal import convolve2d

    matrix, kernel = job
    return convolve2d(matrix, kernel, mode="same", boundary="fill")


def filter_batch(jobs, workers):
    with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
        return list(pool.map(apply_filter, jobs))


def benchmark_filter():
    rng = np.random.default_rng(42)
    kernel = np.full((9, 9), 1.0 / 81)
    jobs = [(rng.random((512, 512)), kernel) for _ in range(32)]
    serial, serial_time = measure(lambda: [apply_filter(job) for job in jobs])
    print(f"Фильтрация без пула: {serial_time:.3f} с")
    print("Процессы | секунды | ускорение | эффективность")
    processes = (1, 2, 4, 8)
    speedups = []
    for workers in processes:
        result, elapsed = measure(filter_batch, jobs, workers)
        for actual, expected in zip(result, serial, strict=True):
            np.testing.assert_array_equal(actual, expected)
        if workers == 1:
            baseline = elapsed
        speedups.append(baseline / elapsed)
        print(f"{workers} {elapsed:.6f} {speedups[-1]:.4f} "
              f"{speedups[-1]/workers:.4f}", flush=True)

    from matplotlib.figure import Figure

    fig = Figure(figsize=(7.1, 4.3), layout="constrained")
    ax = fig.subplots()
    ax.plot(processes, processes, "--", color="#6a7382", label="Идеальное ускорение")
    ax.plot(processes, speedups, "o-", color="#145ba9", label="Измеренное ускорение")
    ax.set(title="Масштабирование фильтрации 32 матриц",
           xlabel="Число рабочих процессов", ylabel="Ускорение $T_1/T_p$",
           xticks=processes, ylim=(0, 8.6))
    ax.grid(axis="y", alpha=0.25)
    ax.legend(loc="upper left")
    fig.savefig(Path(__file__).with_name("speedup.png"), dpi=180)


def nlm_image(image, search_window, patch_size, h):
    image = np.asarray(image, dtype=np.float64)
    if image.ndim != 2 or not image.size:
        raise ValueError("Ожидается непустое двумерное изображение")
    if search_window < 1 or search_window % 2 == 0 or patch_size < 1 or patch_size % 2 == 0:
        raise ValueError("Размеры окна поиска и патча должны быть положительными и нечётными")
    if not np.isfinite(h) or h <= 0:
        raise ValueError("Параметр h должен быть положительным и конечным")
    return image


def nlm_original(image, search_window, patch_size, h):
    image = nlm_image(image, search_window, patch_size, h)
    radius, patch = search_window // 2, patch_size // 2
    height, width = image.shape
    padded = np.pad(image, patch, mode="reflect")
    output = np.empty_like(image)
    for i in range(height):
        for j in range(width):
            reference = padded[i:i+patch_size, j:j+patch_size]
            numerator = denominator = 0.0
            for y in range(max(0, i-radius), min(height, i+radius+1)):
                for x in range(max(0, j-radius), min(width, j+radius+1)):
                    candidate = padded[y:y+patch_size, x:x+patch_size]
                    distance = np.mean((reference - candidate) ** 2)
                    weight = np.exp(-distance / h**2)
                    numerator += weight * image[y, x]
                    denominator += weight
            output[i, j] = numerator / denominator
    return output


def nlm_offset_group(job):
    image, padded, patch_size, h, offsets = job
    from scipy.signal import convolve2d

    height, width = image.shape
    extra = patch_size - 1
    kernel = np.full((patch_size, patch_size), 1.0 / patch_size**2)
    numerator, denominator = np.zeros_like(image), np.zeros_like(image)
    for dy, dx in offsets:
        top, bottom = max(0, -dy), min(height, height-dy)
        left, right = max(0, -dx), min(width, width-dx)
        if top >= bottom or left >= right:
            continue
        reference = padded[top:bottom+extra, left:right+extra]
        candidate = padded[top+dy:bottom+dy+extra, left+dx:right+dx+extra]
        distance = convolve2d((reference - candidate) ** 2, kernel, mode="valid")
        weight = np.exp(-distance / h**2)
        numerator[top:bottom, left:right] += weight * image[top+dy:bottom+dy, left+dx:right+dx]
        denominator[top:bottom, left:right] += weight
    return numerator, denominator


def nlm_optimized(image, search_window, patch_size, h, workers=1):
    image = nlm_image(image, search_window, patch_size, h)
    if workers < 1:
        raise ValueError("Число процессов должно быть положительным")
    radius = search_window // 2
    padded = np.pad(image, patch_size // 2, mode="reflect")
    offsets = list(product(range(-radius, radius+1), repeat=2))
    jobs = [(image, padded, patch_size, h, offsets[a:b])
            for a, b in blocks(len(offsets), workers)]
    if workers == 1:
        numerator, denominator = nlm_offset_group(jobs[0])
    else:
        with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
            parts = list(pool.map(nlm_offset_group, jobs))
        numerator = sum(part[0] for part in parts)
        denominator = sum(part[1] for part in parts)
    return numerator / denominator


def benchmark_nlm():
    print("NLM · размер | исходная | NumPy/SciPy | 4 процесса | отклонение | MSE до | MSE после")
    rng = np.random.default_rng(17)
    for size in (48, 96):
        clean = np.full((size, size), 0.25)
        clean[:, size//2:] = 0.75
        noisy = np.clip(clean + rng.normal(0, 0.08, clean.shape), 0, 1)
        args = noisy, 5, 3, 0.15
        expected, serial_time = measure(nlm_original, *args)
        optimized, vector_time = measure(nlm_optimized, *args)
        parallel, parallel_time = measure(nlm_optimized, *args, 4)
        np.testing.assert_allclose(optimized, expected, rtol=1e-12, atol=1e-12)
        np.testing.assert_allclose(parallel, expected, rtol=1e-12, atol=1e-12)
        print(f"{size} {serial_time:.6f} {vector_time:.6f} {parallel_time:.6f} "
              f"{np.max(np.abs(parallel-expected)):.2e} "
              f"{np.mean((noisy-clean)**2):.5f} {np.mean((parallel-clean)**2):.5f}",
              flush=True)


def execute_block(source, arrays, bounds, writes):
    exec(source, {"__builtins__": {"range": range}}, {**arrays, "_loop_bounds": bounds})
    return [arrays[name][region].copy() for name, region in writes]


class AdvancedLoopOptimizer:
    def __init__(self, source):
        self.loop = NestedLoopAnalyzer(source)
        if any(isinstance(node, ast.Name) and node.id.startswith("_loop_")
               for node in ast.walk(ast.parse(self.loop.source))):
            raise ValueError("Префикс _loop_ зарезервирован")
        self.dependencies = list(self.loop.dependencies())

    def plan(self, strategy):
        phases = [list(range(len(self.loop.statements)))]
        axes = list(range(len(self.loop.variables)))
        carried = [dep for dep in self.dependencies if any(dep.distance)]
        snapshots = set()

        if strategy == "distribution":
            if any(d.source.statement > d.sink.statement for d in self.dependencies) or any(
                d.source.statement == d.sink.statement for d in carried
            ):
                raise ValueError("Разделение нарушает зависимость")
            phases = [[number] for number in phases[0]]
        elif strategy == "interchange":
            if len(axes) < 2 or any(d.distance[1] for d in carried):
                raise ValueError("Столбцы должны быть независимы для перестановки")
            axes[0], axes[1] = axes[1], axes[0]
        elif strategy == "blocking":
            if carried:
                raise ValueError("Блокирование требует независимых итераций")
        elif strategy == "snapshot":
            snapshots = {d.source.array for d in self.dependencies if d.kind == "Anti"}
            if not snapshots or any(d.kind != "Anti" for d in carried) or any(
                d.kind == "Flow" and d.source.array in snapshots for d in self.dependencies
            ):
                raise ValueError("Снимок не устраняет все зависимости")
        else:
            raise ValueError(f"Неизвестная стратегия: {strategy}")
        return phases, axes, snapshots

    def generate_parallel_code(self, strategy):
        phases, axes, snapshots = self.plan(strategy)
        for phase in phases:
            statements = []
            for number in phase:
                statement = ast.parse(ast.unparse(self.loop.statements[number])).body[0]
                for node in ast.walk(statement.value):
                    if isinstance(node, ast.Name) and node.id in snapshots:
                        node.id = f"_loop_old_{node.id}"
                statements.append(ast.unparse(statement))
            source = "\n".join(statements)
            for axis in reversed(axes):
                variable = self.loop.variables[axis]
                source = f"for {variable} in range(*_loop_bounds[{axis}]):\n" + indent(source, "    ")
            yield source

    def run(self, data, strategy=None, workers=4, tile=32):
        if workers < 1 or tile < 1:
            raise ValueError("Число процессов и размер блока должны быть положительными")
        names = {a.array for a in self.loop.accesses}
        scope = {name: np.asarray(value).copy() if name in names else value
                 for name, value in data.items()}
        bounds = self.loop.bounds(scope)
        if any(start >= stop for start, stop in bounds):
            return scope
        for access in self.loop.accesses:
            array = scope[access.array]
            if array.ndim != len(bounds) or any(
                start + delta < 0 or stop + delta > length
                for (start, stop), delta, length in zip(bounds, access.offsets, array.shape)
            ):
                raise ValueError(f"Выход за границы массива {access.array}")

        if strategy is None:
            exec(self.loop.source, {"__builtins__": {"range": range}}, scope)
            return scope

        phases, axes, snapshots = self.plan(strategy)
        worker_scope = {**scope, **{f"_loop_old_{name}": scope[name].copy() for name in snapshots}}
        splits = [[(start, stop)] for start, stop in bounds]
        if strategy == "blocking":
            splits = [[(a, min(a + tile, stop)) for a in range(start, stop, tile)]
                      for start, stop in bounds]
        else:
            axis = axes[0]
            start, stop = bounds[axis]
            splits[axis] = [(start+a, start+b) for a, b in blocks(stop-start, workers)]
        boxes = list(product(*splits))

        with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
            for phase, source in zip(phases, self.generate_parallel_code(strategy)):
                targets = dict.fromkeys((a.array, a.offsets) for a in self.loop.accesses
                                        if a.write and a.statement in phase)
                writes = [
                    [(name, tuple(slice(a+d, b+d) for (a, b), d in zip(box, offsets)))
                     for name, offsets in targets]
                    for box in boxes
                ]
                futures = [pool.submit(execute_block, source, worker_scope, box, regions)
                           for box, regions in zip(boxes, writes)]
                updates = [future.result() for future in futures]
                for regions, values in zip(writes, updates):
                    for (name, region), value in zip(regions, values):
                        scope[name][region] = value
        return scope


def benchmark_optimizer():
    n, m = 128, 160
    data = {"n": n, "m": m, "a": np.arange(n*m).reshape(n, m),
            "b": np.zeros((n, m), dtype=int), "c": np.zeros((n, m), dtype=int)}
    pipeline = """
        for i in range(1, n):
            for j in range(m):
                b[i][j] = 2 * a[i][j]
                c[i][j] = b[i-1][j] + b[i][j]
    """
    print("Стратегия | исходная, с | 4 процесса, с")
    for strategy in ("distribution", "interchange", "blocking"):
        source = pipeline if strategy != "blocking" else pipeline.replace(
            "b[i-1][j] + b[i][j]", "b[i][j] + 1"
        )
        optimizer = AdvancedLoopOptimizer(source)
        expected, serial = measure(optimizer.run, data)
        actual, parallel = measure(optimizer.run, data, strategy)
        for name in ("b", "c"):
            np.testing.assert_array_equal(actual[name], expected[name])
        print(f"{strategy:13}  {serial:.6f}  {parallel:.6f}")
    try:
        AdvancedLoopOptimizer(pipeline).plan("blocking")
    except ValueError:
        pass
    else:
        raise AssertionError("Блокирование должно отклонить зависимый цикл")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=("diagonal", "filter", "optimizer", "nlm", "all"),
                        nargs="?", default="all")
    args = parser.parse_args()
    if args.task in ("diagonal", "all"):
        for n, m in ((0, 4), (3, 0), (1, 4), (4, 5), (9, 3)):
            np.testing.assert_array_equal(diagonal_independent(n, m), diagonal_original(n, m))
        print(diagonal_independent(4, 4))
    if args.task in ("filter", "all"):
        benchmark_filter()
    if args.task in ("optimizer", "all"):
        benchmark_optimizer()
    if args.task in ("nlm", "all"):
        benchmark_nlm()
