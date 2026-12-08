"""Сохранение оригинальных XLSX из мониторинга предприятий Банка России."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from zipfile import BadZipFile, ZipFile

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from raw_capture import RAW_DIR, save_manifest, save_response, start_capture


CATALOG = 'https://www.cbr.ru/statistics/ddkp/mp/'
WORKBOOKS = (
    'Данные опросов',
    'Данные опросов по группам',
    'Данные опросов по ГУ',
    'Данные опросов по факторам',
)


def workbook_links(payload):
    page = BeautifulSoup(payload, 'html.parser', from_encoding='utf-8')
    files = {}
    for item in page.select('.document-regular_inner'):
        for link in item.select('a[href$=".xlsx"]'):
            title = link.get_text(' ', strip=True)
            if title not in WORKBOOKS:
                continue
            url = urljoin(CATALOG, link['href'])
            if title in files or urlsplit(url).netloc != 'www.cbr.ru' or not url.startswith('https://'):
                raise ValueError(f'Некорректная или повторная ссылка в каталоге: {title}.')
            day = item.get_text(' ', strip=True).split(maxsplit=1)[0]
            files[title] = (url, datetime.strptime(day, '%d.%m.%Y').date().isoformat())
    return files


def save_workbook(session, directory, title, url, published_on):
    response = session.get(url, timeout=(10, 60), allow_redirects=False)
    if response.status_code != 200:
        raise ValueError(f'Банк России вернул HTTP {response.status_code}.')
    with ZipFile(BytesIO(response.content)) as archive:
        if 'xl/workbook.xml' not in archive.namelist() or archive.testzip() is not None:
            raise ValueError('Ответ не является целой книгой XLSX.')
    filename = Path(urlsplit(url).path).name
    if (directory / filename).exists():
        raise ValueError(f'Повторное имя файла: {filename}.')
    entry = save_response(directory, filename, response, compress=False)
    return dict(entry, title=title, url=url, published_on=published_on,
                sha256=sha256(response.content).hexdigest(), bytes=len(response.content))


def collect(session, raw_dir):
    directory, manifest = start_capture(raw_dir, 'cbr_monitoring', CATALOG, {})
    manifest.update(expected_workbooks=len(WORKBOOKS), errors=[])
    try:
        response = session.get(CATALOG, timeout=(10, 30))
        manifest['responses'].append(dict(save_response(directory, 'catalog.html.gz', response),
                                          kind='catalog', url=CATALOG))
        response.raise_for_status()
        links = workbook_links(response.content)
        for title in WORKBOOKS:
            print(f'ЦБ: {title}', flush=True)
            if title not in links:
                manifest['errors'].append(f'{title}: ссылка отсутствует в каталоге.')
                continue
            try:
                manifest['responses'].append(save_workbook(session, directory, title, *links[title]))
            except (requests.RequestException, OSError, ValueError, BadZipFile) as error:
                manifest['errors'].append(f'{title}: {error}')
    except (requests.RequestException, OSError, ValueError) as error:
        manifest['errors'].append(f'Каталог: {error}')
    finally:
        manifest['finished_at'] = datetime.now(timezone.utc).isoformat()
        all_saved = len(manifest['responses']) == len(WORKBOOKS) + 1
        manifest['status'] = 'complete' if all_saved and not manifest['errors'] else 'incomplete'
        save_manifest(directory, manifest)
    for error in manifest['errors']:
        print(error, flush=True)
    print(f"{manifest['status']} · {directory / 'manifest.json'}", flush=True)
    return manifest['status'] == 'complete'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--raw-dir', type=Path, default=RAW_DIR)
    args = parser.parse_args()
    with requests.Session() as session:
        retries = Retry(total=2, backoff_factor=1, status_forcelist=(429, 502, 503, 504),
                        raise_on_status=False)
        session.mount('https://', HTTPAdapter(max_retries=retries))
        return int(not collect(session, args.raw_dir))


if __name__ == '__main__':
    raise SystemExit(main())
