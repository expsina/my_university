"""Терминальный прогресс на основе манифестов сбора вакансий."""

import json
from datetime import datetime, timezone


def duration(seconds):
    minutes, seconds = divmod(max(0, round(seconds)), 60)
    if minutes >= 60:
        hours, minutes = divmod(minutes, 60)
        return f'{hours} ч {minutes:02d} мин'
    return f'{minutes} мин {seconds:02d} с' if minutes else f'{seconds} с'


def elapsed(started_at, now):
    return max(0, (now - datetime.fromisoformat(started_at)).total_seconds())


def region_progress(directory, code, name, now, active):
    for label in ('ranges', 'pages_retry', 'pages'):
        path = directory / code / label / 'manifest.json'
        try:
            manifest = json.loads(path.read_text(encoding='utf-8'))
            updated = path.stat().st_mtime
        except (OSError, ValueError):
            continue

        ranges = label == 'ranges'
        method = 'диапазоны дат' if ranges else 'страницы'
        if label == 'pages_retry':
            method += ' (повтор)'
        expected = manifest.get('total_before' if ranges else 'expected_total')
        daily = 'missing_offsets' in manifest or manifest.get('defer_quality', False)
        if daily:
            unique = manifest.get('rows' if ranges else 'rows_received', 0)
        else:
            unique = manifest.get('unique' if ranges else 'unique_vacancies', 0)
        age = elapsed(manifest['started_at'], now)
        unit = 'строк до проверки' if daily else 'объявлений'
        line = f'{code[:2]} {name} · {method} · {unique}/{expected if expected is not None else "?"} {unit}'
        if ranges:
            line += f" · запросов {manifest.get('requests', 0)}"
            if manifest.get('pending_windows') is not None:
                line += f" · диапазонов в работе и очереди {manifest['pending_windows']}"
            duplicates = manifest.get('duplicates', 0)
            errors = manifest.get('errors', 0)
        else:
            pages = manifest.get('pages', [])
            line += f" · страниц {sum(page.get('kind', 'data') == 'data' for page in pages)}"
            duplicates = 0 if daily else manifest.get('rows_received', unique) - unique
            errors = len(manifest.get('missing_offsets', [])) + len(manifest.get('short_offsets', []))
        if duplicates:
            line += f' · дублей {duplicates}'
        if errors:
            line += f' · ошибок {errors}'
        if manifest.get('error'):
            line += f" · {manifest['error']}"
        if manifest['status'] != 'in_progress':
            line += ' · ожидание сводки или следующей попытки'
        elif expected is None:
            line += ' · ждём счётчик API'
        elif unique >= expected:
            line += ' · осталось завершить проверку'
        elif active and age >= 60 and unique >= 200:
            eta = (expected - unique) * age / unique
            line += f' · до конца текущей попытки ≈ {duration(eta)}'
        return line + f' · манифест обновлён {duration(now.timestamp() - updated)} назад'
    return f'{code[:2]} {name} · ждём первый ответ API'


def progress_lines(path, summary, *, active=True, include_failures=True, now=None):
    now = now or datetime.now(timezone.utc)
    rows = summary['regions']
    successful = sum(row['status'] == 'complete' for row in rows.values())
    failed = sum(row['status'] == 'incomplete' for row in rows.values())
    running = sum(row['status'] == 'in_progress' for row in rows.values())
    queued = sum(row['status'] == 'pending' for row in rows.values())
    finished = successful + failed
    until = datetime.fromisoformat(summary['finished_at']) if summary.get('finished_at') else now
    age = elapsed(summary['started_at'], until)
    state = summary['status']
    label = 'собрано для проверки' if summary.get('mode') == 'daily' else 'успешно'
    line = (f'{state} · обработано регионов {finished}/{len(rows)} · {label} {successful} '
            f'· с ошибками {failed} · в работе {running} · в очереди {queued} · прошло {duration(age)}')
    if state == 'in_progress' and active:
        if finished >= 5 and age >= 60:
            eta = age * (len(rows) - finished) / finished
            line += f' · до конца прогона грубо ≈ {duration(eta)} по текущему темпу'
        elif len(rows) >= 5:
            line += ' · общая оценка появится после первых 5 регионов'
    elif state == 'in_progress':
        line += ' · активный процесс не найден, показаны последние сохранённые данные'
    lines = [line]
    for code, row in rows.items():
        if row['status'] == 'in_progress':
            lines.append(region_progress(path.parent, code, row['name'], now, active))
        elif include_failures and row['status'] == 'incomplete':
            lines.append(f"{code[:2]} {row['name']} · неполная выгрузка · {row.get('error') or 'подробности в манифесте'}")
    return lines
