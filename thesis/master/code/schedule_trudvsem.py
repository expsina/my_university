"""Подготовить файл LaunchAgent для ежедневного сбора, без его установки."""

import argparse
import plistlib
import sys
from pathlib import Path

from collect_trudvsem import RAW_DIR


LABEL = 'ru.university.thesis.trudvsem'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hour', type=int, required=True, help='Час запуска по времени Mac.')
    parser.add_argument('--minute', type=int, default=0, help='Минута запуска.')
    parser.add_argument('--raw-dir', type=Path, default=RAW_DIR)
    args = parser.parse_args()
    if not 0 <= args.hour < 24 or not 0 <= args.minute < 60:
        parser.error('Укажите час от 0 до 23 и минуту от 0 до 59.')

    raw_dir = args.raw_dir.expanduser().resolve()
    schedule_dir = raw_dir / 'trudvsem' / '_russia' / 'scheduler'
    schedule_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    collector = Path(__file__).resolve().with_name('collect_russia.py')
    config = {
        'Label': LABEL,
        'ProgramArguments': ['/usr/bin/caffeinate', '-i', sys.executable, '-u', str(collector),
                             '--raw-dir', str(raw_dir)],
        'StartCalendarInterval': {'Hour': args.hour, 'Minute': args.minute},
        'StandardOutPath': str(schedule_dir / 'collect.stdout.log'),
        'StandardErrorPath': str(schedule_dir / 'collect.stderr.log'),
    }
    output = schedule_dir / f'{LABEL}.plist'
    with output.open('wb') as file:
        plistlib.dump(config, file)
    print(output)


if __name__ == '__main__':
    main()
