"""Явные схемы DataFrame.

Элемент ETL «определение схемы»: схема задаётся структурно, а не выводится из
первой записи. Это защищает от двух проблем:

* ``inferSchema`` читает данные второй раз и берёт типы из подвыборки -
  поле ``score`` может стать ``integer`` там, где позже встретится дробное;
* вложенные массивы (``bbox``) и отсутствует ключи PASCAL VOC
  (``pose``, ``difficult``) выводятся как ``null``-колонки без порядка.

Здесь же описаны схемы для трёх raw-источников пайплайна: XML-аннотации,
JSON предсказаний детектора и YAML-реестр фактов.
"""

from __future__ import annotations

from pyspark.sql.types import (
    ArrayType,
    BooleanType,
    DoubleType,
    FloatType,
    IntegerType,
    LongType,
    StringType,
    StructField,
    StructType,
)

# --- Источник 1: аннотации PASCAL VOC (data/annotations/litw_voc) -----------
#
# XML не имеет схемы в тексте файла, поэтому схема объявляется вручную.
# Один XML содержит 0..N блоков <object>, поэтому гранулярность вывода -
# «одна строка = один аннотированный объект», а не «один файл».

ANNOTATION_SCHEMA = StructType(
    [
        StructField("domain", StringType(), False),
        StructField("dataset", StringType(), False),
        StructField("brand", StringType(), True),
        StructField("image_id", StringType(), False),
        StructField("source_path", StringType(), True),
        StructField("width", IntegerType(), True),
        StructField("height", IntegerType(), True),
        StructField("depth", IntegerType(), True),
        StructField("segmented", BooleanType(), True),
        StructField("object_count", IntegerType(), True),
        StructField("label", StringType(), True),
        StructField("pose", StringType(), True),
        StructField("truncated", IntegerType(), True),
        StructField("difficult", IntegerType(), True),
        StructField("xmin", IntegerType(), True),
        StructField("ymin", IntegerType(), True),
        StructField("xmax", IntegerType(), True),
        StructField("ymax", IntegerType(), True),
        StructField("bbox_area", LongType(), True),
        StructField("relative_area", DoubleType(), True),
    ]
)

# --- Источник 2: предсказания детектора (data/corpus) ----------------------

PREDICTION_SCHEMA = StructType(
    [
        StructField("dataset", StringType(), False),
        StructField("model", StringType(), False),
        StructField("file", StringType(), False),
        StructField("image_id", StringType(), False),
        StructField("class_name", StringType(), True),
        StructField("bbox", ArrayType(IntegerType(), True), True),
        StructField("bbox_x", IntegerType(), True),
        StructField("bbox_y", IntegerType(), True),
        StructField("bbox_w", IntegerType(), True),
        StructField("bbox_h", IntegerType(), True),
        StructField("bbox_area", LongType(), True),
        StructField("logoness", FloatType(), True),
        StructField("score", FloatType(), True),
        StructField("margin", FloatType(), True),
        StructField("objectness", FloatType(), True),
        StructField("text_score", FloatType(), True),
    ]
)

# --- Источник 3: реестр фактов (facts/*.yaml) ------------------------------

FACT_SCHEMA = StructType(
    [
        StructField("domain", StringType(), False),
        StructField("fact_id", StringType(), False),
        StructField("kind", StringType(), True),
        StructField("statement", StringType(), True),
        StructField("value", DoubleType(), True),
        StructField("unit", StringType(), True),
        StructField("status", StringType(), True),
        StructField("source", StringType(), True),
        StructField("scope", StringType(), True),
        StructField("limitation_count", IntegerType(), True),
        StructField("report_sections", StringType(), True),
    ]
)

# --- Источник 4: сводки экспериментов (experiments/**/summary.json) --------

EXPERIMENT_RUN_SCHEMA = StructType(
    [
        StructField("domain", StringType(), False),
        StructField("experiment", StringType(), False),
        StructField("run_id", StringType(), False),
        StructField("status", StringType(), True),
        StructField("model", StringType(), True),
        StructField("seed", StringType(), True),
        StructField("primary_metric", StringType(), True),
        StructField("metric_name", StringType(), False),
        StructField("metric_value", DoubleType(), True),
        StructField("metric_kind", StringType(), True),
    ]
)

# --- Витрина: плоская таблица метрик для OLAP-загрузки ---------------------

METRIC_FACT_SCHEMA = StructType(
    [
        StructField("domain", StringType(), False),
        StructField("object_type", StringType(), False),
        StructField("object_id", StringType(), False),
        StructField("metric", StringType(), False),
        StructField("value", DoubleType(), True),
        StructField("kind", StringType(), True),
        StructField("status", StringType(), True),
    ]
)
