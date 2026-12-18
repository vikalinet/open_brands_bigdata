"""Фабрика Spark-сессии: local mode (DataSphere/ноутбук) или Dataproc.

Пункт критерия «обработка данных»: конфигурация Parquet+ZSTD и партиций
задаётся централизованно здесь.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from pyspark.sql import SparkSession


def get_spark(settings: dict, app_name: str = "brand-monitoring") -> SparkSession:
    spark_cfg = settings["spark"]
    master = spark_cfg.get("master", "local[*]")
    builder = (
        SparkSession.builder.appName(app_name)
        .master(master)
        .config("spark.sql.parquet.compression.codec", spark_cfg["parquet_codec"])
        .config("spark.sql.shuffle.partitions", str(spark_cfg["shuffle_partitions"]))
        .config("spark.sql.adaptive.enabled", "true")
    )

    # Local mode (Windows в т.ч.): без явного loopback PySpark падает с
    # "Timed out while waiting for the Python worker to connect back" —
    # драйвер биндится не на тот интерфейс (IPv6/hostname), и Python-workflow
    # не может к нему подключиться. На кластере (master=yarn/k8s) эти ключи
    # задаёт менеджер, поэтому включаем только для local.
    if master.startswith("local"):
        # Принудительный однопоточный local — обход Windows-проблемы с
        # битым биндингом драйвера. На Linux это не нужно и лишь режет
        # скорость (4 ядра -> 1), поэтому там оставляем master как задан.
        if os.name == "nt":
            builder = (
                builder.config("spark.driver.host", "127.0.0.1")
                .config("spark.driver.bindAddress", "127.0.0.1")
                .config("spark.master", "local")
            )
        os.environ.setdefault("SPARK_LOCAL_IP", "127.0.0.1")

    # Windows: без HADOOP_HOME с winutils.exe любая запись Spark'ом падает
    # с «HADOOP_HOME and hadoop.home.dir are unset» (чтение при этом работает).
    # В Linux (DataSphere / Data Processing) это не нужно.
    # Авто-подхват: если в репозитории лежит tools/hadoop/bin/winutils.exe
    # (скачан winutils для hadoop 3.3.x, совместим с 3.4.1 из pyspark 4.x),
    # выставляем HADOOP_HOME и PATH сами — иначе каждый прогон требует ручной
    # экспорта переменных.
    if os.name == "nt" and not os.environ.get("HADOOP_HOME"):
        local_hadoop = Path(__file__).resolve().parents[1] / "tools" / "hadoop"
        if (local_hadoop / "bin" / "winutils.exe").exists():
            os.environ["HADOOP_HOME"] = str(local_hadoop)
            os.environ["PATH"] = (
                str(local_hadoop / "bin") + os.pathsep + os.environ.get("PATH", "")
            )
        else:
            print(
                "ВНИМАНИЕ (Windows): HADOOP_HOME не задан — чтение Spark'ом работает, "
                "но запись Parquet/JSON упадёт с 'HADOOP_HOME and hadoop.home.dir are "
                "unset'. Скачайте winutils.exe в tools/hadoop/bin (или положите в "
                "<HADOOP_HOME>\\bin и экспортируйте HADOOP_HOME), либо гоняйте стадию "
                "в DataSphere (Linux).",
                file=sys.stderr,
            )

    # Доступ к Object Storage через коннектор hadoop-aws (для Dataproc уже
    # настроен в кластере; для local mode тянем пакеты).
    if (
        os.environ.get("BM_STORAGE") == "s3"
        and os.environ.get("BM_SPARK_LOCAL_S3") == "1"
    ):
        builder = (
            builder.config(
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
