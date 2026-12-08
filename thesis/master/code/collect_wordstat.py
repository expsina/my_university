"""Сбор исторической динамики поисковых запросов через Яндекс Wordstat."""

import argparse
import json
import os
import sys
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import requests
from dotenv import dotenv_values

from raw_capture import RAW_DIR, save_manifest, save_response, start_capture


URL = 'https://searchapi.api.cloud.yandex.net/v2/wordstat/dynamics'
ENV_FILE = Path(__file__).resolve().parents[3] / '.env'
PUBLISHED_THROUGH = date(2026, 10, 7)  # Ограничение из документации, предупреждение при запуске.


def period_dates(start, end, period):
    if start > end:
        raise ValueError('Дата начала позже даты окончания.')
    if period == 'monthly':
        if start.day != 1 or end.day != monthrange(end.year, end.month)[1]:
            raise ValueError('Для месяцев укажите первый и последний день месяца.')
        months = (end.year - start.year) * 12 + end.month - start.month + 1
        first = start.year * 12 + start.month - 1
        return {date(month // 12, month % 12 + 1, 1) for month in range(first, first + months)}
    if period == 'weekly' and (start.weekday() != 0 or end.weekday() != 6):
        raise ValueError('Для недель дата начала должна быть понедельником, а окончания — воскресеньем.')
    step = 7 if period == 'weekly' else 1
    return {start + timedelta(days=offset) for offset in range(0, (end - start).days + 1, step)}


def make_parameters(phrase, start, end, period, regions, device):
    return {
        'phrase': phrase, 'period': f'PERIOD_{period.upper()}',
        'fromDate': f'{start.isoformat()}T00:00:00Z', 'toDate': f'{end.isoformat()}T00:00:00Z',
        'regions': regions, 'devices': [f'DEVICE_{device.upper()}'],
    }


def read_credentials(env_file):
    values = dotenv_values(env_file, interpolate=False) if env_file.is_file() else {}
    names = ('YANDEX_API_KEY', 'YANDEX_FOLDER_ID')
    credentials = tuple(os.environ.get(name) or values.get(name) for name in names)
    if not all(credentials):
        raise ValueError('Задайте YANDEX_API_KEY и YANDEX_FOLDER_ID в окружении или в .env.')
    return credentials


def result_dates(payload, expected):
    if not isinstance(payload, dict) or not isinstance(payload.get('results', []), list):
        raise ValueError('В ответе Wordstat изменился формат results.')
    dates = set()
    for row in payload.get('results', []):
        timestamp = datetime.fromisoformat(row['date'])
        day = timestamp.date()
        if timestamp.tzinfo is None or day not in expected or day in dates:
            raise ValueError(f'Некорректная или повторная дата Wordstat: {day}.')
        count = str(row['count'])
        share = Decimal(str(row['share']))
        if not count.isascii() or not count.isdecimal() or not share.is_finite() or share < 0:
            raise ValueError(f'Некорректные count или share за {day}.')
        dates.add(day)
    return dates


def collect_dynamics(session, parameters, expected, credentials, raw_dir):
    directory, manifest = start_capture(raw_dir, 'wordstat', URL, parameters)
    manifest.update(expected_periods=len(expected), rows=0)
    api_key, folder_id = credentials
    try:
        response = session.post(URL, json={**parameters, 'folderId': folder_id},
                                headers={'Authorization': f'Api-Key {api_key}'},
                                timeout=(10, 40), allow_redirects=False)
        if response.status_code != 200:
            manifest['http_status'] = response.status_code
            manifest['received_at'] = datetime.now(timezone.utc).isoformat()
            raise ValueError(f'Wordstat вернул HTTP {response.status_code}.')
        manifest['responses'].append(save_response(directory, 'dynamics.json.gz', response))
        dates = result_dates(response.json(), expected)
        missing = sorted(day.isoformat() for day in expected - dates)
        manifest.update(rows=len(dates), missing_periods=missing,
                        status='incomplete' if missing else 'complete')
    except (requests.RequestException, ValueError, KeyError, TypeError, InvalidOperation) as error:
        manifest.update(status='incomplete', error=str(error))
    finally:
        manifest['finished_at'] = datetime.now(timezone.utc).isoformat()
        save_manifest(directory, manifest)
    return directory, manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phrase', required=True)
    parser.add_argument('--from', dest='start', required=True, type=date.fromisoformat)
    parser.add_argument('--till', dest='end', required=True, type=date.fromisoformat)
    parser.add_argument('--period', choices=('daily', 'weekly', 'monthly'), default='weekly')
    parser.add_argument('--region', action='append', default=[], help='Код Яндекса, можно повторить.')
    parser.add_argument('--device', choices=('all', 'desktop', 'phone', 'tablet'), default='all')
    parser.add_argument('--raw-dir', type=Path, default=RAW_DIR)
    parser.add_argument('--env-file', type=Path, default=ENV_FILE)
    parser.add_argument('--plan', action='store_true', help='Показать параметры без отправки запроса.')
    args = parser.parse_args()
    phrase = args.phrase.strip()
    if not 1 <= len(phrase) <= 400:
        parser.error('Длина фразы должна быть от 1 до 400 символов.')
    if len(args.region) > 100 or any(not r.isascii() or not r.isdecimal() for r in args.region):
        parser.error('Укажите до 100 числовых кодов регионов Яндекса.')
    try:
        expected = period_dates(args.start, args.end, args.period)
        parameters = make_parameters(phrase, args.start, args.end, args.period, args.region, args.device)
        if args.end > PUBLISHED_THROUGH:
            print('Документация Wordstat сообщает об отсутствии данных после 7 октября 2026 года.',
                  file=sys.stderr)
        if args.plan:
            print(json.dumps(parameters, ensure_ascii=False, indent=2))
            return 0
        credentials = read_credentials(args.env_file)
    except (OSError, ValueError) as error:
        parser.error(str(error))

    with requests.Session() as session:
        directory, manifest = collect_dynamics(session, parameters, expected, credentials, args.raw_dir)
    print(f"Wordstat: {manifest['status']}, периодов {manifest['rows']} из {len(expected)}")
    print(directory / 'manifest.json')
    if 'error' in manifest:
        print(manifest['error'])
    return int(manifest['status'] != 'complete')


if __name__ == '__main__':
    raise SystemExit(main())
