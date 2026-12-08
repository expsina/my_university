"""Пилот по выгрузке одного ответа API на каждый диапазон дат изменения."""

import argparse
import gzip
import json
import signal
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from threading import Event, local

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from collect_trudvsem import API_URL, PAGE_SIZE, RAW_DIR, RUN_ID_FORMAT, page_details, save_manifest, validate_region


SECOND = timedelta(seconds=1)
DAY = timedelta(days=1)
TARGET_SIZE = 80
MAX_REQUESTS = 1000  # На регион, без учёта повторов HTTP-клиента.


def iso(timestamp):
    return timestamp.isoformat().replace('+00:00', 'Z') if timestamp is not None else None


def split_range(start, end, total):
    if start is None:
        split = end - 7 * DAY
        return [(None, split), (split + SECOND, end)]
    if end is None:
        split = start + DAY
        return [(start, split - SECOND), (split, None)]

    seconds = (end - start) // SECOND + 1
    parts = min(seconds, 8, (total + TARGET_SIZE - 1) // TARGET_SIZE)
    cuts = [start + (seconds * part // parts) * SECOND for part in range(parts + 1)]
    return [(left, right - SECOND) for left, right in zip(cuts, cuts[1:])]


def request_page(client, url, start=None, end=None, limit=PAGE_SIZE):
    if not hasattr(client, 'session'):
        client.session = requests.Session()
        retries = Retry(total=2, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504),
                        raise_on_status=False)
        client.session.mount('https://', HTTPAdapter(max_retries=retries))
    params = {'offset': 0, 'limit': limit}
    if start is not None:
        params['modifiedFrom'] = iso(start)
    if end is not None:
        params['modifiedTo'] = iso(end)
    response = client.session.get(url, params=params, timeout=(10, 25))
    received_at = iso(datetime.now(timezone.utc))
    response.raise_for_status()
    payload = response.json()
    total, ids = page_details(payload)
    if len(ids) != min(total, limit):
        raise ValueError(f'Ответ содержит {len(ids)} строк при meta.total={total} и limit={limit}.')
    return received_at, response.content, payload, total, ids


def save_page(path, content):
    with gzip.open(path, 'wb') as file:
        file.write(content)


def validate_dates(payload, start, end):
    for row in payload['results'].get('vacancies', []):
        raw_date = row['vacancy'].get('date_modify')
        if not isinstance(raw_date, str):
            raise ValueError('У записи отсутствует дата изменения.')
        date = datetime.fromisoformat(raw_date)
        if date.tzinfo is None or date.microsecond:
            raise ValueError('Дата изменения отличается от ожидаемого формата с точностью до секунды.')
        if (start is not None and date < start) or (end is not None and date > end):
            raise ValueError('API вернул дату изменения за пределами запроса.')


def collect_region_pilot(region, directory, workers, stop=None, *, check_region=False, defer_quality=False):
    if stop is None:
        stop = Event()
    directory.mkdir(mode=0o700)
    started = datetime.now(timezone.utc)
    today = started.replace(hour=0, minute=0, second=0, microsecond=0)
    bounds = [today - days * DAY for days in (28, 21, 14, 7, 0)]
    pending = deque([(None, bounds[0] - SECOND), *((left, right - SECOND)
                    for left, right in zip(bounds, bounds[1:])), (today, None)])
    url = f'{API_URL}/{region}'
    client = local()
    seen = set()
    counts = dict(requests=0, leaf_pages=0, rows=0, unique=0, duplicates=0, errors=0)
    summary = dict(region=region, started_at=iso(started), status='in_progress', **counts)
    if defer_quality:
        summary['defer_quality'] = True
    save_manifest(directory, summary)

    with (directory / 'requests.jsonl').open('w', encoding='utf-8', buffering=1) as log:
        def control(label):
            event = {'control': label}
            try:
                received_at, content, payload, total, _ = request_page(client, url, limit=1)
                filename = f'control_{label}.json.gz'
                save_page(directory / filename, content)
                event.update(received_at=received_at, total=total, file=filename)
                if check_region:
                    validate_region(payload, region)
            except (requests.RequestException, ValueError) as error:
                event['error'] = str(error)
                counts['errors'] += 1
            log.write(json.dumps(event, ensure_ascii=False) + '\n')
            return event.get('total')

        summary['total_before'] = control('before')
        with ThreadPoolExecutor(max_workers=workers) as pool:
            active = {}
            while pending or active:
                while (pending and not stop.is_set() and len(active) < workers
                       and counts['requests'] < MAX_REQUESTS):
                    start, end = pending.popleft()
                    counts['requests'] += 1
                    future = pool.submit(request_page, client, url, start, end)
                    active[future] = (counts['requests'], start, end)
                if not active:
                    break
                done, _ = wait(active, return_when=FIRST_COMPLETED)
                for future in done:
                    sequence, start, end = active.pop(future)
                    event = dict(request=sequence, modifiedFrom=iso(start), modifiedTo=iso(end))
                    try:
                        received_at, content, payload, total, ids = future.result()
                        event.update(received_at=received_at, total=total, rows=len(ids))
                        if total > PAGE_SIZE:
                            if start == end:
                                raise ValueError(f'В одну секунду попало {total} записей.')
                            pending.extend(split_range(start, end, total))
                            event['split'] = True
                        else:
                            validate_dates(payload, start, end)
                            if check_region:
                                validate_region(payload, region)
                            filename = f'page_{sequence:04d}.json.gz'
                            save_page(directory / filename, content)
                            event['file'] = filename
                            counts['leaf_pages'] += 1
                            counts['rows'] += len(ids)
                            if not defer_quality:
                                before = len(seen)
                                seen.update(ids)
                                counts['unique'] = len(seen)
                                counts['duplicates'] += len(ids) - (len(seen) - before)
                    except (requests.RequestException, ValueError) as error:
                        event['error'] = str(error)
                        counts['errors'] += 1
                    log.write(json.dumps(event, ensure_ascii=False) + '\n')
                summary.update(**counts, pending_windows=len(pending) + len(active))
                save_manifest(directory, summary)

        summary['total_after'] = control('after')

    status = 'incomplete'
    if not pending and not counts['errors']:
        if defer_quality:
            status = 'collected'
        elif counts['duplicates'] == 0 and counts['unique'] == summary['total_before'] == summary['total_after']:
            status = 'consistent'
    summary.update(**counts, finished_at=iso(datetime.now(timezone.utc)), pending_windows=len(pending),
                   control_requests=2, status=status)
    save_manifest(directory, summary)
    count = f"{counts['rows']} строк до проверки" if defer_quality else f"{counts['unique']} уникальных"
    print(f"{region}: {summary['status']}, {count}, "
          f"{counts['requests']} запросов диапазонов", flush=True)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('regions', nargs='+', help='Коды регионов API, например 77 50.')
    parser.add_argument('--workers', type=int, default=3, help='Одновременных запросов на регион (1–3).')
    args = parser.parse_args()
    if not 1 <= args.workers <= 3:
        parser.error('--workers должен быть от 1 до 3.')
    if any(not region.isascii() or not region.isdecimal() for region in args.regions):
        parser.error('Коды регионов должны состоять из цифр.')
    if len(args.regions) != len(set(args.regions)):
        parser.error('Коды регионов должны быть уникальными.')

    directory = RAW_DIR / 'trudvsem' / '_pilots' / datetime.now(timezone.utc).strftime(RUN_ID_FORMAT)
    directory.mkdir(parents=True, mode=0o700)
    print(directory, flush=True)
    stop = Event()

    def request_stop(_signal, _frame):
        stop.set()

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    with ThreadPoolExecutor(max_workers=min(len(args.regions), 2)) as pool:
        jobs = {region: pool.submit(collect_region_pilot, region, directory / region, args.workers, stop)
                for region in args.regions}
        results = {region: job.result() for region, job in jobs.items()}
    save_manifest(directory, {'regions': results})
    if stop.is_set():
        return 130
    return 0 if all(region['status'] == 'consistent' for region in results.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
