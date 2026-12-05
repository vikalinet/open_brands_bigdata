#!/usr/bin/env python3
"""Проверка датасета названий брендов: схема, UTF-8, языки, дубликаты.

Использование:
  python tools\\brands\\validate_brand_names.py

Проверяет data\\african_brands_names.csv: заголовок, кодировку, языковые
коды, уникальность названий и ожидаемое количество записей.
"""

import argparse
import csv
import io
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CSV = ROOT / "data" / "african_brands_names.csv"

HEADER = [
    "Brand",
    "Language_Code",
    "Language",
    "Industry",
    "Original_Words",
    "Literal_Translation",
]
LANGUAGES = {"af": "Afrikaans", "zu": "Zulu", "xh": "Xhosa", "st": "Sesotho"}
EXPECTED_TOTAL = 64
EXPECTED_BY_LANGUAGE = {"af": 24, "zu": 20, "xh": 19, "st": 1}


def key(value):
    """Нормализация имени для поиска дубликатов: регистр, пробелы, пунктуация."""
    return "".join(ch for ch in value.casefold() if ch.isalnum())


def validate(csv_path):
    errors = []
    raw = csv_path.read_bytes()

    if raw.startswith(b"\xef\xbb\xbf"):
        errors.append("файл начинается с BOM; нужен UTF-8 без BOM")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return [f"файл не читается как UTF-8: {exc}"], []

    stream = io.StringIO(text, newline="")
    rows = list(csv.DictReader(stream))
    stream.seek(0)
    header = next(csv.reader(stream), [])

    if header != HEADER:
        errors.append(f"заголовок не совпадает: {header!r} вместо {HEADER!r}")
        return errors, rows

    seen = {}
    codes = Counter()
    for number, row in enumerate(rows, start=2):
        missing = [field for field in HEADER if field not in row]
        if missing:
            errors.append(f"строка {number}: нет полей {missing}")
            continue
        for field in HEADER:
            value = row[field]
            if value is None or not value.strip():
                errors.append(f"строка {number}: пустое поле {field}")
            elif value != value.strip():
                errors.append(f"строка {number}: пробелы по краям в {field}")
        brand = (row.get("Brand") or "").strip()
        code = (row.get("Language_Code") or "").strip()
        language = (row.get("Language") or "").strip()
        if brand:
            if key(brand) in seen:
                errors.append(
                    f"строка {number}: дубликат бренда {brand!r} "
                    f"(первая строка {seen[key(brand)]})"
                )
            else:
                seen[key(brand)] = number
        if code:
            codes[code] += 1
            expected_language = LANGUAGES.get(code)
            if expected_language is None:
                errors.append(f"строка {number}: неизвестный код языка {code!r}")
            elif language != expected_language:
                errors.append(
                    f"строка {number}: для {code!r} ожидается "
                    f"{expected_language!r}, указано {language!r}"
                )

    if len(rows) != EXPECTED_TOTAL:
        errors.append(f"записей {len(rows)}, ожидается {EXPECTED_TOTAL}")
    for code, expected in EXPECTED_BY_LANGUAGE.items():
        if codes[code] != expected:
            errors.append(
                f"язык {code}: записей {codes[code]}, ожидается {expected}"
            )

    return errors, rows


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Проверка датасета названий брендов")
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV, help="путь к CSV")
    args = parser.parse_args()

    errors, rows = validate(args.csv)

    print(f"Файл: {args.csv}")
    print(f"Записей: {len(rows)}")
    for code, language in LANGUAGES.items():
        count = sum(1 for row in rows if row.get("Language_Code") == code)
        print(f"  {code} {language}: {count}")

    if errors:
        print("\nОШИБКИ:")
        for error in errors:
            print(f"  - {error}")
        return 1

    print("\nOK: схема, UTF-8, языки и уникальность соблюдены.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
