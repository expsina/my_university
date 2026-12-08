"""Сбор дневной истории индексов Московской биржи через ISS."""

import argparse
import math
from datetime import date, datetime, timezone
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from raw_capture import RAW_DIR, save_manifest, save_response, start_capture


BOARD = 'SNDX'
DEFAULT_INSTRUMENT = 'IMOEX'
INDEX_BASKET = (DEFAULT_INSTRUMENT, 'MOEXOG', 'MOEXFN', 'MOEXMM', 'MOEXCN', 'RGBI')
HISTORY_PATH = f'iss.moex.com/iss/history/engines/stock/markets/index/boards/{BOARD}/securities'


def read_history(payload):
    try:
        cursor = payload['history.cursor']
        history = payload['history']
        rows = [dict(zip(history['columns'], row, strict=True)) for row in history['data']]
        (cursor_row,) = cursor['data']
        cursor_fields = dict(zip(cursor['columns'], cursor_row, strict=True))
        index, total, page_size = (cursor_fields[name] for name in ('INDEX', 'TOTAL', 'PAGESIZE'))
        if any(type(value) is not int for value in (index, total, page_size)) or page_size <= 0:
            raise ValueError('Некорректный курсор истории ISS.')
        return index, total, page_size, rows
    except (KeyError, TypeError) as error:
        raise ValueError('В ответе ISS отсутствует история или курсор.') from error


def check_history(rows, start_date, end_date, last_date, instrument=DEFAULT_INSTRUMENT):
    for row in rows:
        tradedate = date.fromisoformat(row['TRADEDATE'])
        if row['SECID'] != instrument or row['BOARDID'] != BOARD:
            raise ValueError('ISS вернул другой индекс или режим торгов.')
        if not start_date <= tradedate <= end_date or (last_date is not None and tradedate <= last_date):
            raise ValueError(f'Некорректная или повторная дата торгов: {tradedate}.')
        close = row['CLOSE']
        if type(close) not in (int, float) or not math.isfinite(close):
            raise ValueError(f'Нет числового значения CLOSE за {tradedate}.')
        last_date = tradedate
    return last_date


def collect_history(session, start_date, end_date, raw_dir, *, instrument=DEFAULT_INSTRUMENT, https=False):
    url = f'{"https" if https else "http"}://{HISTORY_PATH}/{instrument}.json'
    parameters = {'from': start_date.isoformat(), 'till': end_date.isoformat(),
                  'iss.meta': 'off', 'iss.only': 'history,history.cursor'}
    directory, manifest = start_capture(raw_dir, 'moex', url, parameters)
    manifest.update(index=instrument, board=BOARD, rows=0, expected_total=None)
    start = 0
    first_date = last_date = None
    try:
        while True:
            response = session.get(url, params={**parameters, 'start': start}, timeout=(10, 30),
                                   allow_redirects=False)
            entry = save_response(directory, f'page_{start:06d}.json.gz', response)
            manifest['responses'].append(dict(start=start, **entry))
            if response.status_code != 200:
                raise ValueError(f'ISS вернул HTTP {response.status_code}.')
            index, total, page_size, rows = read_history(response.json())
            if manifest['expected_total'] is None:
                manifest['expected_total'] = total
            manifest['responses'][-1].update(total=total, rows=len(rows))
            if (index != start or total != manifest['expected_total'] or total < start
                    or len(rows) != min(page_size, total - start)):
                raise ValueError('Страница ISS не совпадает с курсором или общим счётчиком.')
            last_date = check_history(rows, start_date, end_date, last_date, instrument)
            if first_date is None and rows:
                first_date = rows[0]['TRADEDATE']
            start += len(rows)
            manifest.update(rows=start, first_trade_date=first_date,
                            last_trade_date=last_date.isoformat() if last_date else None)
            if start == total:
                manifest['status'] = 'complete' if total else 'empty'
                break
            save_manifest(directory, manifest)
    except (requests.RequestException, ValueError, KeyError, TypeError) as error:
        manifest.update(status='incomplete', error=str(error))
    finally:
        manifest['finished_at'] = datetime.now(timezone.utc).isoformat()
        save_manifest(directory, manifest)
    return directory, manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--from', dest='start', required=True, type=date.fromisoformat)
    parser.add_argument('--till', dest='end', required=True, type=date.fromisoformat)
    parser.add_argument('--raw-dir', type=Path, default=RAW_DIR)
    parser.add_argument('--https', action='store_true', help='Использовать HTTPS с проверкой сертификата.')
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument('--basket', action='store_true', help='Собрать все шесть индексов.')
    selection.add_argument('--instrument', action='append', choices=INDEX_BASKET,
                           help='Собрать указанный индекс. Можно повторить. По умолчанию IMOEX.')
    args = parser.parse_args()
    if args.start > args.end:
        parser.error('Дата начала позже даты окончания.')

    instruments = INDEX_BASKET if args.basket else dict.fromkeys(args.instrument or (DEFAULT_INSTRUMENT,))
    failed = False
    with requests.Session() as session:
        retries = Retry(total=2, backoff_factor=1, status_forcelist=(429, 502, 503, 504),
                        raise_on_status=False)
        session.mount('https://' if args.https else 'http://', HTTPAdapter(max_retries=retries))
        for instrument in instruments:
            print(f'Запрашиваю {instrument} за {args.start} — {args.end}', flush=True)
            directory, manifest = collect_history(session, args.start, args.end, args.raw_dir,
                                                  instrument=instrument, https=args.https)
            print(f"{instrument}: {manifest['status']}, торговых дат {manifest['rows']}", flush=True)
            print(directory / 'manifest.json', flush=True)
            if manifest['status'] == 'incomplete':
                print(manifest['error'], flush=True)
                failed = True
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
