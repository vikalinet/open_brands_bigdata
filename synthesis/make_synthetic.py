"""Генерация синтетических композитов с bbox для обучения детекции.

Вход:  raw/logo_assets/ (SVG/PNG-логотипы, PD-textlogo) + фоны
Выход: synthetic/shards/*.tar + synthetic/meta.parquet (bbox по построению!)

Идея: логотип наклеивается на фон со случайным масштабом/поворотом/
цветовым сдвигом — bbox вычисляется точно, ручная разметка не нужна.
Модель, обученная на синтетике, дообучается на псевдо-bbox реальных фото
(synthesis/ocr_pseudo_bbox.py).
"""
from __future__ import annotations

import argparse
import io
import json
import tarfile
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
from PIL import Image


def load_logo(path: Path, size: int = 256) -> Image.Image:
    """SVG -> PNG через cairosvg, PNG читается напрямую."""
    if path.suffix == ".svg":
        import cairosvg
        png = cairosvg.svg2png(url=str(path), output_width=size, output_height=size)
        return Image.open(io.BytesIO(png)).convert("RGBA")
    return Image.open(path).convert("RGBA")


def augment_logo(logo: Image.Image, rng: np.random.Generator) -> Image.Image:
    arr = np.array(logo)
    h, w = arr.shape[:2]
    # случайный масштаб 0.4–1.0 и поворот до ±20°
    scale = rng.uniform(0.4, 1.0)
    M = cv2.getRotationMatrix2D((w / 2, h / 2), rng.uniform(-20, 20), scale)
    arr = cv2.warpAffine(arr, M, (w, h), flags=cv2.INTER_LINEAR,
                         borderValue=(0, 0, 0, 0))
    # цветовой сдвиг (лёгкий, чтобы не убить читаемость)
    hsv = cv2.cvtColor(arr[..., :3], cv2.COLOR_RGB2HSV)
    hsv[..., 0] = (hsv[..., 0].astype(int) + int(rng.normal(0, 8))) % 180
    arr[..., :3] = cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB)
    return Image.fromarray(arr)


def make_composite(logo: Image.Image, background: Image.Image,
                   rng: np.random.Generator):
    """Наклейка логотипа на фон; возвращает (изображение, bbox xyxy)."""
    bg = background.convert("RGB").copy()
    bw, bh = bg.size
    lw, lh = logo.size
    x = rng.integers(0, max(1, bw - lw))
    y = rng.integers(0, max(1, bh - lh))
    bg.paste(logo, (int(x), int(y)), logo)
    bbox = [int(x), int(y), int(x + lw), int(y + lh)]  # xyxy, по построению
    return bg, bbox


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--logos-dir", default="data/raw/logo_assets/logos")
    ap.add_argument("--backgrounds-dir", default="data/raw/logo_assets/backgrounds")
    ap.add_argument("--per-brand", type=int, default=500)
    ap.add_argument("--shard-size", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    rng = np.random.default_rng(args.seed)
    out_dir = Path("data/synthetic/shards")
    out_dir.mkdir(parents=True, exist_ok=True)

    logos = {p.stem: p for p in Path(args.logos_dir).rglob("*.*")}
    backgrounds = list(Path(args.backgrounds_dir).glob("*.*"))
    assert backgrounds, "нет фонов: см. PLAN.md слой 3"

    rows, shard, shard_id = [], [], 0

    def flush():
        nonlocal shard, shard_id
        if not shard:
            return
        with tarfile.open(out_dir / f"shard_{shard_id:04d}.tar", "w") as tf:
            for name, img in shard:
                buf = io.BytesIO()
                img.save(buf, "JPEG", quality=85)
                ti = tarfile.TarInfo(name)
                ti.size = buf.getbuffer().nbytes
                tf.addfile(ti, buf)
        shard_id += 1
        shard.clear()

    for brand, path in logos.items():
        logo = load_logo(path)
        for i in range(args.per_brand):
            bg = Image.open(str(backgrounds[rng.integers(len(backgrounds))]))
            comp, bbox = make_composite(augment_logo(logo, rng), bg, rng)
            name = f"{brand}_{i:05d}.jpg"
            shard.append((name, comp))
            rows.append({"file": name, "brand": brand, "bbox": json.dumps(bbox),
                         "domain": "synthetic", "license": "composite (PD-textlogo)"})
            if len(shard) >= args.shard_size:
                flush()

    flush()
    pd.DataFrame(rows).to_parquet("data/synthetic/meta.parquet", index=False)
    print(f"композитов: {len(rows)}, шардов: {shard_id}")


if __name__ == "__main__":
    main()
