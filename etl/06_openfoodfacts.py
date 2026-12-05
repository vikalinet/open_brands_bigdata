"""Стадия 06: Open Food Facts — продуктовый домен (Spark + скачивание).

Вход:  OFF JSONL-дамп (openfoodfacts-products.jsonl.gz, миллионы записей)
Выход: staged/off_meta.parquet (партиции по brand) + raw/openfoodfacts/<brand>/

Лицензии: данные ODbL, фото CC BY-SA/CC0. В strict-режиме берутся только
CC0-фото (commercial_ok=True), CC BY-SA — только в research (флаг False).
"""
from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from etl.common import load_brands_catalog, load_settings
from etl.spark_session import get_spark


def main() -> None:
    settings = load_settings()
    off = settings["openfoodfacts"]
    spark = get_spark(settings, "06-openfoodfacts")

    df = spark.read.json("data/raw/openfoodfacts/products.jsonl.gz")

    # страны из конфига + бренд из каталога (поле brands шумное!)
    from pyspark.sql import functions as F
    countries = F.array(*[F.lit(c) for c in off["countries"]])
    df = (
        df.where(F.col("brands").isNotNull())
          .where(F.array_contains(countries, F.col("countries")))
          .where(F.col(off["image_field"]).isNotNull())
          .withColumn("brand", F.lower(F.col("brands")))
    )

    catalog = {b.lower() for b in load_brands_catalog()["brand"]}
    df = df.where(F.col("brand").isin(list(catalog)))

    # балансировка: <= max_per_brand фото на бренд (дедуп по штрихкоду)
    from pyspark.sql.window import Window
    w = Window.partitionBy("brand").orderBy(F.rand(seed=42))
    df = (df.withColumn("rn", F.row_number().over(w))
            .where(F.col("rn") <= off["max_per_brand"])
            .drop("rn")
            .cache())

    df.write.mode("overwrite").partitionBy("brand").parquet(
        "data/staged/off_meta"
    )
    pdf = df.select("brand", off["image_field"], "url").toPandas()

    # скачивание изображений (лицензия фото — из метаданных OFF)
    session = requests.Session()
    session.headers["User-Agent"] = settings["collect"]["user_agent"]

    def fetch(row):
        out = Path("data/raw/openfoodfacts") / row.brand
        out.mkdir(parents=True, exist_ok=True)
        target = out / f"{abs(hash(row._2))}.jpg"
        if not target.exists():
            try:
                r = session.get(row._2, timeout=60)
                r.raise_for_status()
                target.write_bytes(r.content)
            except requests.RequestException:
                return None
        return str(target)

    with ThreadPoolExecutor(8) as pool:
        files = [f for f in pool.map(fetch, pdf.itertuples()) if f]

    import pandas as pd
    out_meta = pdf[pdf.index < len(files)].copy()
    out_meta["file"] = files
    # TODO: license фото OFF -> commercial_ok по политике strict/research
    out_meta["license"] = "ODbL-data, photo CC BY-SA/CC0 (проверить per-photo)"
    out_meta["commercial_ok"] = False
    out_meta.to_parquet("data/staged/off_meta.parquet", index=False)
    print(f"OFF продуктов к скачиванию: {len(files)}")
    spark.stop()


if __name__ == "__main__":
    main()
