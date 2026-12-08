"""Выгружает официальный курс USD/RUB Банка России в CSV для PolyAnalyst."""

import argparse
import csv
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen
from xml.etree import ElementTree
from zoneinfo import ZoneInfo


CBR_URL = "https://www.cbr.ru/scripts/XML_dynamic.asp"
USD_CODE = "R01235"
MIN_POINTS = 5000


def download(start, end):
    query = urlencode({
        "date_req1": start.strftime("%d/%m/%Y"),
        "date_req2": end.strftime("%d/%m/%Y"),
        "VAL_NM_RQ": USD_CODE,
    })
    with urlopen(f"{CBR_URL}?{query}", timeout=40) as response:
        return response.read()


def parse_rates(payload, start, end):
    root = ElementTree.fromstring(payload)
    if root.tag != "ValCurs" or root.get("ID") != USD_CODE:
        raise ValueError("Ожидался XML Банка России с курсом USD/RUB.")

    rates = {}
    for record in root.findall("Record"):
        day = datetime.strptime(record.attrib["Date"], "%d.%m.%Y").date()
        if not start <= day <= end:
            continue
        if day in rates or record.get("Id") != USD_CODE:
            raise ValueError(f"Повторная дата или неверный код валюты: {day}.")
        nominal = int(record.findtext("Nominal", "0"))
        value = Decimal(record.findtext("Value", "").replace(",", "."))
        if nominal < 1 or not value.is_finite() or value <= 0:
            raise ValueError(f"Некорректный курс или номинал: {day}.")
        rates[day] = value / nominal

    if len(rates) < MIN_POINTS:
        raise ValueError(f"Получено {len(rates)} точек, нужно минимум {MIN_POINTS}.")
    return sorted(rates.items())


def write_csv(output, rates):
    with output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(["date", "usd_rub", "change_pct"])
        previous = None
        for day, rate in rates:
            change = "" if previous is None else f"{100 * (rate / previous - 1):.8f}"
            writer.writerow([day.isoformat(), format(rate, "f"), change])
            previous = rate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2000, 1, 1),
                        help="Начало периода (ГГГГ-ММ-ДД), по умолчанию 2000-01-01")
    parser.add_argument("--end", type=date.fromisoformat,
                        default=datetime.now(ZoneInfo("Europe/Moscow")).date(),
                        help="Конец периода (ГГГГ-ММ-ДД), по умолчанию текущая дата в Москве")
    parser.add_argument("--xml", type=Path, help="Сохранённый XML Банка России")
    parser.add_argument("--output", type=Path,
                        default=Path(__file__).with_name("usd_rub.csv"),
                        help="Путь к CSV, по умолчанию usd_rub.csv рядом со скриптом")
    args = parser.parse_args()
    if args.start > args.end:
        parser.error("Дата начала позже даты окончания.")

    try:
        payload = args.xml.read_bytes() if args.xml else download(args.start, args.end)
        rates = parse_rates(payload, args.start, args.end)
        write_csv(args.output, rates)
    except (OSError, URLError, ValueError, KeyError, InvalidOperation, ElementTree.ParseError) as error:
        parser.exit(1, f"Ошибка выгрузки: {error}\n")

    print(f"{args.output}: {len(rates)} точек, {rates[0][0]} — {rates[-1][0]}.")


if __name__ == "__main__":
    main()
