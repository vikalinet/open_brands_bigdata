"""Этап 3: сводки экспериментов и реестр фактов → витрина метрик.

Закрывает элементы ETL:

1. **Изменение типа файлов** - YAML и вложенный JSON сначала нормализуются в
   JSON-lines (``output/staging``), затем читаются Spark и пишутся в Parquet/CSV.
2. **Определение схемы** - ``EXPERIMENT_RUN_SCHEMA``, ``FACT_SCHEMA``.
3. **Кеширование** - замер времени одинакового агрегатного запроса без кэша и
   с ``cache()``.
4. **Партиционирование** - витрина пишется ``partitionBy(domain)``.

YAML Spark не читает нативно, а ``summary.json`` имеет вложенные словари
(метрики запуска, метрики по подгруппам). Поэтому разбор делает Python на
водителе, а дальше работает распределённый движок: нормализованные строки
попадают в ``spark.read.json``, и все агрегаты считаются на JVM.

Витрина длинная (объект, метрика, значение): набор метрик различается по
доменам - у лиц это TAR/FMR, у логотипов mAP/FPR/NDCG. Широкая таблица
дала бы десятки пустых колонок, а длинная ложится в ClickHouse как есть.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import yaml
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql.functions import col, count, lit, mean

from pipelines.schemas import EXPERIMENT_RUN_SCHEMA, FACT_SCHEMA, METRIC_FACT_SCHEMA
from pipelines.session import OUTPUT

STAGING = OUTPUT / "staging"


def _flatten_runs(summary: dict, domain: str, experiment: str) -> list[dict]:
    """``summary.json`` → плоские строки «запуск × метрика»."""
    primary = summary.get("primary_metric") or ""
    rows: list[dict] = []
    for run in summary.get("runs") or []:
        base = {
            "domain": domain,
            "experiment": experiment,
            "run_id": run.get("run_id") or "unknown",
            "status": run.get("status"),
            "model": None if run.get("model") is None else str(run.get("model")),
            "seed": None if run.get("seed") is None else str(run.get("seed")),
            "primary_metric": primary,
        }
        for group, metrics in (run.get("metrics") or {}).items():
            if isinstance(metrics, dict):
                # Метрики, сгруппированные по порогу/подгруппе.
                for name, value in metrics.items():
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        rows.append(
                            {
                                **base,
                                "metric_name": f"{group}.{name}",
                                "metric_value": float(value),
                                "metric_kind": "group",
                            }
                        )
            elif isinstance(metrics, (int, float)) and not isinstance(metrics, bool):
                rows.append(
                    {
                        **base,
                        "metric_name": group,
                        "metric_value": float(metrics),
                        "metric_kind": "primary" if group == primary else "secondary",
                    }
                )
    return rows


def normalize_experiments(experiments_root: str) -> tuple[list[str], int]:
    """``experiments/**/summary.json`` → JSON-lines в staging."""
    root = Path(experiments_root)
    STAGING.mkdir(parents=True, exist_ok=True)
    target = STAGING / "experiment_runs.jsonl"

    rows: list[dict] = []
    summaries = sorted(root.glob("*/*/summary.json"))
    for path in summaries:
        payload = json.loads(path.read_text(encoding="utf-8"))
        domain = path.parent.parent.name
        experiment = path.parent.name
        rows.extend(_flatten_runs(payload, domain, experiment))

    with target.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    print(f"[stage3] сводок: {len(summaries)}, строк «запуск × метрика»: {len(rows)}")
    return [str(target.resolve())], len(rows)


def normalize_facts(facts_root: str) -> tuple[list[str], int]:
    """``facts/*.yaml`` → JSON-lines в staging."""
    root = Path(facts_root)
    STAGING.mkdir(parents=True, exist_ok=True)
    target = STAGING / "facts.jsonl"

    rows: list[dict] = []
    files = sorted(root.glob("*.yaml"))
    for path in files:
        domain = path.stem
        payload = yaml.safe_load(path.read_text(encoding="utf-8")) or []
        for item in payload:
            if not isinstance(item, dict):
                continue
            value = item.get("value")
            sections = item.get("report_sections") or []
            rows.append(
                {
                    "domain": domain,
                    "fact_id": item.get("id"),
                    "kind": item.get("kind"),
                    "statement": item.get("statement"),
                    "value": float(value)
                    if isinstance(value, (int, float)) and not isinstance(value, bool)
                    else None,
                    "unit": item.get("unit"),
                    "status": item.get("status"),
                    "source": item.get("source") if isinstance(item.get("source"), str) else None,
                    "scope": item.get("scope"),
                    "limitation_count": len(item.get("limitations") or []),
                    "report_sections": ",".join(str(s) for s in sections),
                }
            )

    with target.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    print(f"[stage3] фактов: {len(rows)} из {len(files)} файлов")
    return [str(target.resolve())], len(rows)


def load_experiments(spark: SparkSession, paths: list[str]) -> DataFrame:
    return spark.read.option("multiLine", "false").schema(EXPERIMENT_RUN_SCHEMA).json(paths)


def load_facts(spark: SparkSession, paths: list[str]) -> DataFrame:
    return spark.read.option("multiLine", "false").schema(FACT_SCHEMA).json(paths)


def build_metric_store(experiments: DataFrame, facts: DataFrame) -> DataFrame:
    """Длинные метрики двух источников → одна витрина для OLAP."""
    from_exp = experiments.select(
        col("domain"),
        lit("experiment").alias("object_type"),
        col("experiment").alias("object_id"),
        col("metric_name").alias("metric"),
        col("metric_value").alias("value"),
        col("metric_kind").alias("kind"),
        col("status"),
    )
    from_facts = facts.filter(col("value").isNotNull()).select(
        col("domain"),
        col("kind").alias("object_type"),
        col("fact_id").alias("object_id"),
        col("kind").alias("metric"),
        col("value"),
        col("kind"),
        col("status"),
    )
    return from_exp.unionByName(from_facts).select(*[f.name for f in METRIC_FACT_SCHEMA.fields])


def measure_caching(spark: SparkSession, store: DataFrame) -> dict:
    """Замер эффекта кеширования на повторяющейся агрегации."""
    query = store.groupBy("domain", "object_type").agg(
        mean("value").alias("avg_value"), count("metric").alias("metric_count")
    )

    start = time.time()
    rows_first = query.count()
    first_time = time.time() - start

    store.cache()
    store.count()  # прогрев: кэш наполняется одним действием

    start = time.time()
    rows_second = query.count()
    second_time = time.time() - start

    print(
        f"[stage3] кеширование: без кэша {first_time:.2f}с, с кэшем {second_time:.2f}с "
        f"(строк {rows_first})"
    )
    store.unpersist()
    return {
        "rows": rows_first,
        "rows_after_cache": rows_second,
        "time_without_cache_s": round(first_time, 3),
        "time_with_cache_s": round(second_time, 3),
    }


def write_outputs(store: DataFrame, facts: DataFrame, out: Path) -> dict:
    """Витрина → Parquet (Object Storage) + CSV (загрузка в ClickHouse)."""
    parquet_dest = out / "metrics" / "parquet"
    store.write.mode("overwrite").partitionBy("domain").parquet(str(parquet_dest))

    csv_dest = out / "metrics" / "csv"
    store.coalesce(1).write.mode("overwrite").option("header", "true").csv(str(csv_dest))

    facts_dest = out / "facts"
    facts.write.mode("overwrite").parquet(str(facts_dest))

    csv_file = next((f for f in csv_dest.glob("*.csv") if f.is_file()), None)
    parquet_mb = sum(f.stat().st_size for f in parquet_dest.rglob("*.parquet")) / 1_048_576

    result = {
        "rows": store.count(),
        "parquet_mb": round(parquet_mb, 3),
        "csv_mb": round(csv_file.stat().st_size / 1_048_576, 3) if csv_file else 0,
        "csv_file": csv_file.name if csv_file else None,
    }
    print(f"[stage3] витрина: {result['rows']} строк, Parquet {result['parquet_mb']} МБ, CSV {result['csv_mb']} МБ")
    return result


def run_full(spark: SparkSession, experiments_root: str, facts_root: str) -> dict:
    start = time.time()
    exp_paths, exp_rows = normalize_experiments(experiments_root)
    fact_paths, fact_rows = normalize_facts(facts_root)

    experiments = load_experiments(spark, exp_paths)
    facts = load_facts(spark, fact_paths)
    store = build_metric_store(experiments, facts).cache()

    cache_stats = measure_caching(spark, store)
    outputs = write_outputs(store, facts, OUTPUT)
    domains = [r.domain for r in store.select("domain").distinct().orderBy("domain").collect()]
    store.unpersist()

    return {
        "experiment_metric_rows": exp_rows,
        "fact_rows": fact_rows,
        "domains": domains,
        "cache": cache_stats,
        "outputs": outputs,
        "time_s": round(time.time() - start, 2),
    }
