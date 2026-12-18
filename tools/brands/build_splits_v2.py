"""Объединяет уличные фото и OFF-packshots в единый манифест сплитов.

Берутся только бренды, которые есть в обоих слоях: число классов не растёт,
а плотность примеров на класс увеличивается. Сплиты OFF-фото распределяются
стратифицированно по бренду (продукты независимы, утечки pHash нет).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
STREET = ROOT / "data" / "curated" / "splits.parquet"
OFF = ROOT / "data" / "staged" / "off_downloaded.parquet"
CATALOG = ROOT / "config" / "brands_catalog.csv"
OUT = ROOT / "data" / "curated" / "splits_v2.parquet"


def build(seed: int = 42) -> pd.DataFrame:
    street = pd.read_parquet(STREET)
    off = pd.read_parquet(OFF)

    shared = set(street["brand"]) & set(off["brand"])
    off = off[off["brand"].isin(shared)].copy().reset_index(drop=True)

    if off.empty:
        raise SystemExit("нет пересечения брендов между слоями")

    off["license"] = "ccby-sa"
    off["commercial_ok"] = False
    off["author"] = "Open Food Facts contributors"
    off["source_url"] = off["code"].map(
        lambda c: f"https://world.openfoodfacts.org/product/{c}"
    )
    off["width"] = 0
    off["height"] = 0
    off["status"] = "ok"
    off["phash_cluster"] = -1  # упаковки независимы, дедуп по pHash не нужен

    industry = {}

    if CATALOG.exists():
        cat = pd.read_csv(CATALOG)
        industry = dict(zip(cat["brand"], cat["industry"]))

    off["industry"] = off["brand"].map(industry).fillna("food")

    parts = []
    rng = np.random.default_rng(seed)

    for _, group in off.groupby("brand", sort=True):
        group = group.copy()
        order = rng.permutation(len(group))
        group = group.iloc[order].reset_index(drop=True)
        n = len(group)
        n_test = max(1, int(round(n * 0.15))) if n >= 3 else (1 if n == 2 else 0)
        n_val = max(1, int(round(n * 0.15))) if n >= 4 else 0
        split = np.array(["train"] * n, dtype=object)
        split[:n_val] = "val"
        split[n_val : n_val + n_test] = "test"
        group["split"] = split
        parts.append(group)

    merged = pd.concat([street, *parts], ignore_index=True)

    return merged


def main() -> None:
    merged = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    merged.to_parquet(OUT, index=False)
    print("сплиты:", merged.groupby("split").size().to_dict())
    print("классов:", merged["brand"].nunique(), "фото:", len(merged))
    print("записано:", OUT)


if __name__ == "__main__":
    main()
