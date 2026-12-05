#!/usr/bin/env python3
"""Проверка фотодатасета: файлы, лицензии, тип изображения и бренд.

Проверяет, что каждая строка metadata_licenses.csv:
  - указывает на существующий файл;
  - имеет лицензию, разрешающую коммерческое использование;
  - является фотографией, а не слайдом/скриншотом/логотипом на фоне;
  - по желанию (--ocr) содержит читаемое название бренда.

Запуск:
  python tools\\brands\\validate_photo_dataset.py
  python tools\\brands\\validate_photo_dataset.py --ocr
"""

import argparse
import csv
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from brand_filters import BRAND_LANGUAGES, LANGUAGE_NAMES, dataset_dir, ocr_matches  # noqa: E402
from collect_v2 import is_probably_photograph, license_is_commercial  # noqa: E402


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Проверка фотодатасета")
    parser.add_argument("--base", default=dataset_dir(), help="папка датасета")
    parser.add_argument("--ocr", action="store_true", help="проверить бренд через OCR")
    args = parser.parse_args()

    metadata = os.path.join(args.base, "metadata_licenses.csv")
    if not os.path.isfile(metadata):
        sys.exit(f"нет metadata_licenses.csv: {args.base}")

    with open(metadata, encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))

    ocr = None
    if args.ocr:
        from rapidocr_onnxruntime import RapidOCR

        ocr = RapidOCR()

    errors = []
    per_brand = Counter()
    licenses = Counter()
    language_counts = Counter()
    for number, row in enumerate(rows, start=2):
        brand = (row.get("Brand") or "").strip()
        filename = (row.get("Filename") or "").strip()
        license_name = (row.get("License") or "").strip()
        if not brand or not filename:
            errors.append(f"строка {number}: пустой Brand/Filename")
            continue

        per_brand[brand] += 1
        licenses[license_name] += 1
        expected_language = BRAND_LANGUAGES.get(brand)
        if expected_language:
            code = (row.get("Language_Code") or "").strip()
            language = (row.get("Language") or "").strip()
            language_counts[code] += 1
            if (code, language) != expected_language:
                errors.append(
                    f"{brand}/{filename}: язык {code!r}/{language!r}, "
                    f"ожидается {expected_language[0]!r}/{expected_language[1]!r}"
                )
        folder = re.sub(r"[^A-Za-z0-9._-]+", "_", brand).strip("_")
        path = os.path.join(args.base, folder, filename)
        if not os.path.exists(path):
            errors.append(f"{brand}/{filename}: файла нет")
            continue

        if not license_is_commercial(license_name):
            errors.append(f"{brand}/{filename}: лицензия не разрешена: {license_name!r}")

        with open(path, "rb") as handle:
            content = handle.read()
        if not is_probably_photograph(content):
            errors.append(f"{brand}/{filename}: похоже на слайд/скриншот, не фото")

        if ocr is not None:
            try:
                result, _ = ocr(path)
                text = " ".join(item[1] for item in result) if result else ""
            except Exception:
                text = ""
            if not ocr_matches(brand, text):
                errors.append(f"{brand}/{filename}: бренд не читается OCR ({text[:80]!r})")

    print(f"Датасет: {args.base}")
    print(f"Записей: {len(rows)} | брендов: {len(per_brand)}")
    for code, count in sorted(language_counts.items()):
        print(f"  язык {code} {LANGUAGE_NAMES.get(code, '?')}: {count}")
    for brand, count in per_brand.most_common():
        print(f"  {brand:<24} {count:>3}")

    if errors:
        print(f"\nОШИБКИ ({len(errors)}):")
        for error in errors:
            print(f"  - {error}")
        return 1

    print("\nOK: файлы, лицензии и тип изображения в порядке.")
    if ocr is not None:
        print("OK: бренд читается OCR на каждом фото.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
