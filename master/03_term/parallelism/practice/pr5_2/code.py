"""Преобразование одномерных циклов и фильтрация изображений."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from statistics import median
from time import perf_counter

import numpy as np


MASK = (1 << 64) - 1
SPAWN = get_context("spawn")
STEP = np.array([[0, 1, 1, 0, 0],
                 [2, 0, 1, 0, 0],
                 [2, 1, 2, 1, 1],
                 [0, 0, 0, 1, 1],
                 [0, 0, 0, 0, 1]], dtype=np.uint64)


def blocks(size, workers):
    for worker in range(workers):
        lo = worker * size // workers
        hi = (worker + 1) * size // workers
        if lo < hi:
            yield lo, hi


def measure(function, *args, repeats=3):
    times = []
    for _ in range(repeats):
        start = perf_counter()
        result = function(*args)
        times.append(perf_counter() - start)
    return result, median(times)


def task1_sequential(n, initial, *, exact=False):
    a = [initial if exact else initial & MASK]
    for i in range(1, n):
        value = 2 * a[-1] + 3 * i
        a.append(value if exact else value & MASK)
    return np.array(a, dtype=object if exact else np.uint64)


def even_a(start, stop, initial, exact):
    if exact:
        return np.array([((initial + 6) << (2*k)) - 6*k - 6
                         for k in range(start, stop)], dtype=object)
    i = 2 * np.arange(start, stop, dtype=np.uint64)
    return (np.uint64((initial + 6) & MASK) << i) - 3*i - 6


def task1_parallel(n, initial, workers=4, *, exact=False):
    dtype = object if exact else np.uint64
    with ProcessPoolExecutor(workers, mp_context=SPAWN) as pool:
        jobs = [pool.submit(even_a, lo, hi, initial, exact)
                for lo, hi in blocks((n + 1) // 2, workers)]
        even = np.concatenate([job.result() for job in jobs])

    a = np.empty(n, dtype=dtype)
    a[::2] = even
    odd = np.arange(1, n, 2, dtype=dtype)
    a[1::2] = 2 * even[:len(odd)] + 3 * odd
    return a


def task2_sequential(n, initial, *, exact=False):
    x, y, z = initial if exact else (v & MASK for v in initial)
    result = np.empty((n, 3), dtype=object if exact else np.uint64)
    result[0] = x, y, z
    for i in range(1, n):
        x, y = y + z, 2*x + z
        z = x + y + i
        if not exact:
            x, y, z = x & MASK, y & MASK, z & MASK
        result[i] = x, y, z
    return result


def even_xyz(job):
    start, stop, initial, exact = job
    dtype = object if exact else np.uint64
    values = initial if exact else [v & MASK for v in initial]
    state = np.array([*values, 0, 1], dtype=dtype)
    x, y, z, _, _ = map(int, np.linalg.matrix_power(STEP.astype(dtype), 2*start) @ state)
    result = np.empty((stop - start, 3), dtype=dtype)
    for k in range(start, stop):
        result[k - start] = x, y, z
        x, y = 4*x + y + 3*z + 2*k + 1, 2*x + 3*y + 4*z + 2*k + 1
        z = x + y + 2*k + 2
        if not exact:
            x, y, z = x & MASK, y & MASK, z & MASK
    return result


def task2_parallel(n, initial, workers=4, *, exact=False):
    dtype = object if exact else np.uint64
    jobs = [(lo, hi, initial, exact) for lo, hi in blocks((n + 1) // 2, workers)]
    with SPAWN.Pool(workers) as pool:
        even = np.concatenate(pool.map(even_xyz, jobs))

    result = np.empty((n, 3), dtype=dtype)
    result[::2] = even
    odd = np.arange(1, n, 2, dtype=dtype)
    x, y, z = even[:len(odd)].T
    result[1::2, 0] = y + z
    result[1::2, 1] = 2*x + z
    result[1::2, 2] = result[1::2, 0] + result[1::2, 1] + odd
    return result


def convolution_original(image, kernel):
    height, width = image.shape
    kh, kw = kernel.shape
    padded = np.pad(image, ((kh // 2, kh // 2), (kw // 2, kw // 2)))
    result = np.empty_like(image)
    for row in range(height):
        for col in range(width):
            result[row, col] = np.sum(padded[row:row+kh, col:col+kw] * kernel)
    return result


def correlate_rows(rows, kernel, width):
    windows = np.lib.stride_tricks.sliding_window_view(rows, kernel.shape)[:, :width]
    return np.einsum("ijuv,uv->ij", windows, kernel).astype(rows.dtype, copy=False)


def convolution_parallel(image, kernel, workers=4):
    height, width = image.shape
    kh, kw = kernel.shape
    padded = np.pad(image, ((kh // 2, kh // 2), (kw // 2, kw // 2)))
    with ProcessPoolExecutor(workers, mp_context=SPAWN) as pool:
        jobs = [pool.submit(correlate_rows, padded[lo:hi+kh-1], kernel, width)
                for lo, hi in blocks(height, workers)]
        return np.concatenate([job.result() for job in jobs])


def scipy_equivalent(image, kernel):
    from scipy.signal import convolve2d

    kh, kw = kernel.shape
    row, col = (kh - 1) // 2, (kw - 1) // 2
    full = convolve2d(image, kernel[::-1, ::-1], mode="full")
    return full[row:row+image.shape[0], col:col+image.shape[1]].astype(image.dtype)


def benchmark_convolution():
    rng = np.random.default_rng(42)
    print("Изображение | ядро | исходная, с | 4 процесса, с | SciPy, с")
    for size, shape in ((4, (3, 3)), (4, (2, 4)), (512, (3, 3)),
                        (512, (7, 7)), (512, (15, 15))):
        args = rng.random((size, size)), rng.random(shape)
        expected, serial = measure(convolution_original, *args)
        actual, parallel = measure(convolution_parallel, *args)
        library, scipy = measure(scipy_equivalent, *args)
        np.testing.assert_allclose(actual, expected, rtol=1e-12, atol=1e-12)
        np.testing.assert_allclose(library, expected, rtol=1e-12, atol=1e-12)
        print(f"{size:3}  {str(shape):8}  {serial:.6f}  {parallel:.6f}  {scipy:.6f}")


def benchmark_recurrences():
    print("Цикл | n | исходная, с | 4 процесса, с | ускорение")
    for name, sequential, parallel, initial in (
        ("a", task1_sequential, task1_parallel, 2),
        ("xyz", task2_sequential, task2_parallel, (1, 2, 3)),
    ):
        for n in (1, 70, 71):
            np.testing.assert_array_equal(parallel(n, initial, exact=True),
                                          sequential(n, initial, exact=True))
        for n in (10_000, 100_000, 1_000_000):
            expected, serial = measure(sequential, n, initial)
            actual, elapsed = measure(parallel, n, initial)
            np.testing.assert_array_equal(actual, expected)
            print(f"{name:3}  {n:7}  {serial:.6f}  {elapsed:.6f}  {serial/elapsed:.2f}×")


def demo_analyzer():
    from pr6_2.code import AdvancedLoopOptimizer

    examples = [
        ("distribution", "for i in range(n):\n    b[i] = 2 * a[i]"),
        ("distribution", "for i in range(1, n):\n    b[i] = a[i] + 1\n    c[i] = b[i-1]"),
        ("snapshot", "for i in range(n-1):\n    a[i] = 2 * a[i+1]"),
        (None, "for i in range(1, n):\n    a[i] = 2 * a[i-1]"),
    ]
    n = 12
    data = {"n": n, "a": np.arange(n), "b": np.zeros(n, int), "c": np.zeros(n, int)}
    print("Пример | зависимости | допустимые преобразования")
    for number, (strategy, source) in enumerate(examples, 1):
        optimizer = AdvancedLoopOptimizer(source)
        recommendations = []
        for option in ("distribution", "snapshot"):
            try:
                optimizer.plan(option)
            except ValueError:
                continue
            recommendations.append(option)
        dependencies = ", ".join(f"{d.kind} {d.source.array} D={d.distance[0]}"
                                 for d in optimizer.dependencies)
        print(f"{number}  {dependencies or 'нет'}  {', '.join(recommendations) or 'нет'}")
        if strategy is None:
            assert not recommendations
        else:
            assert strategy in recommendations
            expected, actual = optimizer.run(data), optimizer.run(data, strategy)
            for name in ("a", "b", "c"):
                np.testing.assert_array_equal(actual[name], expected[name])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=("recurrences", "convolution", "analyzer", "all"),
                        nargs="?", default="all")
    args = parser.parse_args()
    if args.task in ("recurrences", "all"):
        benchmark_recurrences()
    if args.task in ("convolution", "all"):
        benchmark_convolution()
    if args.task in ("analyzer", "all"):
        demo_analyzer()
