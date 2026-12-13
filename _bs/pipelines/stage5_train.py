"""Этап 5: обучение модели (PySpark MLlib).

Задача - суррогатная (surrogate) модель скоринга детектора логотипов.

По выходным признакам каждого обнаружения (logoness, objectness, text_score,
margin) и геометрии bounding box обучаем регрессию, аппроксимирующую итоговый
``score`` детектора. Такая модель дёшева в инференсе и позволяет фильтровать
кандидаты без повтора тяжёлого прогона детектора (по сути knowledge
distillation скоринговой head).

Стек: ``pyspark.ml`` (RandomForestRegressor). Алгоритмы MLlib исполняются на
JVM, поэтому этап не зависит от Python-worker (важно: на этой машине сетевой
стек блокирует обратное соединение worker->driver).

Метрики качества (RMSE, MAE, R2) считаются через JVM-агрегаты
(``df.agg``), без ``RegressionMetrics`` (тот тянет numpy/Python-worker).
"""

from __future__ import annotations

import json
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql.functions import abs as f_abs
from pyspark.sql.functions import col, count, lit, mean, pow, sqrt, sum as f_sum
from pyspark.ml import Pipeline
from pyspark.ml.evaluation import RegressionEvaluator
from pyspark.ml.feature import VectorAssembler
from pyspark.ml.regression import RandomForestRegressor

# Признаки обнаружения: геометрия + отклики детектора.
FEATURES = [
    "bbox_x", "bbox_y", "bbox_w", "bbox_h", "bbox_area",
    "logoness", "margin", "objectness", "text_score",
]
LABEL = "score"


def _load_predictions(spark: SparkSession, path: str) -> DataFrame:
    df = spark.read.parquet(path)
    # Гарантируем числовые типы признаков/метки (из Parquet приходят int/float).
    for c in FEATURES:
        df = df.withColumn(c, col(c).cast("double"))
    df = df.withColumn(LABEL, col(LABEL).cast("double"))
    # text_score отсутствует у части датасетов (~11% строк) - отсутствие
    # текстового отклика равносильно 0. Остальные признаки полные.
    df = df.fillna(0.0, subset=FEATURES)
    # Строки без метки для регрессии непригодны.
    return df.dropna(subset=[LABEL])


def run_full(spark: SparkSession, predictions_path: str, out_dir: str) -> dict:
    """Обучает RandomForest-регрессию и сохраняет модель + метрики.

    Возвращает словарь-сводку для report.json.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    df = _load_predictions(spark, predictions_path)
    total_rows = df.count()

    # Разделение train/test (seed фиксируем для воспроизводимости).
    train, test = df.randomSplit([0.8, 0.2], seed=7)
    n_train, n_test = train.count(), test.count()

    assembler = VectorAssembler(inputCols=FEATURES, outputCol="features")
    rf = RandomForestRegressor(
        labelCol=LABEL, featuresCol="features",
        numTrees=50, maxDepth=12, seed=7,
    )
    pipeline = Pipeline(stages=[assembler, rf])
    model = pipeline.fit(train)

    preds = model.transform(test)

    # --- Метрики через JVM-агрегаты ---
    mean_y = train.select(mean(LABEL)).first()[0]
    stats = preds.agg(
        sqrt(mean(pow(col(LABEL) - col("prediction"), 2))).alias("rmse"),
        mean(f_abs(col(LABEL) - col("prediction"))).alias("mae"),
        f_sum(pow(col(LABEL) - col("prediction"), 2)).alias("ss_res"),
        f_sum(pow(col(LABEL) - lit(mean_y), 2)).alias("ss_tot"),
        count(lit(1)).alias("n"),
    ).first().asDict()

    ss_tot = stats["ss_tot"] or 0.0
    ss_res = stats["ss_res"] or 0.0
    r2 = 1.0 - (ss_res / ss_tot) if ss_tot else 0.0

    # Дублируем RMSE штатным RegressionEvaluator (тоже JVM) для сверки.
    evaluator = RegressionEvaluator(labelCol=LABEL, predictionCol="prediction",
                                    metricName="rmse")
    rmse_std = evaluator.evaluate(preds)

    # --- Важность признаков (featureImportances -> локальный numpy, без worker) ---
    rf_model = model.stages[1]
    importances = rf_model.featureImportances.toArray()
    importance = sorted(
        zip(FEATURES, (float(x) for x in importances)),
        key=lambda kv: kv[1], reverse=True,
    )

    # --- Сохранение артефактов ---
    model.write().overwrite().save(str(out / "model"))
    preds.select("dataset", "model", "image_id", LABEL, "prediction") \
        .write.mode("overwrite").parquet(str(out / "test_predictions"))

    metrics = {
        "task": "regression_surrogate_scoring",
        "algorithm": "RandomForestRegressor",
        "label": LABEL,
        "features": FEATURES,
        "n_total": total_rows,
        "n_train": n_train,
        "n_test": n_test,
        "num_trees": 50,
        "max_depth": 12,
        "rmse": round(float(stats["rmse"]), 6),
        "rmse_std_evaluator": round(float(rmse_std), 6),
        "mae": round(float(stats["mae"]), 6),
        "r2": round(float(r2), 6),
        "feature_importance": [[k, round(v, 6)] for k, v in importance],
    }
    (out / "metrics.json").write_text(
        json.dumps(metrics, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(f"[stage5] строк: {total_rows} (train {n_train} / test {n_test})")
    print(f"[stage5] RF 50 деревьев: RMSE={metrics['rmse']}, MAE={metrics['mae']}, R2={metrics['r2']}")
    top = importance[0]
    print(f"[stage5] важность: {top[0]}={top[1]:.3f} (топ из {len(FEATURES)})")
    print(f"[stage5] модель: {out / 'model'}, метрики: {out / 'metrics.json'}")
    return metrics
