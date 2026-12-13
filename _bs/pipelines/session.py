"""Фабрика SparkSession.

Проект запускается на одной машине, поэтому используется мастер ``local[N]``
(один узел вычислений). Для переноса в кластер достаточно передать
``SPARK_MASTER=yarn`` (Yandex Dataproc) - код этапов менять не нужно.

На Windows Spark требует ``winutils.exe``: каталог ``.hadoop`` создаётся
скриптом ``setup_windows.bat`` и подхватывается отсюда автоматически.
"""

from __future__ import annotations

import os
import platform
import sys
from pathlib import Path

from pyspark.sql import SparkSession

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "output"
HADOOP_HOME = ROOT / ".hadoop"


def configure_local_env() -> None:
    """Готовит окружение процесса: JAVA_HOME, HADOOP_HOME, кодировка."""
    os.environ.setdefault("PYTHONUTF8", "1")

    java_home = os.environ.get("JAVA_HOME")
    if not java_home:
        # Spark 4 требует полноценный JDK с модулем jdk.incubator.vector:
        # урезанные runtime'ы (JBR из Android Studio) не подходят.
        candidates = [
            ROOT / ".jdk",
            Path(r"C:\Program Files\Java\jdk-17"),
            Path(r"C:\Program Files\Eclipse Adoptium\jdk-17.0.21.8-hotspot"),
        ]
        for candidate in candidates:
            if (candidate / "bin" / ("java.exe" if os.name == "nt" else "java")).exists():
                os.environ["JAVA_HOME"] = str(candidate)
                print(f"[session] JAVA_HOME: {candidate}")
                break
        else:
            print("[session] JAVA_HOME не найден - Spark не запустится", file=sys.stderr)

    if platform.system() == "Windows":
        os.environ.setdefault("SPARK_LOCAL_IP", "127.0.0.1")
        winutils = HADOOP_HOME / "bin" / "winutils.exe"
        if winutils.exists():
            os.environ["HADOOP_HOME"] = str(HADOOP_HOME)
            os.environ["PATH"] = f"{HADOOP_HOME / 'bin'};{os.environ.get('PATH', '')}"
        else:
            print(
                "[session] winutils.exe отсутствует - запустите setup_windows.bat",
                file=sys.stderr,
            )


def create_session(app_name: str, *, shuffle_partitions: int = 8) -> SparkSession:
    """Создаёт SparkSession с конфигурацией, влияющей на производительность ETL.

    ``spark.sql.parquet.compression.codec`` задаёт сжатие колоночного формата,
    ``spark.sql.adaptive.enabled`` включает AQE (персистентные оптимизации
    плана: coalesce shuffle-партиций, динамический filter pushdown).
    """
    configure_local_env()
    master = os.environ.get("SPARK_MASTER", f"local[{min(os.cpu_count() or 4, 6)}]")

    builder = (
        SparkSession.builder.appName(app_name)
        .master(master)
        .config("spark.driver.memory", os.environ.get("SPARK_DRIVER_MEMORY", "3g"))
        .config("spark.sql.shuffle.partitions", str(shuffle_partitions))
        .config("spark.sql.parquet.compression.codec", "snappy")
        .config("spark.sql.sources.partitionOverwriteMode", "dynamic")
        .config("spark.sql.adaptive.enabled", "true")
        .config("spark.sql.adaptive.coalescePartitions.enabled", "true")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.ui.showConsoleProgress", "false")
        .config("spark.sql.warehouse.dir", str(OUTPUT / "spark-warehouse"))
        # На Windows имя хоста может резолвиться в адрес контейнерной сети
        # (host.docker.internal), и Python-worker не может подключиться обратно
        # к драйверу. Фиксируем loopback.
        .config("spark.driver.bindAddress", "127.0.0.1")
        .config("spark.driver.host", "127.0.0.1")
        .config("spark.python.worker.reuse", "true")
    )
    spark = builder.getOrCreate()
    spark.sparkContext.setLogLevel("WARN")
    print(f"[session] master={master}, версия Spark={spark.version}")
    return spark


def stop_session(spark: SparkSession) -> None:
    spark.stop()
