"""Стадия 04: OCR-гейт + фильтр лиц + pHash-кластеры + сплиты.

Вход:  raw/candidates/ + staged/candidates_meta_enriched.parquet
Выход: curated/images/<industry>/<brand>/ + curated/splits.parquet

Закрывает блокеры из STATUS:
  - №2 утечка сплитов: train/val/test режутся по pHash-кластерам
    («один объект — разные ракурсы» попадают в один сплит);
  - №3 мелкий текст: bbox текста бренда должен быть >= min_text_height_px.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import imagehash
import pandas as pd
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from etl.common import load_brands_catalog, load_settings

MIN_H = None  # из settings["ocr"]["min_text_height_px"]


def brand_seen_on_image(ocr_result, brand_aliases: list[str]) -> bool:
    """OCR-гейт: текст бренда читается и не мелкий. TODO: перенос из
    tools/brands (collect_v2, verify_brand_text) — там же словари OCR-слов."""
    for text, box in ocr_result:
        h = box_height(box)
        if h < MIN_H:
            continue
        if any(alias.lower() in text.lower() for alias in brand_aliases):
            return True
    return False


def box_height(box) -> int:
    # box формат зависит от rapidocr-версии; уточнить при переносе из collect_v2
    return int(box[2][1] - box[0][1]) if len(box) >= 3 else 0


def has_large_face(img) -> bool:
    """TODO: вызвать tools/brands/faces.py (YuNet) — отсев фото с лицами."""
    return False


def phash_cluster(images: pd.DataFrame, threshold: int) -> pd.Series:
    """Кластеризация по перцептивному хешу (Hamming <= threshold).

    Прототип: попарное сравнение ок; для 10⁴+ фото — LSH/сортировка по хешу.
    """
    hashes = {row.file: imagehash.phash(Image.open(row.file)) for row in images.itertuples()}
    files = list(hashes)
    cluster = {}
    cid = 0
    for f in files:
        placed = next((c for c2, c in cluster.items()
                       if hashes[f] - hashes[c2] <= threshold), None)
        cluster[f] = placed if placed is not None else (cid := cid + 1)
    return pd.Series(cluster, name="phash_cluster")


def main() -> None:
    settings = load_settings()
    global MIN_H
    MIN_H = settings["ocr"]["min_text_height_px"]

    from rapidocr_onnxruntime import RapidOCR  # после установки requirements
    ocr = RapidOCR()

    meta = pd.read_parquet("data/staged/candidates_meta_enriched.parquet")
    meta = meta[meta.status == "ok"].reset_index(drop=True)
    catalog = load_brands_catalog().set_index("brand")

    kept = []
    for row in meta.itertuples():
        img = Image.open(row.file)
        if has_large_face(img):
            continue
        result, _ = ocr(str(row.file))
        aliases = [row.brand] + catalog.loc[row.brand, "aliases_regex"].split("|")
        if not brand_seen_on_image(result or [], aliases):
            continue
        kept.append(row)

    kept = pd.DataFrame(kept)
    kept["phash_cluster"] = phash_cluster(kept, settings["phash"]["hamming_threshold"])

    # сплиты по кластерам, не по файлам!
    clusters = kept["phash_cluster"].drop_duplicates().sample(frac=1.0, random_state=42)
    n = len(clusters)
    n_tr = int(n * settings["splits"]["train"])
    n_val = int(n * settings["splits"]["val"])
    assign = {c: s for c, s in zip(
        clusters,
        ["train"] * n_tr + ["val"] * n_val + ["test"] * (n - n_tr - n_val))}
    kept["split"] = kept["phash_cluster"].map(assign)

    kept.to_parquet("data/curated/splits.parquet", index=False)

    # раскладка в партиции industry/brand + WebP (пункт «сжатие данных»)
    for row in kept.itertuples():
        industry = catalog.loc[row.brand, "industry"]
        out = Path(f"data/curated/images/{industry}/{row.brand}")
        out.mkdir(parents=True, exist_ok=True)
        Image.open(row.file).convert("RGB").save(
            out / (Path(row.file).stem + ".webp"), "WEBP", quality=85
        )
    print(f"кураторный датасет: {len(kept)} фото, "
          f"{kept.brand.nunique()} брендов; сплиты: "
          f"{kept.split.value_counts().to_dict()}")


if __name__ == "__main__":
    main()
