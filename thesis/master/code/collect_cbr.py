"""Сбор ключевой ставки и официального курса USD/RUB Банка России."""

import argparse
from datetime import date, datetime, timezone
from decimal import InvalidOperation
from pathlib import Path
from xml.etree.ElementTree import ParseError

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from raw_capture import RAW_DIR, save_manifest, save_response, start_capture
from warehouse.cbr import USD_CODE, cbr_rows


CBR = 'https://www.cbr.ru'


def collect(session, raw_dir, series, url, params, start, end):
    print(f'Запрашиваю {series}', flush=True)
    directory, manifest = start_capture(raw_dir, 'cbr', url, params)
    manifest.update({'series': series, 'from': start.isoformat(), 'till': end.isoformat()})
    filename = 'response.xml.gz' if series == 'usd_rub' else 'response.html.gz'
    try:
        response = session.get(url, params=params, timeout=(10, 30))
        manifest['responses'].append(save_response(directory, filename, response))
        response.raise_for_status()
        rows = cbr_rows(response.content, manifest)
        if not rows:
            raise ValueError('Банк России вернул пустой ряд. Проверьте диапазон дат.')
        manifest.update(status='complete', expected_total=len(rows))
    except (requests.RequestException, ValueError, KeyError, InvalidOperation, ParseError) as error:
        manifest.update(status='incomplete', error=str(error))
    finally:
        manifest['finished_at'] = datetime.now(timezone.utc).isoformat()
        save_manifest(directory, manifest)
    print(f"{series}: {manifest.get('error', manifest.get('expected_total'))} · {directory}", flush=True)
    return manifest['status'] == 'complete'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--from', dest='start', type=date.fromisoformat, required=True)
    parser.add_argument('--till', dest='end', type=date.fromisoformat, required=True)
    parser.add_argument('--raw-dir', type=Path, default=RAW_DIR)
    parser.add_argument('--decision', action='append', default=[],
                        help='Идентификатор страницы решения из раздела /rbr/dir_decisions/.')
    args = parser.parse_args()
    if args.start > args.end:
        parser.error('Дата начала позже даты окончания.')
    if any(not identifier or not identifier.replace('-', '').replace('_', '').isalnum()
           for identifier in args.decision):
        parser.error('Ожидался идентификатор решения, например rsd_2026-10-23_20_01.')

    start = args.start.strftime('%d.%m.%Y')
    end = args.end.strftime('%d.%m.%Y')
    tasks = [
        ('key_rate', f'{CBR}/hd_base/KeyRate/',
         {'UniDbQuery.Posted': 'True', 'UniDbQuery.From': start, 'UniDbQuery.To': end}),
        ('usd_rub', f'{CBR}/scripts/XML_dynamic.asp',
         {'date_req1': start, 'date_req2': end, 'VAL_NM_RQ': USD_CODE}),
    ]
    for identifier in dict.fromkeys(args.decision):
        tasks.append(('key_rate_decision', f'{CBR}/rbr/dir_decisions/{identifier}/', {}))
    with requests.Session() as session:
        retries = Retry(total=2, backoff_factor=1, status_forcelist=(429, 502, 503, 504),
                        raise_on_status=False)
        session.mount('https://', HTTPAdapter(max_retries=retries))
        results = [collect(session, args.raw_dir, series, url, params, args.start, args.end)
                   for series, url, params in tasks]
    return int(not all(results))


if __name__ == '__main__':
    raise SystemExit(main())
