"""Самостоятельный запуск сбора вакансий по справочнику «Работы в России»."""

import argparse
import csv
import fcntl
import json
import signal
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from zoneinfo import ZoneInfo

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from collect_trudvsem import RAW_DIR, RUN_ID_FORMAT, collect_daily_region, collect_region, save_manifest
from pilot_trudvsem import collect_region_pilot
from trudvsem_progress import progress_lines


REGIONS_FILE = Path(__file__).resolve().parents[1] / 'data' / 'reference' / 'trudvsem_regions.tsv'
CATALOG_SOURCE = 'https://opendata.trudvsem.ru/json/regions.json'
PAGINATION_LIMIT = 10_000
REGION_WORKERS = 2
RANGE_WORKERS = 3
HEARTBEAT_SECONDS = 30
FOLLOW_SECONDS = 15
MOSCOW = ZoneInfo('Europe/Moscow')


def load_catalog():
    with REGIONS_FILE.open(encoding='utf-8', newline='') as source:
        reader = csv.DictReader(source, delimiter='\t')
        if reader.fieldnames != ['code', 'name', 'national_scope']:
            raise ValueError(f'Некорректная шапка справочника: {REGIONS_FILE}')
        rows = list(reader)
    catalog = {row['code']: row for row in rows}
    if not catalog or len(catalog) != len(rows):
        raise ValueError('Справочник регионов пуст или содержит повторяющиеся коды.')
    for code, row in catalog.items():
        if (len(code) != 13 or not code.isascii() or not code.isdecimal()
                or not row['name'] or row['national_scope'] not in {'yes', 'no'}):
            raise ValueError(f'Некорректная запись справочника для кода {code!r}.')
    return catalog


def select_regions(catalog, requested):
    if requested is None:
        codes = [code for code, row in catalog.items() if row['national_scope'] == 'yes']
        if not codes:
            raise ValueError('В справочнике нет регионов для общероссийского запуска.')
        return codes
    codes = [code + '0' * 11 if len(code) == 2 else code for code in requested]
    invalid = [code for code in codes if code not in catalog]
    if invalid:
        raise ValueError('Кодов нет в справочнике: ' + ', '.join(invalid))
    if len(codes) != len(set(codes)):
        raise ValueError('Коды регионов должны быть уникальными.')
    return codes


def read_summary(path):
    summary = json.loads(path.read_text(encoding='utf-8'))
    if (not isinstance(summary, dict) or summary.get('source') != 'trudvsem'
            or summary.get('scope') not in {'national', 'selected_regions', 'retry'}
            or not isinstance(summary.get('regions'), dict)):
        raise ValueError(f'Файл не является сводкой общероссийского сборщика: {path}')
    return summary


def attempt_region(region, raw_dir, directory, stop, strict):
    def pages(label):
        retry = Retry(total=2, backoff_factor=1, status_forcelist=(429, 502, 503, 504),
                      raise_on_status=False)
        with requests.Session() as session:
            if strict:
                session.mount('https://', HTTPAdapter(max_retries=retry))
                _, result = collect_region(session, region, raw_dir, directory=directory / label,
                                           max_total=PAGINATION_LIMIT, check_total_after=True,
                                           stop_on_duplicate=True, stop=stop)
            else:
                result = collect_daily_region(session, region, directory / label, PAGINATION_LIMIT, stop)
        return dict(method='pagination', status=result['status'],
                    total_before=result['expected_total'],
                    total_after=result.get('total_after', result.get('control_after', {}).get('total')),
                    rows_received=result['rows_received'],
                    unique_vacancies=result.get('unique_vacancies'), error=result.get('error'),
                    manifest=f'{region}/{label}/manifest.json')

    attempts = [pages('pages')]
    first = attempts[0]
    if not stop.is_set() and strict and first['total_before'] is None:
        attempts.append(pages('pages_retry'))
    elif not stop.is_set() and (first['status'] == 'over_limit'
                               or (strict and first['status'] != 'complete')):
        result = collect_region_pilot(region, directory / 'ranges', RANGE_WORKERS, stop,
                                      check_region=True, defer_quality=not strict)
        attempts.append(dict(method='date_ranges', status=result['status'],
                             total_before=result['total_before'], total_after=result['total_after'],
                             rows_received=result['rows'], unique_vacancies=result['unique'] if strict else None,
                             error=None if result['status'] in {'consistent', 'collected'} else
                             'Не пройдена проверка диапазонов или контрольных счётчиков.',
                             manifest=f'{region}/ranges/manifest.json'))
    last = attempts[-1]
    return dict(status='complete' if last['status'] in {'complete', 'consistent', 'collected'} else 'incomplete',
                method=last['method'], unique_vacancies=last['unique_vacancies'],
                rows_received=last['rows_received'],
                total_before=last['total_before'], total_after=last['total_after'],
                error=last['error'], attempts=attempts)


def log_progress(directory, *messages):
    timestamp = datetime.now(MOSCOW).strftime('%Y-%m-%d %H:%M:%S МСК')
    lines = '\n'.join(f'[{timestamp}] {message}' for message in messages)
    with (directory / 'progress.log').open('a', encoding='utf-8') as file:
        file.write(lines + '\n')
    print(lines, flush=True)


def collect_country(catalog, codes, raw_dir, scope, retry_of, stop, strict, workers=REGION_WORKERS):
    started = datetime.now(timezone.utc)
    run_id = started.strftime(RUN_ID_FORMAT)
    directory = raw_dir / 'trudvsem' / '_russia' / run_id
    directory.mkdir(parents=True, mode=0o700)
    regions = {code: {'name': catalog[code]['name'], 'status': 'pending'} for code in codes}
    summary = dict(source='trudvsem', catalog_source=CATALOG_SOURCE, scope=scope, run_id=run_id,
                   mode='strict' if strict else 'daily',
                   region_workers=workers, retry_of=retry_of, started_at=started.isoformat(), status='in_progress', regions=regions)
    save_manifest(directory, summary)
    path = directory / 'manifest.json'
    log_progress(directory, f'Манифест: {path}', f'Журнал: {directory / "progress.log"}')

    pending = deque(codes)
    next_heartbeat = monotonic() + HEARTBEAT_SECONDS
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            active = {}
            while pending or active:
                while pending and len(active) < workers and not stop.is_set():
                    code = pending.popleft()
                    regions[code]['status'] = 'in_progress'
                    log_progress(directory, f"{code[:2]} {regions[code]['name']} · начало сбора")
                    job = pool.submit(attempt_region, code, raw_dir, directory / code, stop, strict)
                    active[job] = code
                save_manifest(directory, summary)
                if not active:
                    break
                timeout = max(0, next_heartbeat - monotonic())
                done, _ = wait(active, timeout=timeout, return_when=FIRST_COMPLETED)
                for job in done:
                    code = active.pop(job)
                    entry = regions[code]
                    entry.update(job.result())
                    count = (f"{entry['unique_vacancies']} уникальных" if strict
                             else f"{entry['rows_received']} строк до проверки DuckDB")
                    message = f"{code[:2]} {entry['name']} · {entry['status']} · {entry['method']} · {count}"
                    if len(entry['attempts']) > 1:
                        message += f" · первая попытка: {entry['attempts'][0]['error']}"
                    if entry['error']:
                        message += f" · {entry['error']}"
                    log_progress(directory, message)
                if monotonic() >= next_heartbeat:
                    log_progress(directory, *progress_lines(path, summary, include_failures=False))
                    next_heartbeat = monotonic() + HEARTBEAT_SECONDS
    finally:
        summary['finished_at'] = datetime.now(timezone.utc).isoformat()
        summary['status'] = ('complete' if all(row['status'] == 'complete' for row in regions.values())
                             else 'incomplete')
        save_manifest(directory, summary)
        log_progress(directory, *progress_lines(path, summary, include_failures=False))

    return directory, summary


def collection_running(country_dir):
    try:
        with (country_dir / '.lock').open('r') as lock:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except FileNotFoundError:
        pass
    return False


def show_status(country_dir, follow):
    path = max(country_dir.glob('*/manifest.json'), default=None)
    if path is None:
        print('Пока нет запусков общероссийского сборщика.')
        return
    print(path, flush=True)
    while True:
        summary = read_summary(path)
        active = summary['status'] == 'in_progress' and collection_running(country_dir)
        stamp = datetime.now(MOSCOW).strftime('%H:%M:%S МСК')
        lines = '\n  '.join(progress_lines(path, summary, active=active))
        print(f'[{stamp}] {lines}', flush=True)
        if not follow or not active:
            return
        sleep(FOLLOW_SECONDS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument('--region', action='append', help='Пробный запуск по выбранным кодам.')
    selection.add_argument('--retry', type=Path, help='Повторить незавершённые регионы из манифеста.')
    selection.add_argument('--status', action='store_true', help='Показать сводку последнего запуска.')
    parser.add_argument('--plan', action='store_true', help='Показать список регионов без сетевых запросов.')
    parser.add_argument('--follow', action='store_true', help='Обновлять --status каждые 15 секунд.')
    parser.add_argument('--raw-dir', type=Path, default=RAW_DIR, help='Каталог хранения RAW.')
    parser.add_argument('--strict', action='store_true', help='Проверять полноту в ходе контрольного сбора.')
    parser.add_argument('--region-workers', type=int, default=REGION_WORKERS,
                        help='Число одновременно собираемых регионов (по умолчанию 2).')
    args = parser.parse_args()
    if args.region_workers < 1:
        parser.error('--region-workers должен быть положительным.')
    if args.follow and not args.status:
        parser.error('--follow используется вместе с --status.')
    raw_dir = args.raw_dir.expanduser().resolve()
    country_dir = raw_dir / 'trudvsem' / '_russia'
    try:
        if args.status:
            if args.plan:
                parser.error('--status используется отдельно от --plan.')
            try:
                show_status(country_dir, args.follow)
            except KeyboardInterrupt:
                pass
            return 0

        catalog = load_catalog()
        requested = args.region
        if args.retry is not None:
            previous = read_summary(args.retry)
            requested = [code for code, row in previous['regions'].items()
                         if row['status'] != 'complete']
        codes = select_regions(catalog, requested)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    if not codes:
        print('Регионов для сбора нет.')
        return 0
    scope = 'retry' if args.retry else ('selected_regions' if args.region else 'national')
    print(f'Регионы к запуску: {len(codes)} ({scope}, {"strict" if args.strict else "daily"})', flush=True)
    if args.plan:
        for code in codes:
            print(f"  {code} {catalog[code]['name']}")
        return 0

    stop = Event()

    def request_stop(_signal, _frame):
        stop.set()

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    country_dir.mkdir(parents=True, exist_ok=True)
    with (country_dir / '.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error(f'В этом каталоге уже идёт сбор: {country_dir}')
        _, summary = collect_country(catalog, codes, raw_dir, scope,
                                     str(args.retry.resolve()) if args.retry else None, stop, args.strict, args.region_workers)
    if stop.is_set():
        return 130
    return 0 if summary['status'] == 'complete' else 1


if __name__ == '__main__':
    raise SystemExit(main())
