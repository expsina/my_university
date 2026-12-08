"""Загрузка завершённых выгрузок из RAW в локальную базу DuckDB."""

import argparse
import csv
import gzip
import json
import sys
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree.ElementTree import ParseError

import duckdb
import pyarrow as pa

from cbr import cbr_rows


HERE = Path(__file__).resolve().parent
DATA_DIR = HERE.parents[1] / 'data'
SOURCES = ('trudvsem', 'moex', 'wordstat', 'cbr')
COMPLETE = {'complete', 'consistent', 'empty'}
FACTS = {'trudvsem': 'staging.vacancies', 'moex': 'staging.moex_daily',
         'wordstat': 'staging.wordstat_dynamics', 'cbr': 'staging.cbr_observations'}


def read_json(path):
    with path.open(encoding='utf-8') as file:
        return json.load(file)


def timestamp(value):
    if value is None or value == '':
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ValueError(f'В отметке времени отсутствует часовой пояс: {value}.')
    return parsed


def region_code(value):
    value = str(value)
    if value.isascii() and value.isdecimal():
        if len(value) == 2:
            return value.ljust(13, '0')
        if len(value) == 13:
            return value
    raise ValueError(f'Неизвестный формат кода региона: {value!r}.')


def insert_rows(db, table, rows, *, update=False):
    if not rows:
        return
    db.register('incoming_rows', pa.Table.from_pylist(rows))
    try:
        action = 'INSERT OR REPLACE' if update else 'INSERT'
        db.execute(f'{action} INTO {table} BY NAME SELECT * FROM incoming_rows')
    finally:
        db.unregister('incoming_rows')


def load_regions(db):
    with (DATA_DIR / 'reference' / 'trudvsem_regions.tsv').open(encoding='utf-8') as file:
        regions = [dict(region_code=row['code'], region_name=row['name'],
                        national_scope=row['national_scope'] == 'yes')
                   for row in csv.DictReader(file, delimiter='\t')]
    insert_rows(db, 'staging.trudvsem_regions', regions, update=True)


def capture_metadata(root, path, source, manifest):
    relative = path.relative_to(root)
    scope = 'preview' if source == 'moex' else 'source'
    batch = None
    batch_status = None
    region = None
    daily = False
    expected = manifest.get('expected_total')
    if source == 'trudvsem':
        if 'region' not in manifest:
            return None
        region = region_code(manifest['region'])
        expected = manifest.get('expected_total', manifest.get('total_before'))
        group = relative.parts[1]
        if group in ('_russia', '_pilots'):
            batch = root.joinpath(*relative.parts[:3], 'manifest.json')
            if group == '_russia':
                parent = read_json(batch)
                if not parent.get('finished_at'):
                    return None
                scope = parent['scope']
                batch_status = parent['status']
                if parent.get('mode') == 'daily':
                    attempts = parent['regions'].get(region, {}).get('attempts', [])
                    daily = bool(attempts and attempts[-1]['manifest'] == path.relative_to(batch.parent).as_posix())
            else:
                scope = 'pilot'
        else:
            scope = 'regional'
            batch = root / 'trudvsem' / '_batches' / path.parent.name / 'manifest.json'
    elif source == 'wordstat':
        expected = manifest.get('expected_periods')
    return dict(capture_id=relative.as_posix(), source=source, scope=scope, region_code=region,
                batch_manifest=batch.relative_to(root).as_posix() if batch and batch.is_file() else None,
                batch_status=batch_status, source_status=manifest['status'],
                started_at=timestamp(manifest['started_at']), finished_at=timestamp(manifest['finished_at']),
                expected_records=expected, loaded_records=None, source_error=manifest.get('error')), daily


def raw_responses(root, path, manifest, capture, range_events):
    log_path = path.with_name('requests.jsonl')
    if log_path.is_file():
        entries = [(event, 'control' if 'control' in event else 'data')
                   for event in range_events if 'file' in event]
    else:
        entries = [(event, event.get('kind', 'data'))
                   for event in manifest.get('pages', manifest.get('responses', [])) if 'file' in event]
        if 'control_after' in manifest:
            entries.append((manifest['control_after'], 'control'))
    for event, kind in entries:
        filename = event['file']
        if Path(filename).name != filename:
            raise ValueError(f'Некорректное имя исходного файла: {filename}.')
        source_file = path.with_name(filename)
        received = timestamp(event['received_at'])
        if not source_file.is_file() or not (capture['started_at'] <= received <= capture['finished_at']):
            raise ValueError(f'Исходный файл отсутствует или время получения некорректно: {source_file}.')
        yield dict(capture_id=capture['capture_id'], file_path=source_file.relative_to(root).as_posix(),
                   kind=kind, received_at=received, http_status=event.get('http_status'))


def vacancy_rows(payload, capture):
    for item in payload['results'].get('vacancies', []):
        row = item['vacancy']
        code = region_code(row['region']['region_code'])
        if code != capture['region_code']:
            raise ValueError(f'Код из ответа {code} отличается от кода выгрузки {capture["region_code"]}.')
        if not isinstance(row['id'], str) or not row['id'].strip():
            raise ValueError('У вакансии отсутствует идентификатор.')
        created = row.get('creation-date')
        yield dict(vacancy_id=row['id'], region_code=code,
                   specialisation=(row.get('category') or {}).get('specialisation') or None,
                   job_name=row.get('job-name'), employer_code=(row.get('company') or {}).get('companycode'),
                   created_on=date.fromisoformat(created[:10]) if created else None,
                   modified_at=timestamp(row.get('date_modify')),
                   salary_min=Decimal(str(row['salary_min'])) if row.get('salary_min') is not None else None,
                   salary_max=Decimal(str(row['salary_max'])) if row.get('salary_max') is not None else None,
                   currency=row.get('currency') or None, work_places=row.get('work_places'))


def moex_rows(payload, _manifest):
    table = payload['history']
    for values in table['data']:
        row = dict(zip(table['columns'], values, strict=True))
        yield dict(instrument=row['SECID'], board=row['BOARDID'], trade_date=date.fromisoformat(row['TRADEDATE']),
                   close_value=row['CLOSE'], open_value=row.get('OPEN'), high_value=row.get('HIGH'),
                   low_value=row.get('LOW'), currency=row.get('CURRENCYID'))


def wordstat_rows(payload, manifest):
    params = manifest['parameters']
    for row in payload.get('results', []):
        yield dict(period_start=timestamp(row['date']).date(), phrase=params['phrase'], period=params['period'],
                   region_ids=params['regions'], devices=params['devices'],
                   query_count=int(row['count']), query_share=float(row['share']))


def load_facts(db, root, source, manifest, capture, responses, *, table=None):
    handler = {'trudvsem': vacancy_rows, 'moex': moex_rows, 'wordstat': wordstat_rows,
               'cbr': cbr_rows}[source]
    context = capture if source == 'trudvsem' else manifest
    destination = table or FACTS[source]
    rows = []
    total = 0
    for response in responses:
        if response['kind'] != 'data':
            continue
        with gzip.open(root / response['file_path'], 'rb') as file:
            payload = file.read() if source == 'cbr' else json.load(file)
        for row in handler(payload, context):
            rows.append(dict(capture_id=capture['capture_id'], source_file=response['file_path'],
                             received_at=response['received_at'], **row))
        if len(rows) >= 4096:
            insert_rows(db, destination, rows)
            total += len(rows)
            rows.clear()
    insert_rows(db, destination, rows)
    total += len(rows)
    if table is None and total != capture['expected_records']:
        raise ValueError(f'Найдено {total} строк, в манифесте ожидается {capture["expected_records"]}.')
    return total


def load_daily_vacancies(db, root, manifest, capture, responses, range_events):
    db.execute('CREATE TEMP TABLE vacancy_rows_in_capture AS FROM staging.vacancies LIMIT 0')
    raw_count = load_facts(db, root, 'trudvsem', manifest, capture, responses,
                           table='vacancy_rows_in_capture')
    unique_count = db.execute('''
        INSERT INTO staging.vacancies BY NAME
        SELECT * FROM vacancy_rows_in_capture
        QUALIFY row_number() OVER (
            PARTITION BY vacancy_id
            ORDER BY received_at DESC, modified_at DESC NULLS LAST, source_file DESC,
                     job_name, specialisation, employer_code, created_on,
                     salary_min, salary_max, currency, work_places
        ) = 1
    ''').fetchone()[0]
    db.execute('DROP TABLE vacancy_rows_in_capture')
    failed_ranges = [f"{event['modifiedFrom'] or '…'} — {event['modifiedTo'] or '…'}"
                     for event in range_events if 'request' in event and 'error' in event]
    totals = [page['total'] for page in manifest.get('pages', []) if page.get('kind') == 'data']
    totals.extend(total for total in (capture['expected_records'], manifest.get('total_after'))
                  if total is not None)
    insert_rows(db, 'staging.vacancy_capture_quality', [dict(
        capture_id=capture['capture_id'], api_total_after=manifest.get('total_after'),
        api_total_min=min(totals, default=None), api_total_max=max(totals, default=None),
        rows_received=raw_count, duplicate_rows=raw_count - unique_count,
        missing_offsets=manifest.get('missing_offsets', []), short_offsets=manifest.get('short_offsets', []),
        failed_ranges=failed_ranges, pending_ranges=manifest.get('pending_windows', 0),
    )])
    if any(response['kind'] == 'data' for response in responses) or (
            capture['expected_records'] == manifest.get('total_after') == 0):
        capture['loaded_records'] = unique_count


def import_capture(db, root, path, source):
    capture_id = path.relative_to(root).as_posix()
    if db.execute('SELECT 1 FROM raw.captures WHERE capture_id = ?', [capture_id]).fetchone():
        return False
    manifest = read_json(path)
    if not manifest.get('finished_at') or manifest['status'] == 'in_progress':
        return False
    metadata = capture_metadata(root, path, source, manifest)
    if metadata is None:
        return False
    capture, daily = metadata
    log_path = path.with_name('requests.jsonl')
    range_events = []
    if log_path.is_file():
        with log_path.open(encoding='utf-8') as file:
            range_events = [json.loads(line) for line in file]
    responses = list(raw_responses(root, path, manifest, capture, range_events))
    db.begin()
    try:
        if daily:
            load_daily_vacancies(db, root, manifest, capture, responses, range_events)
        elif capture['source_status'] in COMPLETE:
            capture['loaded_records'] = load_facts(db, root, source, manifest, capture, responses)
        insert_rows(db, 'raw.captures', [capture])
        insert_rows(db, 'raw.responses', responses)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--raw-dir', type=Path, default=DATA_DIR / 'raw')
    parser.add_argument('--db', type=Path, default=DATA_DIR / 'warehouse.duckdb')
    args = parser.parse_args()
    root = args.raw_dir.expanduser().resolve()
    db_path = args.db.expanduser().resolve()
    if not root.is_dir():
        parser.error(f'Каталог RAW не найден: {root}')
    db_path.parent.mkdir(parents=True, exist_ok=True)

    added = errors = 0
    with duckdb.connect(str(db_path)) as db:
        db.execute("SET TimeZone = 'UTC'")
        db.execute((HERE / 'schema.sql').read_text(encoding='utf-8'))
        load_regions(db)
        for source in SOURCES:
            for path in sorted((root / source).rglob('manifest.json')):
                try:
                    added += import_capture(db, root, path, source)
                except (OSError, KeyError, TypeError, ValueError, InvalidOperation, ParseError,
                        duckdb.Error, pa.ArrowException) as error:
                    errors += 1
                    print(f'{path.relative_to(root)}: {error}', file=sys.stderr)
        print(f'{db_path}\nНовых выгрузок: {added}, ошибок: {errors}')
        for table in FACTS.values():
            print(f'{table}: {db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]}')
    return int(errors > 0)


if __name__ == '__main__':
    raise SystemExit(main())
