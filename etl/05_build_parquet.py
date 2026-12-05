"""Стадия 05: консолидация метаданных в единый curated-Parquet (Spark).

Вход:  staged/* (Commons + Open Food Facts + существующие 433 фото)
Выход: curated/metadata.parquet (партиции industry/brand, ZSTD) +
       metrics/dataset_stats.csv

Закрывает пункты критерия: сжатие, партиционирование, кеш, смена формата.
Каждая запись: file, brand, industry, country, domain, license,
author, source_url, commercial_ok, split, phash_cluster.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pyspark.sql import functions as F

from etl.common import load_settings
from etl.spark_session import get_spark


def main() -> None:
    settings = load_settings()
    spark = get_spark(settings, "05-build-parquet")

    parts = []
    # 1) свежесобранные кандидаты (стадия 04)
    parts.append(spark.read.parquet("data/curated/splits.parquet")
                 .withColumn("domain", F.lit("street")))
    # 2) существующий датасет 433 фото (metadata_licenses.csv из tools/brands)
    #    TODO: смаппить колонки; в research-режиме CC BY-SA фото остаются
    #    с commercial_ok=False
    # parts.append(spark.read.csv("data/raw/legacy/metadata_licenses.csv", header=True))
    # 3) продукты Open Food Facts (стадия 06) — domain=product
    # parts.append(spark.read.parquet("data/staged/off_meta.parquet")
    #             .withColumn("domain", F.lit("product")))

    df = parts[0]
    for p in parts[1:]:
        df = df.unionByName(p, allowMissingColumns=True)

    df = df.cache()  # кеш: ниже два прохода (запись + статистика)

    (df.write.mode("overwrite")
       .partitionBy("industry", "brand")
       .parquet("data/curated/metadata.parquet"))

    stats = df.groupBy("license").agg(
        F.count("*").alias("n"),
        F.sum(F.col("commercial_ok").cast("int")).alias("commercial_ok_n"),
    ).orderBy(F.desc("n"))
    stats.toPandas().to_csv("data/metrics/dataset_stats.csv", index=False)
    stats.show(truncate=False)
    spark.stop()


if __name__ == "__main__":
    main()
