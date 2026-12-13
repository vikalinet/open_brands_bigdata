"""Этап 1: XML-аннотации PASCAL VOC → Parquet.

Закрывает элементы ETL:

1. **Изменение типа файлов** - текст XML становится колоночным Parquet.
2. **Определение схемы** - сравниваются схема, которую Spark вывел из XML
   сам (``read.xml`` без ``schema``), и явная плоская
   :data:`pipelines.schemas.ANNOTATION_SCHEMA`.
3. **Сжатие** - одна и та же таблица пишется в Snappy, Gzip и Zstd, размеры
   сравниваются.
4. **Партиционирование** - ``partitionBy(domain, brand)``.
5. **Кеширование** - ``cache()`` перед тремя записями, чтобы XML не парсился
   заново на каждый кодек.

Гранулярность выхода: одна строка = один аннотированный объект. В XML их
несколько, поэтому массив ``object`` разворачивается ``explode``.

Разбор делает движок Spark (нативный XML-источник), Python-воркеры не
используются: данные не сериализуются через pickle, план остаётся одним
конвейером от файла до Parquet.
"""

from __future__ import annotations

import time
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql.functions import col, explode, input_file_name, lit, regexp_extract, size

from pipelines.schemas import ANNOTATION_SCHEMA
from pipelines.session import OUTPUT

# Путь к XML внутри каталога: .../<brand>/<image>.xml
BRAND_PATTERN = r"/([^/]+)/[^/]+\.xml$"
FILE_PATTERN = r"/([^/]+)\.xml$"

# Корневой тег одной аннотации в PASCAL VOC.
ROW_TAG = "annotation"


def collect_xml_paths(annotations_root: str) -> list[str]:
    """Список XML-файлов.

    Каталог содержит и не-XML файлы (списки URL), поэтому расширение
    фильтруется здесь. Пути передаются списком: glob ``*/*.xml`` в локальной
    ФС на Windows не разворачивается, а ``Path.as_uri()`` кодирует пробелы в
    именах брендов (``bank of america``), и Hadoop такой путь не находит.
    """
    root = Path(annotations_root)
    paths = sorted(str(p.resolve()) for p in root.rglob("*.xml"))
    if not paths:
        raise FileNotFoundError(f"XML-аннотации не найдены: {root}")
    return paths


def read_xml_inferred(spark: SparkSession, paths: list[str]) -> DataFrame:
    """Чтение с автоопределением схемы.

    ``read.xml`` сам обходит документы и строит вложенную схему: повторяющийся
    тег ``<object>`` становится ``array<struct<...>>``. Минус - данные читаются
    дважды (первый проход ради схемы).
    """
    return (
        spark.read.xml(paths, rowTag=ROW_TAG)
        .withColumn("source_path", input_file_name())
    )


def parse_annotations(inferred: DataFrame) -> DataFrame:
    """Вложенная схема XML → плоская аналитическая таблица.

    ``object`` разворачивается в строки, вложенные ``bndbox`` и ``size``
    поднимаются в колонки верхнего уровня, из пути берутся бренд и имя файла.
    Площадь и доля кадра считаются здесь же - производные признаки дешевле
    считать один раз при записи, чем на каждом запросе.
    """
    objects = inferred.withColumn(
        "brand", regexp_extract(col("source_path"), BRAND_PATTERN, 1)
    ).withColumn(
        "image_file", regexp_extract(col("source_path"), FILE_PATTERN, 1)
    ).withColumn(
        "object_count", size(col("object"))
    ).withColumn(
        "obj", explode(col("object"))
    )

    width = col("size.width")
    height = col("size.height")
    bbox_area = (col("obj.bndbox.xmax") - col("obj.bndbox.xmin")) * (
        col("obj.bndbox.ymax") - col("obj.bndbox.ymin")
    )

    parsed = objects.select(
        lit("logos").alias("domain"),
        lit("litw").alias("dataset"),
        col("brand"),
        col("image_file").alias("image_id"),
        col("source_path"),
        width.cast("int").alias("width"),
        height.cast("int").alias("height"),
        col("size.depth").cast("int").alias("depth"),
        (col("segmented") == 1).alias("segmented"),
        col("object_count").cast("int"),
        col("obj.name").alias("label"),
        col("obj.pose").alias("pose"),
        col("obj.truncated").cast("int").alias("truncated"),
        col("obj.difficult").cast("int").alias("difficult"),
        col("obj.bndbox.xmin").cast("int").alias("xmin"),
        col("obj.bndbox.ymin").cast("int").alias("ymin"),
        col("obj.bndbox.xmax").cast("int").alias("xmax"),
        col("obj.bndbox.ymax").cast("int").alias("ymax"),
        bbox_area.cast("bigint").alias("bbox_area"),
        (bbox_area / (width * height)).cast("double").alias("relative_area"),
    )
    return parsed.select(*[f.name for f in ANNOTATION_SCHEMA.fields])


def compare_schemas(inferred: DataFrame) -> dict:
    """Что вывел Spark из XML против явной плоской схемы."""
    nested = {f.name: str(f.dataType) for f in inferred.schema.fields}
    explicit = {f.name: str(f.dataType) for f in ANNOTATION_SCHEMA.fields}
    return {
        "inferred_from_xml": nested,
        "explicit_flat": explicit,
        "nested_types": sorted(t for t in nested.values() if t.startswith(("struct", "array"))),
        "flat_fields": len(explicit),
        "top_level_fields": len(nested),
    }


def write_compressed(df: DataFrame, out: Path, compression: str) -> dict:
    """Запись партиционированного Parquet в указанном кодексе."""
    dest = out / "annotations" / compression
    df.write.mode("overwrite").partitionBy("domain", "brand").parquet(
        str(dest), compression=compression
    )
    files = [f for f in dest.rglob("*.parquet") if f.is_file()]
    total = sum(f.stat().st_size for f in files)
    return {
        "compression": compression,
        "file_count": len(files),
        "total_size_mb": round(total / 1_048_576, 2),
    }


def run_full(spark: SparkSession, annotations_root: str) -> dict:
    """Полный этап 1. Возвращает сводку для output/report.json."""
    start = time.time()
    paths = collect_xml_paths(annotations_root)
    source_mb = round(sum(Path(p).stat().st_size for p in paths) / 1_048_576, 2)
    print(f"[stage1] XML-файлов: {len(paths)}, объём источника: {source_mb} МБ")

    inferred = read_xml_inferred(spark, paths)
    schema_report = compare_schemas(inferred)
    print(f"[stage1] схема из XML: {list(schema_report['inferred_from_xml'])}")
    print(f"[stage1] вложенные типы: {schema_report['nested_types']}")

    # Кеширование: XML разбирается один раз, записей будет три.
    df = parse_annotations(inferred).cache()
    rows = df.count()
    files = df.select("source_path").distinct().count()
    brands = df.select("brand").distinct().count()
    print(f"[stage1] объектов: {rows}, изображений: {files}, брендов: {brands} ({time.time() - start:.1f}с)")

    outputs = [write_compressed(df, OUTPUT, c) for c in ("snappy", "gzip", "zstd")]
    for o in outputs:
        print(f"[stage1]   {o['compression']:<7} {o['total_size_mb']:>6} МБ, файлов {o['file_count']}")

    df.unpersist()
    best = min(outputs, key=lambda o: o["total_size_mb"])

    return {
        "source_files": len(paths),
        "source_mb": source_mb,
        "rows": rows,
        "images": files,
        "brands": brands,
        "schema_report": schema_report,
        "outputs": outputs,
        "compression_ratio": round(source_mb / best["total_size_mb"], 2) if best["total_size_mb"] else None,
        "time_s": round(time.time() - start, 2),
    }
