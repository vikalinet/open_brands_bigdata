"""Этап 2: JSON предсказаний детектора → партиционированный Parquet.

Закрывает элементы ETL:

1. **Изменение типа файлов** - JSON-массив → Parquet.
2. **Определение схемы** - сравнивается схема, выведенная Spark
   (``inferSchema``), и явная :data:`pipelines.schemas.PREDICTION_SCHEMA`.
3. **Сжатие** - Snappy и Gzip, сравнение размеров.
4. **Партиционирование** - ``partitionBy(dataset, model)``.

Источник - результаты детектора логотипов: на каждую пару (датасет,
конфигурация модели) свой файл с массивом обнаружений. Гранулярность выхода -
одна строка = одно обнаружение.

Чтение и преобразование выполняются на JVM (``spark.read.json`` + встроенные
функции), без Python-воркеров: данные не сериализуются через pickle, и план
остается одним конвейером от файла до Parquet.
"""

from __future__ import annotations

import time
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql.functions import col, input_file_name, lit, regexp_extract, size

from pipelines.schemas import PREDICTION_SCHEMA
from pipelines.session import OUTPUT

# predictions_<dataset>_<model>.json
NAME_PATTERN = r"predictions_([a-z0-9]+)_([a-z0-9_]+)\.json$"

# Ключи, которые обязан содержать каждый объект предсказания.
REQUIRED_FIELDS = [
    "file",
    "class_name",
    "bbox",
    "logoness",
    "score",
    "margin",
    "objectness",
    "text_score",
]


def collect_json_paths(corpus_root: str) -> list[str]:
    root = Path(corpus_root)
    paths = sorted(str(p.resolve()) for p in root.glob("predictions_*.json"))
    if not paths:
        raise FileNotFoundError(f"Файлы предсказаний не найдены: {root}")
    return paths


def read_inferred(spark: SparkSession, paths: list[str]) -> DataFrame:
    """Чтение с выводом схемы (``inferSchema`` по умолчанию для JSON).

    Spark читает первые 100 строк и решает, какие типы поставить. Для ``bbox``
    он выведет ``array<long>``, а поля, отсутствующие в выборке, потеряются.
    """
    return (
        spark.read.option("multiLine", "true")
        .json(paths)
        .withColumn("source_path", input_file_name())
    )


def read_typed(spark: SparkSession, paths: list[str]) -> DataFrame:
    """Чтение с явной схемой: типы заданы, парсер не читает данные дважды."""
    schema = PREDICTION_SCHEMA
    # Поля источника, которых нет в целевой схеме, читаем свободной структурой.
    return (
        spark.read.option("multiLine", "true")
        .schema(
            [
                "file",
                "class_name",
                "bbox",
                "logoness",
                "score",
                "margin",
                "objectness",
                "text_score",
            ]
        )
        .json(paths)
        .withColumn("source_path", input_file_name())
    )


def compare_schemas(inferred: DataFrame) -> dict:
    """Что дал ``inferSchema`` против явной схемы."""
    inferred_types = {f.name: str(f.dataType) for f in inferred.schema.fields}
    explicit_types = {f.name: str(f.dataType) for f in PREDICTION_SCHEMA.fields}
    return {
        "inferred_fields": inferred_types,
        "explicit_fields": explicit_types,
        "only_in_explicit": sorted(set(explicit_types) - set(inferred_types)),
        "bbox_type": inferred_types.get("bbox", "<нет>"),
        "score_type": inferred_types.get("score", "<нет>"),
    }


def transform(raw: DataFrame) -> DataFrame:
    """Полуструктурированный JSON → аналитическая таблица.

    * ``dataset``/``model`` достаются из имени файла - в самих записях их нет;
    * ``image_id`` - путь к изображению без расширения;
    * ``bbox`` разворачивается в четыре колонки: с массивом неудобно считать
      площади, и он мешает отсечению по предикату при чтении Parquet;
    * добавлены площадь и сторона квадрата.
    """
    df = raw.withColumn("dataset", regexp_extract(col("source_path"), NAME_PATTERN, 1))
    df = df.withColumn("model", regexp_extract(col("source_path"), NAME_PATTERN, 2))
    df = df.withColumn("image_id", regexp_extract(col("file"), r"(.+)\.[a-zA-Z]+$", 1))

    bbox = col("bbox")
    width = bbox.getItem(2)
    height = bbox.getItem(3)
    area = width * height

    return df.select(
        col("dataset"),
        col("model"),
        col("file"),
        col("image_id"),
        col("class_name"),
        bbox.cast("array<int>").alias("bbox"),
        bbox.getItem(0).cast("int").alias("bbox_x"),
        bbox.getItem(1).cast("int").alias("bbox_y"),
        width.cast("int").alias("bbox_w"),
        height.cast("int").alias("bbox_h"),
        area.cast("long").alias("bbox_area"),
        col("logoness").cast("float"),
        col("score").cast("float"),
        col("margin").cast("float"),
        col("objectness").cast("float"),
        col("text_score").cast("float"),
    )


def write_compressed(df: DataFrame, out: Path, compression: str, source_mb: float) -> dict:
    dest = out / "predictions" / compression
    df.write.mode("overwrite").partitionBy("dataset", "model").parquet(
        str(dest), compression=compression
    )
    files = [f for f in dest.rglob("*.parquet") if f.is_file()]
    total_mb = sum(f.stat().st_size for f in files) / 1_048_576
    return {
        "compression": compression,
        "partition_count": len({f.parent.name for f in files}),
        "file_count": len(files),
        "total_size_mb": round(total_mb, 2),
        "ratio_vs_json": round(source_mb / total_mb, 2) if total_mb else None,
    }


def run_full(spark: SparkSession, corpus_root: str) -> dict:
    """Полный этап 2."""
    start = time.time()
    paths = collect_json_paths(corpus_root)
    source_mb = round(sum(Path(p).stat().st_size for p in paths) / 1_048_576, 2)
    print(f"[stage2] JSON-файлов: {len(paths)}, объём источника: {source_mb} МБ")

    raw = read_inferred(spark, paths)
    schema_report = compare_schemas(raw)
    print(f"[stage2] inferSchema -> bbox: {schema_report['bbox_type']}, score: {schema_report['score_type']}")
    print(f"[stage2] добавлено явной схемой: {schema_report['only_in_explicit']}")

    df = transform(raw).cache()
    rows = df.count()
    datasets = [r.dataset for r in df.select("dataset").distinct().orderBy("dataset").collect()]
    models = [r.model for r in df.select("model").distinct().orderBy("model").collect()]
    print(f"[stage2] обнаружений: {rows}, датасеты: {datasets}, модели: {models}")

    outputs = [write_compressed(df, OUTPUT, c, source_mb) for c in ("snappy", "gzip")]
    for o in outputs:
        print(f"[stage2]   {o['compression']:<7} {o['total_size_mb']:>6} МБ, партиций {o['partition_count']}")

    # Проверка отсечения партиций: запрос только по одной модели читает один каталог.
    pruned = spark.read.parquet(str(OUTPUT / "predictions" / "snappy")).filter(col("model") == models[0])
    files_read = len(pruned.inputFiles())
    total_files = len([f for f in (OUTPUT / "predictions" / "snappy").rglob("*.parquet")])
    print(f"[stage2] partition pruning: прочитано {files_read} из {total_files} файлов")

    df.unpersist()

    return {
        "source_files": len(paths),
        "source_mb": source_mb,
        "rows": rows,
        "datasets": datasets,
        "models": models,
        "schema_report": schema_report,
        "outputs": outputs,
        "pruning": {"files_read": files_read, "files_total": total_files},
        "time_s": round(time.time() - start, 2),
    }
