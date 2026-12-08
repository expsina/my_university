"""Сбор исходных страниц API «Работа в России» по списку регионов."""

import argparse
import gzip
from datetime import datetime, timezone
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from raw_capture import RAW_DIR, RUN_ID_FORMAT, save_manifest, save_response


API_URL = 'https://opendata.trudvsem.ru/api/v1/vacancies/region'
PAGE_SIZE = 100


def page_details(payload):
    try:
        if str(payload['status']) != '200':
            raise ValueError('API вернул ошибку в теле ответа.')
        total = payload['meta']['total']
        results = payload['results']
        if str(total) == '0' and results == {}:
            return 0, []
        vacancies = results['vacancies']
        if not str(total).isdecimal() or not isinstance(vacancies, list):
            raise ValueError('Некорректный счётчик или список вакансий в ответе.')
        ids = [row['vacancy']['id'] for row in vacancies]
        if any(not isinstance(value, str) or not value.strip() for value in ids):
            raise ValueError('В ответе есть вакансия без идентификатора.')
    except (KeyError, TypeError) as error:
        raise ValueError('Изменилась структура ответа API.') from error
    return int(total), ids


def validate_region(payload, region):
    for row in payload['results'].get('vacancies', []):
        details = row['vacancy'].get('region')
        code = details.get('region_code') if isinstance(details, dict) else None
        if code != region:
            raise ValueError(f'В ответе для региона {region} встретился код {code!r}.')


def fetch_daily_page(session, directory, url, region, offset, limit, label, responses, stop):
    for attempt in (1, 2):
        if stop.is_set():
            return None
        entry = dict(offset=offset, kind='rejected')
        responses.append(entry)
        try:
            response = session.get(url, params={'offset': offset, 'limit': limit}, timeout=(10, 30))
            entry.update(save_response(directory, f'{label}_{attempt}.json.gz', response))
            response.raise_for_status()
            payload = response.json()
            total, ids = page_details(payload)
            validate_region(payload, region)
            entry.update(kind='data' if label.startswith('page_') else 'control',
                         total=total, vacancies=len(ids))
            return entry
        except (requests.RequestException, ValueError) as error:
            entry['error'] = str(error)
    return None


def collect_daily_region(session, region, directory, max_total, stop):
    url = f'{API_URL}/{region}'
    directory.mkdir(parents=True, mode=0o700)
    manifest = dict(source='trudvsem', url=url, region=region, page_limit=PAGE_SIZE,
                    started_at=datetime.now(timezone.utc).isoformat(), status='in_progress',
                    expected_total=None, total_after=None, rows_received=0, pages=[],
                    missing_offsets=[], short_offsets=[])
    save_manifest(directory, manifest)
    page_count = 1
    offset = 0
    over_limit = False
    while offset < page_count and not stop.is_set():
        page = fetch_daily_page(session, directory, url, region, offset, PAGE_SIZE,
                                f'page_{offset:04d}', manifest['pages'], stop)
        if page is None:
            manifest['missing_offsets'].append(offset)
        else:
            total = page['total']
            if offset == 0:
                manifest['expected_total'] = total
            manifest['rows_received'] += page['vacancies']
            if total > max_total:
                over_limit = True
                break
            page_count = max(page_count, (total + PAGE_SIZE - 1) // PAGE_SIZE)
            expected_size = max(0, min(PAGE_SIZE, total - offset * PAGE_SIZE))
            if page['vacancies'] != expected_size:
                manifest['short_offsets'].append(offset)
        offset += 1
        save_manifest(directory, manifest)
    if not over_limit and not stop.is_set():
        control = fetch_daily_page(session, directory, url, region, 0, 1, 'control_after',
                                   manifest['pages'], stop)
        if control is not None and control['vacancies'] == min(1, control['total']):
            manifest['total_after'] = control['total']
            over_limit = control['total'] > max_total
            if not over_limit:
                page_count = max(page_count, (control['total'] + PAGE_SIZE - 1) // PAGE_SIZE)
    if not over_limit:
        manifest['missing_offsets'].extend(range(offset, page_count))
    if over_limit:
        status, error = 'over_limit', f'Счётчик API превысил {max_total} записей.'
    elif manifest['missing_offsets'] or manifest['short_offsets'] or manifest['total_after'] is None:
        status, error = 'incomplete', 'Есть пропущенные страницы, неполные ответы или нет итогового счётчика.'
    else:
        status, error = 'collected', None
    manifest.update(status=status, error=error, finished_at=datetime.now(timezone.utc).isoformat())
    save_manifest(directory, manifest)
    return manifest


def collect_region(session, region, raw_dir, run_id=None, *,
                   directory=None, max_total=None, check_total_after=False,
                   stop_on_duplicate=False, stop=None):
    started = datetime.now(timezone.utc)
    run_id = run_id or started.strftime(RUN_ID_FORMAT)
    directory = directory or raw_dir / 'trudvsem' / region / run_id
    directory.mkdir(parents=True, mode=0o700)
    url = f'{API_URL}/{region}'
    manifest = {
        'source': 'trudvsem',
        'url': url,
        'region': region,
        'page_limit': PAGE_SIZE,
        'started_at': started.isoformat(),
        'status': 'in_progress',
        'expected_total': None,
        'rows_received': 0,
        'unique_vacancies': 0,
        'pages': [],
    }
    save_manifest(directory, manifest)

    seen = set()
    offset = 0
    try:
        while True:
            if stop is not None and stop.is_set():
                raise ValueError('Сбор прерван.')
            response = session.get(url, params={'offset': offset, 'limit': PAGE_SIZE}, timeout=30)
            received_at = datetime.now(timezone.utc).isoformat()
            filename = f'page_{offset:04d}.json.gz'
            with gzip.open(directory / filename, 'wb') as file:
                file.write(response.content)
            page = {
                'offset': offset,
                'file': filename,
                'received_at': received_at,
                'http_status': response.status_code,
            }
            manifest['pages'].append(page)
            response.raise_for_status()

            payload = response.json()
            total, ids = page_details(payload)
            page.update(total=total, vacancies=len(ids))
            if offset == 0:
                manifest['expected_total'] = total
                if max_total is not None and total > max_total:
                    raise ValueError(f'В API {total} записей, предел постраничной выдачи {max_total}.')
            if total != manifest['expected_total']:
                raise ValueError(f'На странице {offset} изменился meta.total.')
            if check_total_after:
                validate_region(payload, region)
            if len(ids) != min(PAGE_SIZE, total - manifest['rows_received']):
                raise ValueError(f'На странице {offset} неожиданное число вакансий.')

            before = len(seen)
            seen.update(ids)
            page['duplicates'] = len(ids) - (len(seen) - before)
            manifest['rows_received'] += len(ids)
            manifest['unique_vacancies'] = len(seen)
            if stop_on_duplicate and page['duplicates']:
                raise ValueError(f'На странице {offset} повторяющихся записей: {page["duplicates"]}.')
            if manifest['rows_received'] == total:
                if len(seen) == total:
                    manifest['status'] = 'complete'
                else:
                    manifest['status'] = 'incomplete'
                    manifest['error'] = f'Повторяющихся записей: {total - len(seen)}.'
                break
            save_manifest(directory, manifest)
            offset += 1
        if manifest['status'] == 'complete' and check_total_after:
            response = session.get(url, params={'offset': 0, 'limit': 1}, timeout=30)
            received_at = datetime.now(timezone.utc).isoformat()
            filename = 'control_after.json.gz'
            with gzip.open(directory / filename, 'wb') as file:
                file.write(response.content)
            manifest['control_after'] = {
                'file': filename, 'received_at': received_at, 'http_status': response.status_code,
            }
            response.raise_for_status()
            payload = response.json()
            total_after, ids = page_details(payload)
            manifest['control_after']['total'] = total_after
            validate_region(payload, region)
            if len(ids) != min(total_after, 1) or total_after != manifest['unique_vacancies']:
                raise ValueError('Счётчик после сбора не совпал с числом уникальных записей.')
    except (requests.RequestException, ValueError) as error:
        manifest['status'] = 'incomplete'
        manifest['error'] = f'offset={offset}: {error}'
    except KeyboardInterrupt:
        manifest['status'] = 'incomplete'
        manifest['error'] = f'offset={offset}: сбор прерван.'
        raise
    finally:
        manifest['finished_at'] = datetime.now(timezone.utc).isoformat()
        save_manifest(directory, manifest)

    return directory, manifest


def collect_batch(session, regions, raw_dir):
    started = datetime.now(timezone.utc)
    run_id = started.strftime(RUN_ID_FORMAT)
    source_dir = raw_dir / 'trudvsem'
    directory = source_dir / '_batches' / run_id
    directory.mkdir(parents=True, mode=0o700)
    results = {region: {'status': 'pending'} for region in regions}
    summary = {
        'source': 'trudvsem',
        'run_id': run_id,
        'started_at': started.isoformat(),
        'status': 'in_progress',
        'regions': results,
    }
    save_manifest(directory, summary)

    try:
        for region in regions:
            entry = results[region]
            entry.update(status='in_progress', manifest=f'{region}/{run_id}/manifest.json')
            save_manifest(directory, summary)
            try:
                _, manifest = collect_region(session, region, raw_dir, run_id=run_id)
            except KeyboardInterrupt:
                entry.update(status='incomplete', error='Сбор прерван.')
                raise
            entry.update(
                status=manifest['status'],
                expected_total=manifest['expected_total'],
                rows_received=manifest['rows_received'],
                unique_vacancies=manifest['unique_vacancies'],
                error=manifest.get('error'),
            )
            save_manifest(directory, summary)
    finally:
        all_complete = all(entry['status'] == 'complete' for entry in results.values())
        summary['status'] = 'complete' if all_complete else 'incomplete'
        summary['finished_at'] = datetime.now(timezone.utc).isoformat()
        save_manifest(directory, summary)

    return directory, summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choices = parser.add_mutually_exclusive_group(required=True)
    choices.add_argument('--region', action='append', help='Код региона в API. Можно повторять.')
    choices.add_argument('--regions-file', type=Path, help='Текстовый файл с одним кодом на строку.')
    parser.add_argument('--raw-dir', type=Path, default=RAW_DIR, help='Каталог для исходных ответов.')
    args = parser.parse_args()
    regions = args.region
    if args.regions_file is not None:
        try:
            lines = args.regions_file.read_text(encoding='utf-8-sig').splitlines()
        except (OSError, UnicodeError) as error:
            parser.error(f'Не удалось прочитать список регионов. {error}')
        regions = [line.partition('#')[0].strip() for line in lines]
        regions = [region for region in regions if region]
    if not regions:
        parser.error('В списке регионов нет кодов.')
    if any(not region.isascii() or not region.isdecimal() for region in regions):
        parser.error('Код региона должен состоять из цифр.')
    if len(set(regions)) != len(regions):
        parser.error('Коды регионов в списке должны быть уникальными.')

    retry = Retry(total=2, backoff_factor=1, status_forcelist=(429, 502, 503, 504),
                  raise_on_status=False)
    with requests.Session() as session:
        session.mount('https://', HTTPAdapter(max_retries=retry))
        try:
            directory, summary = collect_batch(session, regions, args.raw_dir)
        except KeyboardInterrupt:
            print('Сбор прерван. Полученные страницы и манифесты сохранены.')
            return 130

    for region, result in summary['regions'].items():
        print(f"{region}: {result['status']}, вакансий {result['unique_vacancies']}")
        if result['error']:
            print(result['error'])
    print(f"Сводка выбранных регионов: {summary['status']}")
    print(directory / 'manifest.json')
    return 0 if summary['status'] == 'complete' else 1


if __name__ == '__main__':
    raise SystemExit(main())
