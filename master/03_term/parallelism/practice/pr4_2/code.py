import time

def homework_basic(data_sequence):
    '''
    Базовое задание: устраните зависимости в этом алгоритме
    обработки временных рядов
    '''

    result = []
    current = data_sequence[0]

    for i in range(1, len(data_sequence)):
        # Найти и устранить все зависимости
        current = current * 0.9 + data_sequence[i] * 0.1
        result.append(current)

    return result

# Что нужно сделать:
# - Проанализируйет типы зависимоестей в цикле
# - Примените подходящие методы устранения
# - Напишите оптимизированную версию кода
# - Объясните, какие методы вы использовали и почему

def optimized_homework_basic(data_sequence):

    ar_result        = data_sequence.copy()
    ar_data_snapshot = data_sequence.copy()

    for i in range(1, len(ar_result)):
        ar_result[i-1] = ar_data_snapshot[i-1] * 0.9 + ar_data_snapshot[i] * 0.1

    return ar_result 

data = [i for i in range(1, 100001)]

start = time.time()
homework_basic(data)
print(time.time() - start)

start = time.time()
optimized_homework_basic(data)
print(time.time() - start)