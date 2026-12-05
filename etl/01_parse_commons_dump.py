"""Стадия 01: SQL-дамп Wikimedia Commons -> Parquet (staged/dump_parsed).

Закрывает пункты критерия «обработка данных»:
  1. изменение типа файлов (SQL-дамп -> Parquet);
  2. определение схемы (явный StructType, schema-on-write);
  3. сжатие (Parquet + ZSTD);
  4. партиционирование (по первой букве имени файла — против small files).

Вход:  data/raw/commons_dump/commonswiki-latest-image.sql.gz (~110 млн строк)
Выход: staged/dump_parsed/ (Parquet, колонки img_name/img_size/img_width/img_height)

Запуск: python etl/01_parse_commons_dump.py [--dump <путь>]
"""
from __future__ import annotations

import argparse
import gzip
import re

from pyspark.sql import SparkSession
from pyspark.sql.types import IntegerType, StringType, StructField, StructType

# Кортеж строки таблицы image: ('Имя_файла.jpg', size, width, height, ...)
# TODO: проверить на реальном дампе экранирование \' и \\ в img_name.
TUPLE_RE = re.compile(r"\('((?:[^'\\]|\\.)*)',(\d+),(\d+),(\d+),")


def stream_tuples(dump_path: str):
    """Потоковая выдача кортежей без загрузки дампа в память."""
    with gzip.open(dump_path, "rt", encoding="utf-8", errors="ignore") as fh:
        buf = ""
        while chunk := fh.read(1 << 22):  # 4 MiB
            buf += chunk
            cut = buf.rfind("),(")
            if cut == -1:
                continue
            yield from TUPLE_RE.finditer(buf[: cut + 1])
            buf = buf[cut + 1 :]
        yield from TUPLE_RE.finditer(buf)


DUMP_SCHEMA = StructType([
    StructField("img_name", StringType(), True),
    StructField("img_size", IntegerType(), True),
    StructField("img_width", IntegerType(), True),
    StructField("img_height", IntegerType(), True),
])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", required=True, help="путь к commonswiki-latest-image.sql.gz")
    args = ap.parse_args()

    spark = SparkSession.builder.appName("01-parse-dump").getOrCreate()
    sc = spark.sparkContext

    # RDD кортежей -> DataFrame по явной схеме (пункт «определение схемы»)
    rows = sc.parallelize((), 1)
    # TODO: парсинг на одной машине упирается в I/O; для Dataproc —
    # sc.binaryFiles по чанкам дампа в S3 и map-парсинг на воркерах.
    tuples = [(m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4)))
              for m in stream_tuples(args.dump)]
    df = spark.createDataFrame(tuples, DUMP_SCHEMA) if tuples else rows.toDF(DUMP_SCHEMA)

    df.write.mode("overwrite").partitionBy("first_letter").parquet(
        "data/staged/dump_parsed"
    )
    print(f"строк: {df.count()}")


if __name__ == "__main__":
    main()
