import re
import threading

# Задание 2: анализатор зависимостей (Flow / Anti / Output)
def dependency_analyzer(python_code):
    dependencies = []
    last_write = {}
    readers = {}
    for i, line in enumerate(python_code.strip().split('\n'), 1):
        if '=' not in line:
            continue
        left, right = line.split('=', 1)
        left = left.strip()
        for v in sorted(set(re.findall(r'[A-Za-z_]\w*', right))):
            if v in last_write:
                dependencies.append((last_write[v], i, 'FLOW', v))
            readers.setdefault(v, []).append(i)
        if left in last_write:
            dependencies.append((last_write[left], i, 'OUTPUT', left))
        for r in readers.get(left, []):
            if r != i:
                dependencies.append((r, i, 'ANTI', left))
        last_write[left] = i
        readers[left] = []
    return sorted(dependencies, key=lambda d: (d[1], d[0]))

# Задание 1: код из домашнего задания, прогоняем через анализатор
code = """
x = a + b
y = c * 2
z = x + y
x = z - a
y = x * c
"""
for d in dependency_analyzer(code):
    print("ПР4.1 задание 1/2: O%d -> O%d %s (%s)" % d)

# Задание 3: скользящее среднее, последовательно и в 4 потока
data = [float(i * i) for i in range(1000)]
n = len(data)
seq = [0] * n
for i in range(1, n - 1):
    seq[i] = (data[i - 1] + data[i] + data[i + 1]) / 3

par = [0] * n

def work(s, e):
    for i in range(max(s, 1), min(e, n - 1)):
        par[i] = (data[i - 1] + data[i] + data[i + 1]) / 3

th = [threading.Thread(target=work, args=(k * n // 4, (k + 1) * n // 4)) for k in range(4)]
for t in th: t.start()
for t in th: t.join()
print("ПР4.1 задание 3:", par == seq)
