import random
from concurrent.futures import ThreadPoolExecutor
from statistics import mean
from time import perf_counter


def add(start, end):
    total = 0
    for i in range(start, end):
        total += data[i]
    return total


def compare(threads):
    n = len(data)
    expected = sum(data)
    times = []
    for p in [0] + threads:
        runs = []
        for _ in range(7):
            start = perf_counter()
            if p == 0:
                result = add(0, n)
            else:
                with ThreadPoolExecutor(p) as pool:
                    jobs = [pool.submit(add, i*n//p, (i+1)*n//p) for i in range(p)]
                    result = sum(job.result() for job in jobs)
            runs.append(1000 * (perf_counter() - start))
            assert result == expected
        times.append(mean(runs[2:]))
    print(n, *[round(t, 4) for t in times])
    return times[0] / times[threads.index(2) + 1]


random.seed(42)
print("n, мс последовательно и для 1, 2, 4, 8 потоков")
for size in [1000, 100000, 10000000]:
    data = [random.randint(1, 100) for _ in range(size)]
    compare([1, 2, 4, 8])

for data in ([random.randint(1, 100) for _ in range(1000000)], [42]*1000000,
             list(range(1000000)), [0, 1]*500000):
    compare([1, 2, 4, 8])

print("Порог для двух потоков")
size = 1000
while size <= 1000000:
    data = [random.randint(1, 100) for _ in range(size)]
    if compare([2]) > 1.1:
        print("Порог", size)
        break
    size *= 2
else:
    print("Порог не достигнут")
