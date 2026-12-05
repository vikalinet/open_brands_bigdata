#!/usr/bin/env python3
"""Демонстрационные примеры датасета: отобранные фото + постраничные листы.

Для каждого бренда отбираются N фото, на которых OCR реально подтвердил
название бренда. Результаты:

  <out>/photos/<Бренд>__<файл>.jpg   уменьшенные копии (длинная сторона 1024)
  <out>/sheet_1.png ...               контактные листы, 10 брендов на страницу
  <out>/index.txt                     бренд | файл | лицензия | распознанный текст

Запуск:
    python tools/brands/make_examples.py
    python tools/brands/make_examples.py --per-brand 3 --out data/african_brands_examples
"""

import argparse
import csv
import os
import re
import sys
from collections import defaultdict

from PIL import Image, ImageDraw, ImageFont, ImageOps

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from brand_filters import dataset_dir, ocr_matches  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_OUT = os.path.join(ROOT, "data", "african_brands_examples")
FONT_PATH = r"C:\Windows\Fonts\arial.ttf"

TILE = 220
LABEL_W = 170
COLS = 4
BRANDS_PER_PAGE = 10
PREVIEW_SIDE = 1024

_ocr = None


def get_ocr():
    global _ocr
    if _ocr is None:
        from rapidocr_onnxruntime import RapidOCR

        _ocr = RapidOCR()
    return _ocr


def ocr_text(path):
    try:
        res, _ = get_ocr()(path)
        return " ".join(x[1] for x in res) if res else ""
    except Exception:
        return ""


def load_font(size, bold=False):
    path = FONT_PATH.replace(".ttf", "bd.ttf") if bold else FONT_PATH
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def thumb(path, size):
    with Image.open(path) as im:
        return ImageOps.fit(im.convert("RGB"), (size - 8, size - 8))


def make_preview(src, dst):
    with Image.open(src) as im:
        im = im.convert("RGB")
        w, h = im.size
        scale = PREVIEW_SIDE / max(w, h)
        if scale < 1:
            im = im.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
        im.save(dst, "JPEG", quality=78)


def build_sheets(selected, out_dir):
    """selected: {brand: [(row, preview_path, ocr_text), ...]}"""
    font = load_font(16, bold=True)
    small = load_font(11)
    pages = []
    brands = sorted(selected)
    for i in range(0, len(brands), BRANDS_PER_PAGE):
        pages.append(brands[i : i + BRANDS_PER_PAGE])

    for pnum, page_brands in enumerate(pages, 1):
        ncols = (
            max(len(v) for v in (selected[b] for b in page_brands))
            if page_brands
            else COLS
        )
        ncols = min(max(ncols, 1), COLS)
        width = LABEL_W + ncols * TILE
        height = 60 + len(page_brands) * TILE
        sheet = Image.new("RGB", (width, height), "white")
        draw = ImageDraw.Draw(sheet)
        draw.text(
            (8, 16),
            f"Примеры датасета — страница {pnum} из {len(pages)}",
            fill="black",
            font=load_font(22, bold=True),
        )

        for row_i, brand in enumerate(page_brands):
            y = 60 + row_i * TILE
            draw.text((8, y + TILE // 2 - 10), brand, fill="black", font=font)
            for col_i, (r, preview, _text) in enumerate(selected[brand][:ncols]):
                x = LABEL_W + col_i * TILE
                try:
                    sheet.paste(thumb(preview, TILE), (x + 4, y + 4))
                except Exception:
                    continue
                draw.rectangle(
                    [x + 4, y + TILE - 20, x + TILE - 4, y + TILE - 4], fill="white"
                )
                draw.text(
                    (x + 7, y + TILE - 19), r["License"][:16], fill="black", font=small
                )

        path = os.path.join(out_dir, f"sheet_{pnum}.png")
        sheet.save(path)
        print(f"лист: {path} ({width}x{height})", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=dataset_dir(ROOT))
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--per-brand", type=int, default=2)
    args = ap.parse_args()

    photos_dir = os.path.join(args.out, "photos")
    os.makedirs(photos_dir, exist_ok=True)

    rows = list(
        csv.DictReader(
            open(os.path.join(args.base, "metadata_licenses.csv"), encoding="utf-8")
        )
    )
    by_brand = defaultdict(list)
    for r in rows:
        by_brand[r["Brand"]].append(r)

    selected = defaultdict(list)
    index_lines = []
    n = 0
    for brand in sorted(by_brand):
        confirmed, fallback = [], None
        for r in by_brand[brand]:
            folder = re.sub(r"[^A-Za-z0-9._-]+", "_", brand).strip("_")
            src = os.path.join(args.base, folder, r["Filename"])
            if not os.path.exists(src):
                continue
            text = ocr_text(src)
            if ocr_matches(brand, text):
                confirmed.append((r, text))
                if len(confirmed) >= args.per_brand:
                    break
            elif fallback is None:
                fallback = (r, text)
        # Если OCR не подтвердил ни одно фото бренда — честно берём первое
        # и помечаем его NO-OCR, чтобы примеры не выглядели лучше данных.
        chosen = confirmed or ([fallback] if fallback else [])
        for r, text in chosen:
            folder = re.sub(r"[^A-Za-z0-9._-]+", "_", brand).strip("_")
            src = os.path.join(args.base, folder, r["Filename"])
            preview_name = f"{brand.replace(' ', '_')}__{r['Filename']}"
            preview = os.path.join(photos_dir, preview_name)
            try:
                make_preview(src, preview)
            except Exception:
                continue
            selected[brand].append((r, preview, text))
            flag = "OK" if (r, text) in confirmed else "NO-OCR"
            index_lines.append(
                f"{brand}\t{r['Filename']}\t{r['License']}\t{flag}\t{text[:90]}"
            )
            n += 1
        print(f"{brand}: {len(selected[brand])}", flush=True)

    with open(os.path.join(args.out, "index.txt"), "w", encoding="utf-8") as f:
        f.write("Бренд\tФайл\tЛицензия\tOCR\tРаспознанный текст\n")
        f.write("\n".join(index_lines) + "\n")

    print(f"\nфото примеров: {n} в {photos_dir}")
    build_sheets(selected, args.out)


if __name__ == "__main__":
    main()
