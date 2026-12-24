# -*- coding: utf-8 -*-
"""
Сборка датасета "Rus scientific articles" (Kaggle: ergkerg/russian-scientific-articles)
в единый CSV-файл для загрузки в PolyAnalyst.
Требуется: uv sync --locked --group datasets
и файл ~/.kaggle/kaggle.json (API-ключ со страницы kaggle.com -> Settings -> API).
"""
import os, re, glob, zipfile, unicodedata, shutil, subprocess
from pathlib import Path

import pandas as pd

DATASET   = "ergkerg/russian-scientific-articles"
DATA_DIR  = Path(__file__).resolve().parents[2] / "data" / "pr5"
OUT_DIR   = DATA_DIR / "pa_dataset"
RESULT    = DATA_DIR / "pa_articles.csv"

def norm(s: str) -> str:
    """Нормализация для сопоставления названий статей с метаданными."""
    if not isinstance(s, str):
        return ""
    s = unicodedata.normalize("NFKC", s)
    return re.sub(r"[\W_]+", "", s.lower())

# ---------- 1. Скачивание ----------
os.makedirs(OUT_DIR, exist_ok=True)
subprocess.run(
    ["kaggle", "datasets", "download", "-d", DATASET, "-p", OUT_DIR],
    check=True,
)

# ---------- 2. Распаковка ----------
RAW = os.path.join(OUT_DIR, "raw")
for zf in glob.glob(os.path.join(OUT_DIR, "*.zip")):
    with zipfile.ZipFile(zf) as z:
        z.extractall(RAW)

# ---------- 3. Индекс метаданных из info/*.csv ----------
def build_metadata_index(info_dir: str) -> dict:
    meta = {}
    for csv_path in glob.glob(os.path.join(info_dir, "**", "*.csv"), recursive=True):
        try:
            df = pd.read_csv(csv_path, header=0, encoding="cp1251",
                             engine="python", on_bad_lines="skip")
        except UnicodeDecodeError:
            df = pd.read_csv(csv_path, header=0, encoding="utf-8",
                             engine="python", on_bad_lines="skip")
        df.columns = [str(c).strip() for c in df.columns]
        for _, row in df.iterrows():
            key = norm(row.get("Field1", ""))
            if key:
                meta.setdefault(key, {
                    "authors": str(row.get("Field2", "") or ""),
                    "journal": str(row.get("Field3_text", "") or ""),
                    "link":    str(row.get("Field3_link", "") or ""),
                    "issue":   str(row.get("Field4", "") or ""),
                })
    return meta

meta = build_metadata_index(os.path.join(RAW, "info"))

# ---------- 4. Сборка текстов из data_3* ----------
rows, misses = [], 0
for txt in glob.glob(os.path.join(RAW, "data_3*", "**", "*.txt"), recursive=True):
    rel = os.path.relpath(txt, RAW)
    parts = rel.split(os.sep)
    # рубрика — последняя папка перед именем файла
    rubric = parts[-2] if len(parts) > 2 else parts[0]

    text = open(txt, encoding="utf-8", errors="replace").read()
    # лёгкая чистка артефактов конвертации pdf -> txt
    text = re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", text)).strip()

    title = os.path.splitext(os.path.basename(txt))[0]
    m = meta.get(norm(title))
    if m is None:
        misses += 1
        m = {"authors": "", "journal": "", "link": "", "issue": ""}

    rows.append({
        "rubric": rubric,
        "title": title,
        **m,
        "text": text,
        "word_count": len(text.split()),
    })

# ---------- 5. Сохранение ----------
df = pd.DataFrame(rows)
# дубликаты текстов (одна и та же статья могла попасть в разные рубрики)
df = df.drop_duplicates(subset=["title", "text"]).reset_index(drop=True)
df.to_csv(RESULT, index=False, encoding="utf-8-sig", sep=";")

print(f"Статей собрано: {len(df)}")
print(f"Без метаданных (название не совпало с CSV): {misses}")
print(f"Итоговый файл: {RESULT} ({os.path.getsize(RESULT)} байт)")
