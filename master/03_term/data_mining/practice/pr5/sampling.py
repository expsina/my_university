# -*- coding: utf-8 -*-
"""
Сэмплирование pa_articles.csv под квоту PolyAnalyst (~143 МБ) с фильтрами:
- только русскоязычные тексты;
- отсев мусора из спецсимволов;
- стратификация по рубрикам ГРНТИ + ограничение длины.
"""
import os
import re
from pathlib import Path

import pandas as pd

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "pr5"
SRC = DATA_DIR / "pa_articles.csv"
OUT = DATA_DIR / "pa_articles_sample.csv"

PER_RUBRIC = 15      # статей на каждую рубрику ГРНТИ
MAX_WORDS  = 3000    # обрезать текст до N слов
MIN_WORDS  = 150     # выбрасывать слишком короткие

MIN_CYR   = 0.70     # минимум 70% кириллицы среди букв текста
MAX_GARBAGE = 0.30   # максимум 30% символов вне слов/пробелов

CYR   = re.compile(r"[а-яёА-ЯЁ]")
LATIN = re.compile(r"[a-zA-Z]")
WORD  = re.compile(r"[\wа-яёА-ЯЁ]+")
GARBAGE = re.compile(r"[^\wа-яёА-ЯЁ\s]")

def cyr_share(text: str) -> float:
    """Доля кириллических букв среди всех букв (кириллица+латиница)."""
    cyr = len(CYR.findall(text))
    lat = len(LATIN.findall(text))
    return cyr / (cyr + lat) if (cyr + lat) else 0.0

def garbage_share(text: str) -> float:
    """Доля спецсимволов среди всех непробельных символов."""
    total = len(text.replace(" ", ""))
    junk = len(GARBAGE.findall(text))
    return junk / total if total else 1.0

df = pd.read_csv(SRC, encoding="utf-8-sig", sep=";")
print(f"Исходно: {len(df)} статей")

# 1. Длина: отсекаем огрызки
df = df[df["word_count"] >= MIN_WORDS]
print(f"После фильтра длины (>={MIN_WORDS} слов): {len(df)}")

# 2. Язык: только тексты с преобладанием кириллицы
df["cyr"] = df["text"].apply(cyr_share)
df = df[df["cyr"] >= MIN_CYR].drop(columns=["cyr"])
print(f"После языкового фильтра (>={MIN_CYR:.0%} кириллицы): {len(df)}")

# 3. Мусор: отсекаем тексты из спецсимволов
df["garb"] = df["text"].apply(garbage_share)
df = df[df["garb"] <= MAX_GARBAGE].drop(columns=["garb"])
print(f"После фильтра мусора (<={MAX_GARBAGE:.0%} спецсимволов): {len(df)}")

# 4. Обрезаем длинные тексты
def cut(text, n=MAX_WORDS):
    words = str(text).split()
    return " ".join(words[:n]) if len(words) > n else str(text)

df["text"] = df["text"].apply(cut)
df["word_count"] = df["text"].str.split().str.len()

# 5. Стратифицированная выборка по рубрикам
sample = pd.concat(
    [g.sample(n=min(PER_RUBRIC, len(g)), random_state=42)
     for _, g in df.groupby("rubric")],
    ignore_index=True,
)

# 6. Сохранение: только нужные колонки, укороченные метаполя
sample = sample[["rubric", "title", "authors", "journal", "text", "word_count"]]
for col in ("title", "authors", "journal"):
    sample[col] = sample[col].fillna("").str.slice(0, 300)

sample.to_csv(OUT, index=False, encoding="utf-8-sig", sep=";")
print(f"После сэмплирования: {len(sample)} статей, "
      f"файл {OUT}: {os.path.getsize(OUT) / 1024 / 1024:.1f} МБ")
print(sample.groupby("rubric").size().to_string())
