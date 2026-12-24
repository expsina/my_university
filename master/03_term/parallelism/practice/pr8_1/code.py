import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from multiprocessing import Pool
from pathlib import Path
from time import perf_counter
import numpy as np
from numba import njit, prange, set_num_threads


@njit(cache=True)
def blocked(a, b):
    c = np.zeros((len(a), len(b)))
    for row in range(0, len(a), 64):
        for col in range(0, len(b), 64):
            for k0 in range(0, len(b), 64):
                for i in range(row, min(row+64, len(a))):
                    for k in range(k0, min(k0+64, len(b))):
                        for j in range(col, min(col+64, len(b))):
                            c[i,j] += a[i,k] * b[k,j]
    return c


def jacobi(a, cyclic):
    a = a.copy()
    p, q = np.triu_indices(len(a), 1)
    count = 0
    while True:
        values = abs(a[p, q])
        if values.max() < 1e-10:
            return np.sort(a.diagonal()), count
        pairs = range(len(p)) if cyclic else [values.argmax()]
        for k in pairs:
            i, j = p[k], q[k]
            if abs(a[i,j]) < 1e-10:
                continue
            angle = 0.5 * np.arctan2(2*a[i,j], a[i,i]-a[j,j])
            angle = (angle + np.pi/4) % (np.pi/2) - np.pi/4
            c, s = np.cos(angle), np.sin(angle)
            rotation = np.array([[c, -s], [s, c]])
            a[:, [i,j]] = a[:, [i,j]] @ rotation
            a[[i,j]] = rotation.T @ a[[i,j]]
            count += 1


@njit(parallel=True, cache=True)
def rotate(a, pairs, angles):
    for i in prange(len(a)):
        for k in range(len(angles)):
            p, q = pairs[k], pairs[-1-k]
            c, s = np.cos(angles[k]), np.sin(angles[k])
            x, y = a[i,p], a[i,q]
            a[i,p], a[i,q] = c*x + s*y, c*y - s*x


def parallel_jacobi(matrix):
    a = matrix.copy()
    n = len(a)
    pairs = np.arange(n + n % 2)
    for _ in range(100):
        if abs(a - np.diag(a.diagonal())).max() < 1e-10:
            return np.sort(a.diagonal())
        for _ in range(len(pairs)-1):
            order = pairs[pairs < n]
            if n % 2:
                idle = pairs[-1 - np.where(pairs == n)[0][0]]
                order = order[order != idle]
            p, q = np.split(order, 2)
            q = q[::-1]
            angles = 0.5 * np.arctan2(2*a[p,q], a[p,p]-a[q,q])
            angles = (angles + np.pi/4) % (np.pi/2) - np.pi/4
            angles[abs(a[p,q]) < 1e-12] = 0
            rotate(a, order, angles)
            rotate(a.T, order, angles)
            pairs[1:] = np.roll(pairs[1:], 1)
    raise RuntimeError("Нет сходимости")


if __name__ == "__main__":
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rng = np.random.default_rng(42)
    folder = Path(__file__).parent
    workers = [1, 2, 4, 8]
    for n in [256, 512, 1024, 2000]:
        a, b = rng.random((2, n, n))
        expected = a @ b
        times = []
        for p in (workers if n != 2000 else [4]):
            chunks = np.array_split(a, p)
            runs = []
            for _ in range(3):
                start = perf_counter()
                with ThreadPoolExecutor(p) as pool:
                    result = np.vstack(list(pool.map(np.dot, chunks, [b]*p)))
                runs.append(perf_counter()-start)
                np.testing.assert_allclose(result, expected)
            times.append(np.median(runs))
        print(n, np.round(times, 6))
        if n < 2000:
            plt.plot(workers, times[0]/np.array(times), "o-", label=str(n))
    plt.xticks(workers)
    plt.xlabel("Потоки")
    plt.ylabel("Ускорение относительно одного потока")
    plt.legend()
    plt.savefig(folder / "speedup.png")
    plt.close()

    blocked(a[:2], b)
    for func in [np.dot, blocked]:
        start = perf_counter()
        with Pool(4) as pool:
            result = np.vstack(pool.starmap(func, [(chunk, b) for chunk in chunks]))
        print(func.__name__, perf_counter()-start)
        np.testing.assert_allclose(result, expected)

    basis, _ = np.linalg.qr(rng.normal(size=(50, 50)))
    conditions = [2, 10, 100, 1000, 10000]
    for cyclic in [False, True]:
        counts = []
        for cond in conditions:
            spectrum = np.geomspace(1/cond, 1, 50)
            a = (basis * spectrum) @ basis.T
            start = perf_counter()
            values, count = jacobi(a, cyclic)
            print(cyclic, cond, count, round(perf_counter()-start, 4))
            np.testing.assert_allclose(values, spectrum, atol=1e-9)
            counts.append(count)
        plt.semilogx(conditions, counts, "o-", label="Цикл" if cyclic else "Максимум")
    plt.xlabel("Число обусловленности")
    plt.ylabel("Число вращений")
    plt.legend()
    plt.savefig(folder / "condition.png")
    plt.close()

    set_num_threads(4)
    a = 3*np.eye(50) - np.eye(50, k=1) - np.eye(50, k=-1)
    reference = np.sqrt(3 - 2*np.cos(np.arange(1,51)*np.pi/51))
    for func in [parallel_jacobi, np.linalg.eigh]:
        func(a)
        start = perf_counter()
        result = func(a)
        elapsed = perf_counter()-start
        tracemalloc.start()
        func(a)
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        freq = np.sqrt(result if func == parallel_jacobi else result[0])
        print(func.__name__, elapsed, peak, abs(freq-reference).max(), freq[:3])
        np.testing.assert_allclose(freq, reference, atol=1e-9)
