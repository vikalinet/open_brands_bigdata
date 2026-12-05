#!/usr/bin/env python3
"""OCR-аудит датасета: на каких фото реально виден текст бренда.

Результат: CSV с колонками brand, filename, brand_visible, ocr_text.
"""

import csv
import os
import re
import sys

from rapidocr_onnxruntime import RapidOCR

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from brand_filters import dataset_dir, ocr_matches  # noqa: E402


def main():
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    default_base = dataset_dir(root)
    base = sys.argv[1] if len(sys.argv) > 1 else default_base
    reports = os.path.join(root, "data", "african_brands_reports")
    default_out = (
        os.path.join(reports, "ocr_audit.csv")
        if os.path.isdir(reports)
        else os.path.join(default_base, "ocr_audit.csv")
    )
    out = sys.argv[2] if len(sys.argv) > 2 else default_out

    ocr = RapidOCR()
    rows = list(
        csv.DictReader(
            open(os.path.join(base, "metadata_licenses.csv"), encoding="utf-8")
        )
    )

    results = []
    for i, r in enumerate(rows, 1):
        folder = re.sub(r"[^A-Za-z0-9._-]+", "_", r["Brand"]).strip("_")
        path = os.path.join(base, folder, r["Filename"])
        text = ""
        if os.path.exists(path):
            try:
                res, _ = ocr(path)
                text = " ".join(x[1] for x in res) if res else ""
            except Exception:
                text = ""
        visible = ocr_matches(r["Brand"], text)
        results.append(
            {
                "brand": r["Brand"],
                "filename": r["Filename"],
                "source": r["Source"],
                "brand_visible": int(visible),
                "ocr_text": text[:300],
            }
        )
        if i % 25 == 0:
            print(f"{i}/{len(rows)}", flush=True)

    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        w.writeheader()
        w.writerows(results)

    per = {}
    for r in results:
        per.setdefault(r["brand"], [0, 0])
        per[r["brand"]][0 if r["brand_visible"] else 1] += 1
    print("\nБренд            видно / всего")
    total_ok = total = 0
    for b in sorted(per, key=lambda x: -per[x][0]):
        ok, no = per[b]
        total_ok += ok
        total += ok + no
        print(f"{b:<16} {ok:>4} / {ok + no:>4}")
    print(f"\nИТОГО: {total_ok} / {total} ({total_ok / total * 100:.0f}%)")


if __name__ == "__main__":
    main()
