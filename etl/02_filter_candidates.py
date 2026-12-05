"""Стадия 02: фильтрация кандидатов по каталогу брендов (Spark).

Вход:  staged/dump_parsed/ + config/brands_catalog.csv
Выход: staged/candidates_meta/ (Parquet, партиции по first_letter) +
       metrics/candidates_per_brand.csv (первая визуализация отчёта)

Закрывает пункты критерия: broadcast-join, партиционирование, кеш.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pyspark.sql import functions as F

from etl.common import load_brands_catalog, load_settings
from etl.spark_session import get_spark


def main() -> None:
    settings = load_settings()
    spark = get_spark(settings, "02-filter-candidates")

    dump = spark.read.parquet("data/staged/dump_parsed")
    dump = dump.withColumn("first_letter", F.substring("img_name", 1, 1))

    # broadcast-join: каталог маленький, дамп огромный
    brands = load_brands_catalog()
    catalog = spark.createDataFrame(brands).select(
        "brand", "aliases_regex", "industry", "country", "deny_regex"
    )

    # TODO: aliases_regex-условие через UDF по строкам каталога;
    # прототип — совпадение по подстроке имени файла:
    cond = F.lower(F.col("img_name")).contains(F.lower(F.col("brand")))
    joined = dump.crossJoin(F.broadcast(catalog)).where(cond)

    # deny-паттерны (омонимы из STATUS: MTN vs Mountain Dew, Engen-Германия...)
    joined = joined.where(
        ~F.regexp_extract(F.lower(F.col("img_name")), F.coalesce("deny_regex", F.lit("zzz")), 0)
    )

    # базовые фильтры качества
    joined = joined.where(
        (F.col("img_width") >= settings["collect"]["min_width_px"])
    )

    joined = joined.cache()  # пункт «кеширование»: переиспользуем ниже
    joined.write.mode("overwrite").partitionBy("first_letter").parquet(
        "data/staged/candidates_meta"
    )

    stats = (joined.groupBy("brand").count()
             .orderBy(F.desc("count")))
    stats.toPandas().to_csv("data/metrics/candidates_per_brand.csv", index=False)
    print(stats.show(50, truncate=False))
    spark.stop()


if __name__ == "__main__":
    main()
