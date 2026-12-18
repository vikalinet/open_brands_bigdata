"""Стадия 05: консолидация метаданных в единый curated-Parquet.

Вход:  curated/splits.parquet (стадия 04)
Выход: curated/metadata.parquet (партиции industry/brand, ZSTD) +
       metrics/dataset_stats.csv

Закрывает пункты критерия: сжатие, партиционирование, кеш, смена формата.

Два пути записи:
  - Spark, если pyspark и JDK доступны (демонстрация Big Data-стека);
  - pandas + pyarrow, если Spark недоступен (VPS без JVM, мало памяти).
Оба дают одинаковое партиционирование industry/brand и ZSTD.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from etl.common import load_settings

ROOT = Path(__file__).resolve().parents[1]
SPLITS = ROOT / "data" / "curated" / "splits.parquet"
OUT = ROOT / "data" / "curated" / "metadata.parquet"
STATS = ROOT / "data" / "metrics" / "dataset_stats.csv"


def _write_with_spark(settings) -> None:
    from pyspark.sql import functions as F

    from etl.spark_session import get_spark

    spark = get_spark(settings, "05-build-parquet")
    df = spark.read.parquet(str(SPLITS)).withColumn("domain", F.lit("street")).cache()
    (df.write.mode("overwrite").partitionBy("industry", "brand").parquet(str(OUT)))
    stats = (
        df.groupBy("license")
        .agg(
            F.count("*").alias("n"),
            F.sum(F.col("commercial_ok").cast("int")).alias("commercial_ok_n"),
        )
        .orderBy(F.desc("n"))
    )
    # toPandas() падает на этой машине (Python worker не подключается),
    # поэтому собираем агрегат через collect() и пишем через pandas явно.
    import pandas as pd

    rows = [r.asDict() for r in stats.collect()]
    STATS.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(STATS, index=False)
    for r in rows:
        print(r)
    spark.stop()


def _write_with_pandas() -> None:
    import pandas as pd

    df = pd.read_parquet(SPLITS)
    df["domain"] = "street"
    OUT.mkdir(parents=True, exist_ok=True)
    # pyarrow partition_cols ведёт себя как Spark partitionBy: колонки
    # партиции уходят в путь и не дублируются в теле файла
    df.to_parquet(
        OUT, partition_cols=["industry", "brand"], compression="zstd", index=False
    )
    stats = (
        df.assign(commercial_ok=df["commercial_ok"].astype(int))
        .groupby("license")
        .agg(n=("brand", "size"), commercial_ok_n=("commercial_ok", "sum"))
        .reset_index()
        .sort_values("n", ascending=False)
    )
    STATS.parent.mkdir(parents=True, exist_ok=True)
    stats.to_csv(STATS, index=False)
    print(stats.to_string(index=False))


def main() -> None:
    settings = load_settings()
    try:
        import pyspark  # noqa: F401

        _write_with_spark(settings)
        print("05: записано через Spark")
    except Exception as exc:  # нет JVM, нет места, нет пакета
        print(
            f"05: Spark недоступен ({type(exc).__name__}: {exc}); "
            f"использую pandas + pyarrow"
        )
        _write_with_pandas()
        print("05: записано через pandas")

    n_files = sum(1 for _ in OUT.rglob("*.parquet"))
    print(f"партиций industry/brand: {n_files}")


if __name__ == "__main__":
    main()
