import re
import random
import threading

# Задание 1: current = current * 0.9 + data[i] * 0.1 (зависимость Flow по current)
data = [random.random() for _ in range(100000)]
m = len(data) - 1
bounds = [(k * m // 4, (k + 1) * m // 4) for k in range(4)]

# последовательная версия для сравнения
seq = []
current = data[0]
for i in range(1, len(data)):
    current = current * 0.9 + data[i] * 0.1
    seq.append(current)

# фаза 1: каждый поток считает свой блок с нуля
local = [0.0] * m

def phase1(s, e):
    p = 0.0
    for k in range(s, e):
        p = p * 0.9 + data[k + 1] * 0.1
        local[k] = p

th = [threading.Thread(target=phase1, args=b) for b in bounds]
for t in th: t.start()
for t in th: t.join()

# фаза 2: переносы между блоками (всего 4 значения)
carry = [data[0]]
for s, e in bounds:
    carry.append(local[e - 1] + 0.9 ** (e - s) * carry[-1])

# фаза 3: каждый поток добавляет вклад переноса в свой блок
par = [0.0] * m

def phase3(b):
    s, e = bounds[b]
    for k in range(s, e):
        par[k] = local[k] + 0.9 ** (k - s + 1) * carry[b]

th = [threading.Thread(target=phase3, args=(b,)) for b in range(4)]
for t in th: t.start()
for t in th: t.join()
print("ПР4.2 задание 1:", max(abs(a - b) for a, b in zip(seq, par)) < 1e-9)

# Задание 2: медианный фильтр, сдваивание (old - только чтение, new - только запись)
h = w = 60
img = [[random.randint(0, 255) for _ in range(w)] for _ in range(h)]

def rows(old, new, f, s, e):
    r = f // 2
    for i in range(max(s, r), min(e, h - r)):
        for j in range(r, w - r):
            nb = sorted(old[a][b] for a in range(i - r, i + r + 1) for b in range(j - r, j + r + 1))
            new[i][j] = nb[len(nb) // 2]

for f in (3, 5, 7):
    s_img = [row[:] for row in img]
    p_img = [row[:] for row in img]
    for _ in range(2):
        new = [row[:] for row in s_img]
        rows(s_img, new, f, 0, h)
        s_img = new
        new = [row[:] for row in p_img]
        th = [threading.Thread(target=rows, args=(p_img, new, f, k * h // 4, (k + 1) * h // 4)) for k in range(4)]
        for t in th: t.start()
        for t in th: t.join()
        p_img = new
    print("ПР4.2 задание 2: фильтр", f, s_img == p_img)

# Задание 3: анализатор зависимостей с предложениями по устранению
def analyze_and_suggest(code_string):
    suggestions = []
    last_write = {}
    readers = {}
    for i, line in enumerate(code_string.strip().split('\n'), 1):
        left, right = [p.strip() for p in line.split('=', 1)]
        for v in sorted(set(re.findall(r'[A-Za-z_]\w*', right))):
            if v in last_write:
                suggestions.append("строка %d читает %s из строки %d: Flow, убрать нельзя, "
                                   "для массивов - сдваивание, для сеток - красно-чёрное упорядочение"
                                   % (i, v, last_write[v]))
            readers.setdefault(v, []).append(i)
        if left in last_write:
            suggestions.append("строка %d перезаписывает %s из строки %d: Output, переименовать: "
                               "%s_%d = ..., дальше читать %s_%d"
                               % (i, left, last_write[left], left, i, left, i))
        for r in readers.get(left, []):
            if r != i:
                suggestions.append("строка %d портит %s, прочитанную в строке %d: Anti, "
                                   "копия: %s_old = %s перед строкой %d, строка %d читает %s_old"
                                   % (i, left, r, left, left, i, r, left))
        last_write[left] = i
        readers[left] = []
    return suggestions

for code in ("a = 5\nb = a + 3\nc = b * 2\na = c - 1\nd = a + b",
             "x = a + b\ny = c * 2\nz = x + y\nx = z - a\ny = x * c"):
    for s in analyze_and_suggest(code):
        print("ПР4.2 задание 3:", s)
    print()
