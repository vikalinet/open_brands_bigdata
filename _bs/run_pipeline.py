#!/usr/bin/env python3
"""Оркестратор ETL-пайплайна.

    python run_pipeline.py            # полный запуск
    python run_pipeline.py --stage 1  # только этап 1 (XML)
    python run_pipeline.py --stage 2  # только этап 2 (JSON)
    python run_pipeline.py --stage 3  # только этап 3 (метрики)
    python run_pipeline.py --stage 4  # только этап 4 (DAG)
    python run_pipeline.py --stage 5  # только этап 5 (обучение модели)

Все промежуточные файлы пишутся в output/. Артефакты:
  output/annotations/  — Parquet с XML-аннотациями (snappy/gzip/zstd)
  output/predictions/  — Parquet с корпусом предсказаний
  output/metrics/      — витрина метрик (parquet + csv)
  output/facts/        — факты в Parquet
  output/training/     — модель MLlib, метрики, предсказания на test
  output/plans/        — физические планы Spark
  output/dag.png       — диаграмма DAG
  output/report.json   — сводка (размеры, строки, время)
"""

from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "output"
ANNOTATIONS = ROOT / "data" / "annotations" / "litw_voc"
CORPUS = ROOT / "data" / "corpus"
FACTS = ROOT / "facts"
EXPERIMENTS = ROOT / "experiments"

import sys
sys.path.insert(0, str(ROOT))

from pipelines.session import create_session, stop_session
from pipelines.stage1_xml import run_full as run_stage1
from pipelines.stage2_predictions import run_full as run_stage2
from pipelines.stage3_metrics import run_full as run_stage3
from pipelines.stage4_dag import render_pipeline_dag, print_plans
from pipelines.stage5_train import run_full as run_stage5


def main(stages: list[int] | None = None) -> None:
    stages = stages or [1, 2, 3, 4, 5]
    report: dict = {"stages": {}, "total_time_s": 0}
    OUTPUT.mkdir(parents=True, exist_ok=True)
    dag_path = OUTPUT / "dag.png"

    # Сессия создаётся один раз и переиспользуется между этапами -
    # это экономит время запуска JVM (15-30 секунд).
    spark = create_session("picvario-bigdata-ETL")

    overall_start = time.time()
    print(f"\n{'='*60}")
    print(f"  ETL-пайплайн: этапы {stages}")
    print(f"{'='*60}\n")

    if 1 in stages:
        t = time.time()
        result = run_stage1(spark, str(ANNOTATIONS))
        report["stages"][1] = {"result": result, "time_s": round(time.time() - t, 2)}
        print(f"\n[report] Этап 1: {report['stages'][1]['time_s']}с\n")

    if 2 in stages:
        t = time.time()
        result = run_stage2(spark, str(CORPUS))
        report["stages"][2] = {"result": result, "time_s": round(time.time() - t, 2)}
        print(f"\n[report] Этап 2: {report['stages'][2]['time_s']}с\n")

    if 3 in stages:
        t = time.time()
        result = run_stage3(spark, str(EXPERIMENTS), str(FACTS))
        report["stages"][3] = {"result": result, "time_s": round(time.time() - t, 2)}
        print(f"\n[report] Этап 3: {report['stages'][3]['time_s']}с\n")

    if 4 in stages:
        t = time.time()
        dag_path = OUTPUT / "dag.png"
        render_pipeline_dag(dag_path)

        # Физические планы Spark (элемент DAG)
        # Берём уже сохранённые Parquet-таблицы (этапы 1-3) и показываем их
        # планы исполнения: pushdown, partition pruning, shuffle.
        print("\n[report] Физические планы Spark:")
        frames = {}
        for label, sub in [
            ("annotations_xml_to_parquet", "annotations/snappy"),
            ("predictions_json_to_parquet", "predictions/snappy"),
            ("metrics_store", "metrics/parquet"),
        ]:
            path = OUTPUT / sub
            if path.exists():
                frames[label] = spark.read.parquet(str(path))
        if frames:
            print_plans(spark, frames, OUTPUT / "plans")
        else:
            print("  (нет сохранённых таблиц - запустите этапы 1-3)")

        report["stages"][4] = {"time_s": round(time.time() - t, 2)}
        print(f"\n[report] Этап 4: {report['stages'][4]['time_s']}с\n")

    if 5 in stages:
        t = time.time()
        preds_path = OUTPUT / "predictions" / "snappy"
        if not preds_path.exists():
            print("\n[stage5] нет output/predictions - запустите этап 2")
        else:
            result = run_stage5(spark, str(preds_path), str(OUTPUT / "training"))
            report["stages"][5] = {"result": result, "time_s": round(time.time() - t, 2)}
            print(f"\n[report] Этап 5: {report['stages'][5]['time_s']}с\n")

    report["total_time_s"] = round(time.time() - overall_start, 2)
    (OUTPUT / "report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"\n{'='*60}")
    print(f"  Готово за {report['total_time_s']}с")
    print(f"  Сводка: {OUTPUT / 'report.json'}")
    print(f"  Диаграмма: {dag_path}")
    print(f"{'='*60}")

    stop_session(spark)


if __name__ == "__main__":
    stages = None
    if len(sys.argv) > 2 and sys.argv[1] == "--stage":
        stages = [int(sys.argv[2])]
    elif len(sys.argv) > 2 and sys.argv[1] == "--stages":
        stages = [int(s) for s in sys.argv[2].split(",")]
    main(stages=stages)
