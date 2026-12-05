#!/usr/bin/env python3
"""Контактный лист: сетка превью из собранного датасета, по N штук на бренд."""

import argparse
import csv
import os
import re
import sys

from PIL import Image, ImageDraw, ImageFont, ImageOps

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from brand_filters import dataset_dir  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BASE = dataset_dir(ROOT)
TILE = 200
LABEL_W = 150
COLS = 6
FONT_PATH = r"C:\Windows\Fonts\arial.ttf"


def load_font(size):
    try:
        return ImageFont.truetype(FONT_PATH, size)
    except Exception:
        return ImageFont.load_default()


def pick(rows_by_brand, brand, count):
    """Берёт равномерно распределённые файлы, чтобы не показывать только первые."""
    items = rows_by_brand.get(brand, [])
    if len(items) <= count:
        return items
    step = len(items) / count
    return [items[int(i * step)] for i in range(count)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--per-brand", type=int, default=6)
    ap.add_argument(
        "--out",
        default=os.path.join(
            ROOT, "data", "african_brands_reports", "contact_sheet.png"
        ),
    )
    ap.add_argument("--brands", nargs="*", help="только эти бренды")
    args = ap.parse_args()

    rows = list(
        csv.DictReader(
            open(os.path.join(args.base, "metadata_licenses.csv"), encoding="utf-8")
        )
    )
    rows_by_brand = {}
    for r in rows:
        rows_by_brand.setdefault(r["Brand"], []).append(r)

    brands = args.brands or sorted(rows_by_brand)
    brands = [b for b in brands if b in rows_by_brand]

    ncols = min(args.per_brand, COLS) if args.per_brand else COLS
    width = LABEL_W + ncols * TILE
    height = 40 + len(brands) * TILE

    sheet = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(sheet)
    font = load_font(15)
    small = load_font(11)

    draw.text(
        (8, 10),
        "Собранный датасет: примеры по брендам",
        fill="black",
        font=load_font(20),
    )

    missing = 0
    for row_i, brand in enumerate(brands):
        y = 40 + row_i * TILE
        draw.text((8, y + TILE // 2 - 10), brand, fill="black", font=font)
        folder = os.path.join(
            args.base, re.sub(r"[^A-Za-z0-9._-]+", "_", brand).strip("_")
        )
        for col_i, r in enumerate(pick(rows_by_brand, brand, ncols)):
            path = os.path.join(folder, r["Filename"])
            x = LABEL_W + col_i * TILE
            if not os.path.exists(path):
                missing += 1
                continue
            try:
                with Image.open(path) as im:
                    thumb = ImageOps.fit(im.convert("RGB"), (TILE - 6, TILE - 6))
                sheet.paste(thumb, (x + 3, y + 3))
                tag = r["License"][:14]
                draw.rectangle(
                    [x + 3, y + TILE - 18, x + TILE - 3, y + TILE - 3], fill="white"
                )
                draw.text((x + 6, y + TILE - 17), tag, fill="black", font=small)
            except Exception:
                missing += 1

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    sheet.save(args.out)
    print(f"сохранено: {args.out} ({sheet.size[0]}x{sheet.size[1]})")
    if missing:
        print(f"пропущено файлов: {missing}", file=sys.stderr)


if __name__ == "__main__":
    main()
