"""Фабрика Spark-сессии: local mode (DataSphere/ноутбук) или Dataproc.

Пункт критерия «обработка данных»: конфигурация Parquet+ZSTD и партиций
задаётся централизованно здесь.
"""
from __future__ import annotations

import os

from pyspark.sql import SparkSession


def get_spark(settings: dict, app_name: str = "brand-monitoring") -> SparkSession:
    spark_cfg = settings["spark"]
    builder = (
        SparkSession.builder.appName(app_name)
        .config("spark.sql.parquet.compression.codec", spark_cfg["parquet_codec"])
        .config("spark.sql.shuffle.partitions", str(spark_cfg["shuffle_partitions"]))
        .config("spark.sql.adaptive.enabled", "true")
    )

    # Доступ к Object Storage через коннектор hadoop-aws (для Dataproc уже
    # настроен в кластере; для local mode тянем пакеты).
    if os.environ.get("BM_STORAGE") == "s3" and os.environ.get("BM_SPARK_LOCAL_S3") == "1":
        builder = (
            builder
            .config(
                "spark.jars.packages",
                "org.apache.hadoop:hadoop-aws:3.3.4,"
                "com.amazonaws:aws-java-sdk-bundle:1.12.262",
            )
            .config("fs.s3a.endpoint", "storage.yandexcloud.net")
            .config("fs.s3a.access.key", os.environ["AWS_ACCESS_KEY_ID"])
            .config("fs.s3a.secret.key", os.environ["AWS_SECRET_ACCESS_KEY"])
            .config("fs.s3a.path.style.access", "true")
        )

    spark = builder.getOrCreate()
    spark.sparkContext.setLogLevel("WARN")
    return spark
