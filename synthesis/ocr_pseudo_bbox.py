"""Псевдо-разметка реальных фото: bbox логотипа из bbox текста бренда (OCR).

Идея: логотип обычно рядом с читаемым текстом бренда, который OCR-гейт уже
находит. bbox текста расширяется на 20% -> псевдо-bbox логотипа.

Выход: synthetic/pseudo_bbox.parquet + контактные листы для ручной проверки
(150-200 фото размечаются руками -> честный тест-сет для детекции).
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from etl.common import load_settings


def expand(box, w, h, frac=0.2):
    x0, y0, x1, y1 = box
    dx, dy = (x1 - x0) * frac, (y1 - y0) * frac
    return [max(0, x0 - dx), max(0, y0 - dy),
            min(w, x1 + dx), min(h, y1 + dy)]


def main() -> None:
    settings = load_settings()
    from rapidocr_onnxruntime import RapidOCR
    ocr = RapidOCR()

    meta = pd.read_parquet("data/curated/splits.parquet")
    out_rows, sheets_dir = [], Path("reports/figures/pseudo_bbox_check")
    sheets_dir.mkdir(parents=True, exist_ok=True)

    for row in meta.itertuples():
        result, _ = ocr(str(row.file))
        if not result:
            continue
        # найти боксы, где читается бренд; берём самый крупный
        best = None
        for text, box in result:
            if row.brand.lower() not in text.lower():
                continue
            if best is None or (box[2][1] - box[0][1]) > (best[1][2][1] - best[1][0][1]):
                best = (text, box)
        if best is None:
            continue

        img = Image.open(row.file)
        # box из rapidocr: 4 точки -> xyxy (формат уточнить по версии)
        xs = [p[0] for p in best[1]]
        ys = [p[1] for p in best[1]]
        bbox = expand([min(xs), min(ys), max(xs), max(ys)], *img.size)

        out_rows.append({"file": row.file, "brand": row.brand,
                         "bbox": bbox, "split": row.split})
        # контактный лист для ручной валидации
        draw = ImageDraw.Draw(img)
        draw.rectangle(bbox, outline="red", width=4)
        img.thumbnail((640, 640))
        img.save(sheets_dir / f"{Path(row.file).stem}.jpg")

    pd.DataFrame(out_rows).to_parquet(
        "data/synthetic/pseudo_bbox.parquet", index=False)
    print(f"псевдо-bbox: {len(out_rows)} фото; листы для проверки: {sheets_dir}")


if __name__ == "__main__":
    main()
