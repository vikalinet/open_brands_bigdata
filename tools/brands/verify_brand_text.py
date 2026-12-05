#!/usr/bin/env python3
"""Проверка: виден ли на картинке текст бренда (OCR)."""

import os
import re
import sys

from rapidocr_onnxruntime import RapidOCR

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from brand_filters import dataset_dir, ocr_matches  # noqa: E402

_ocr = None


def get_ocr():
    global _ocr
    if _ocr is None:
        _ocr = RapidOCR()
    return _ocr


def ocr_text(path):
    try:
        result, _ = get_ocr()(path)
        if not result:
            return ""
        return " ".join(r[1] for r in result)
    except Exception:
        return ""


def has_brand_text(brand, path):
    """Возвращает (найден_ли_бренд, распознанный_текст)."""
    text = ocr_text(path)
    return ocr_matches(brand, text), text


if __name__ == "__main__":
    base = sys.argv[1] if len(sys.argv) > 1 else dataset_dir()
    import csv

    rows = list(
        csv.DictReader(
            open(os.path.join(base, "metadata_licenses.csv"), encoding="utf-8")
        )
    )
    per = {}
    for r in rows:
        folder = re.sub(r"[^A-Za-z0-9._-]+", "_", r["Brand"]).strip("_")
        path = os.path.join(base, folder, r["Filename"])
        if not os.path.exists(path):
            continue
        ok, text = has_brand_text(r["Brand"], path)
        per.setdefault(r["Brand"], [0, 0])
        per[r["Brand"]][0 if ok else 1] += 1
        mark = "+" if ok else "-"
        print(f"{mark} {r['Brand']:<14} {r['Filename'][:34]:<36} {text[:60]}")
    print()
    for b, (k, j) in per.items():
        print(f"{b:<15} бренд виден: {k} / {k + j}")
