"""Загрузка USD/RUB и подготовка одной таблицы для двух горизонтов PolyAnalyst."""

import argparse
import csv
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
EXPORTER = HERE.parent / "pr6" / "export_usd_rub.py"
HORIZONS = (5, 20)


def read_rates(source):
    dates, rates = [], []
    with source.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream, delimiter=";"):
            day, rate = date.fromisoformat(row["date"]), Decimal(row["usd_rub"])
            if dates and day <= dates[-1]:
                raise ValueError(f"Даты должны строго возрастать: {day}")
            if not rate.is_finite() or rate <= 0:
                raise ValueError(f"Ошибка курса за {day}")
            dates.append(day)
            rates.append(rate)
    if len(rates) < 5000:
        raise ValueError("Для практики нужно не менее 5000 наблюдений.")
    return dates, rates


def split(i, h, cut, n):
    # i — индекс известной котировки, cut — индекс первого отложенного факта.
    if i < 20:
        return "warmup"
    if i + h < cut:
        return "train"
    if i < cut - 1:
        return "gap"
    if i + h < n:
        return "test"
    return "future" if i == n - 1 else "pending"


def prepare(dates, rates, output):
    n = len(rates)
    cut = n * 9 // 10
    header = ["step", "date", "usd_rub", "d1", "d5", "d20", "ma20", "residual"]
    for h in HORIZONS:
        header.extend([f"set{h}", f"date{h}", f"y{h}"])
    with output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter=";", lineterminator="\n")
        writer.writerow(header)
        for i, value in enumerate(rates):
            row = [i + 1, dates[i], value]
            row.extend(value - rates[i - k] if i >= k else "" for k in (1, 5, 20))
            if i >= 19:
                mean = sum(rates[i-19:i+1]) / 20
                row.extend([mean, value - mean])
            else:
                row.extend(["", ""])
            for h in HORIZONS:
                row.append(split(i, h, cut, n))
                row.extend([dates[i+h], rates[i+h]] if i+h < n else ["", ""])
            writer.writerow(row)
    print(f"{output}: {n} строк, {dates[0]} — {dates[-1]}. Обучение по {dates[cut-1]}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--source", type=Path, help="Сохранённый CSV из практики № 6 или № 7")
    source.add_argument("--download", action="store_true", help="Загрузить ряд из ЦБ через скрипт практики № 6")
    parser.add_argument("--end", type=date.fromisoformat, help="Дата окончания загрузки, по умолчанию сегодня")
    parser.add_argument("--output", type=Path, default=HERE / "pa_usd_rub.csv")
    args = parser.parse_args()
    if args.end and not args.download:
        parser.error("--end используется вместе с --download")
    raw = args.source or HERE / "usd_rub.csv"
    if args.output.resolve() == raw.resolve():
        parser.error("Укажите другой путь для результата, чтобы сохранить исходные данные.")
    if args.download:
        with TemporaryDirectory() as tmp:
            raw = Path(tmp) / "rates.csv"
            cmd = [sys.executable, str(EXPORTER), "--output", str(raw)]
            if args.end:
                cmd.extend(["--end", args.end.isoformat()])
            subprocess.run(cmd, check=True)
            dates, rates = read_rates(raw)
    else:
        dates, rates = read_rates(raw)
    prepare(dates, rates, args.output)


if __name__ == "__main__":
    main()
