"""Общие пути и метаданные исходных выгрузок."""

import gzip
import json
from datetime import datetime, timezone
from pathlib import Path


RAW_DIR = Path(__file__).resolve().parents[1] / 'data' / 'raw'
RUN_ID_FORMAT = '%Y%m%dT%H%M%S.%fZ'


def save_manifest(directory, manifest):
    temporary = directory / 'manifest.tmp'
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(directory / 'manifest.json')


def start_capture(raw_dir, source, url, parameters):
    started = datetime.now(timezone.utc)
    directory = raw_dir / source / started.strftime(RUN_ID_FORMAT)
    directory.mkdir(parents=True, mode=0o700)
    manifest = dict(source=source, url=url, parameters=parameters, started_at=started.isoformat(),
                    status='in_progress', responses=[])
    save_manifest(directory, manifest)
    return directory, manifest


def save_response(directory, filename, response, *, compress=True):
    received_at = datetime.now(timezone.utc).isoformat()
    open_file = gzip.open if compress else open
    with open_file(directory / filename, 'wb') as file:
        file.write(response.content)
    return dict(file=filename, received_at=received_at, http_status=response.status_code)
