"""Разбор исходных ответов Банка России."""

import re
from datetime import date, datetime
from decimal import Decimal
from xml.etree import ElementTree

from bs4 import BeautifulSoup


USD_CODE = 'R01235'
MONTHS = ('января февраля марта апреля мая июня июля августа сентября октября ноября декабря').split()
RUSSIAN_DATE = r'(\d{1,2})\s+(' + '|'.join(MONTHS) + r')\s+(\d{4}) года'


def parse_date(value):
    return datetime.strptime(value, '%d.%m.%Y').date()


def parse_number(value):
    number = Decimal(value.strip().replace(',', '.'))
    if not number.is_finite() or number <= 0:
        raise ValueError(f'Некорректное значение Банка России: {value!r}.')
    return number


def russian_date(groups):
    day, month, year = groups
    return date(int(year), MONTHS.index(month) + 1, int(day))


def currency_rows(payload, start, end):
    root = ElementTree.fromstring(payload)
    if (root.tag != 'ValCurs' or root.get('ID') != USD_CODE
            or parse_date(root.attrib['DateRange1']) != start
            or parse_date(root.attrib['DateRange2']) != end):
        raise ValueError('Ответ XML не соответствует запросу USD/RUB.')
    for record in root.findall('Record'):
        if record.attrib['Id'] != USD_CODE or record.findtext('Nominal') != '1':
            raise ValueError('Ожидался курс за один доллар США.')
        yield dict(effective_on=parse_date(record.attrib['Date']),
                   value=parse_number(record.findtext('Value', '')), announced_on=None)


def rate_rows(payload):
    page = BeautifulSoup(payload, 'html.parser', from_encoding='utf-8')
    for row in page.select('table.data tr'):
        cells = row.find_all('td', recursive=False)
        if cells:
            day, value = (cell.get_text(strip=True) for cell in cells)
            yield dict(effective_on=parse_date(day), value=parse_number(value), announced_on=None)


def decision_row(payload):
    page = BeautifulSoup(payload, 'html.parser', from_encoding='utf-8')
    document = page.select_one('.landing-text')
    text = ' '.join(document.get_text(' ', strip=True).split()) if document else ''
    meeting = re.search(RUSSIAN_DATE + r' принял решение', text)
    decision = re.search(r'Установить с\s+' + RUSSIAN_DATE
                         + r' ключевую ставку Банка России на уровне ([\d,]+) процент', text)
    if not meeting or not decision:
        raise ValueError('В решении не найдены дата заседания, дата начала действия или ставка.')
    announced_on = russian_date(meeting.groups())
    effective_on = russian_date(decision.groups()[:3])
    if effective_on < announced_on:
        raise ValueError('Дата действия ставки предшествует решению.')
    return dict(effective_on=effective_on, value=parse_number(decision[4]), announced_on=announced_on)


def cbr_rows(payload, manifest):
    series = manifest['series']
    start = date.fromisoformat(manifest['from'])
    end = date.fromisoformat(manifest['till'])
    if series == 'usd_rub':
        rows = list(currency_rows(payload, start, end))
    elif series == 'key_rate':
        rows = list(rate_rows(payload))
    elif series == 'key_rate_decision':
        rows = [decision_row(payload)]
    else:
        raise ValueError(f'Неизвестный ряд Банка России: {series}.')
    days = [row['announced_on'] or row['effective_on'] for row in rows]
    if len(days) != len(set(days)) or any(not start <= day <= end for day in days):
        raise ValueError('Ответ Банка России содержит повторные даты или даты вне запроса.')
    return [dict(series=series, **row) for row in rows]
