"""Дашборды и визуализации (критерий «визуализации, графики»).

Генерирует PNG в `reports/figures/` из метаданных и метрик.
Материал для отчёта, презентации и раздела «итоговые визуализации».
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns

FIG = Path("reports/figures")
FIG.mkdir(parents=True, exist_ok=True)
sns.set_theme(style="whitegrid")


def fig_candidates_per_brand():
    df = pd.read_csv("data/metrics/candidates_per_brand.csv").head(30)
    plt.figure(figsize=(10, 8))
    sns.barplot(data=df, y="brand", x="count", color="#4c72b0")
    plt.title("Кандидаты по брендам до OCR-гейта")
    plt.tight_layout()
    plt.savefig(FIG / "candidates_per_brand.png", dpi=150)
    plt.close()


def fig_license_pie():
    df = pd.read_csv("data/metrics/dataset_stats.csv")
    plt.figure(figsize=(7, 7))
    plt.pie(df.n, labels=df.license, autopct="%1.1f%%")
    plt.title("Лицензии curated-датасета")
    plt.savefig(FIG / "license_pie.png", dpi=150)
    plt.close()


def fig_training_curves():
    for stage in ("pretrain", "finetune"):
        p = Path(f"data/metrics/cls_{stage}.json")
        if not p.exists():
            continue
        hist = pd.DataFrame(json.loads(p.read_text())["history"])
        plt.plot(hist.epoch, hist.train_top1, label=f"cls {stage}")
    p = Path("data/metrics/clip_baseline.json")
    if p.exists():
        clip = json.loads(p.read_text())["top1"]
        plt.axhline(clip, ls="--", label=f"CLIP zero-shot top-1={clip:.2f}")
    plt.xlabel("epoch"); plt.ylabel("top-1"); plt.legend(); plt.title("Обучение")
    plt.savefig(FIG / "training_curves.png", dpi=150)
    plt.close()


def fig_spark_local_vs_cluster():
    # заполнить по факту прогонов: {"local": sec, "cluster": sec}
    times = json.loads(Path("data/metrics/spark_times.json").read_text())
    plt.figure(figsize=(5, 4))
    plt.bar(times.keys(), times.values(), color=["#c44e52", "#55a868"])
    plt.ylabel("секунды"); plt.title("Spark: один узел vs кластер")
    plt.savefig(FIG / "spark_local_vs_cluster.png", dpi=150)
    plt.close()


def fig_confusion_matrix():
    # требуется predictions.csv: file, y_true, y_pred (после eval)
    p = Path("data/metrics/predictions.csv")
    if not p.exists():
        return
    df = pd.read_csv(p)
    top = df.y_true.value_counts().head(25).index
    df = df[df.y_true.isin(top) & df.y_pred.isin(top)]
    cm = pd.crosstab(df.y_true, df.y_pred)
    plt.figure(figsize=(12, 10))
    sns.heatmap(cm, annot=True, fmt="d", cmap="Blues")
    plt.title("Confusion matrix (top-25 брендов)")
    plt.tight_layout()
    plt.savefig(FIG / "confusion_matrix.png", dpi=150)
    plt.close()


if __name__ == "__main__":
    fig_candidates_per_brand()
    fig_license_pie()
    fig_training_curves()
    fig_spark_local_vs_cluster()
    fig_confusion_matrix()
    print(f"готово: {FIG}")
