"""Генерация графиков проекта в `reports/figures/`."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns
from matplotlib.patches import FancyBboxPatch
from PIL import Image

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
    # кривые из логов train_cls.py (собираются tools/brands/build_histories.py)
    p = Path("data/metrics/histories.json")

    if not p.exists():
        plt.close()
        return

    data = json.loads(p.read_text(encoding="utf-8"))
    series = {
        "pretrain": "pretrain (product/logo)",
        "finetune_off": "finetune: уличные + OFF",
        "finetune_street": "finetune: только уличные",
    }
    plotted = False

    for key, label in series.items():
        rows = data.get(key) or []

        if not rows:
            continue

        hist = pd.DataFrame(rows)
        plt.plot(hist["epoch"], hist["val_top1"], marker="o", label=label)
        plotted = True

    p = Path("data/metrics/clip_baseline.json")

    if p.exists():
        clip = json.loads(p.read_text())["top1"]
        plt.axhline(clip, ls="--", label=f"CLIP zero-shot top-1={clip:.2f}")
        plotted = True

    if not plotted:
        plt.close()
        return

    plt.xlabel("эпоха")
    plt.ylabel("top-1 на валидации")
    plt.legend()
    plt.title("Кривые обучения")
    plt.tight_layout()
    plt.savefig(FIG / "training_curves.png", dpi=150)
    plt.close()


def fig_spark_local_vs_cluster():
    p = Path("data/metrics/spark_times.json")

    if not p.exists():
        return

    times = json.loads(p.read_text())
    plt.figure(figsize=(5, 4))
    plt.bar(times.keys(), times.values(), color=["#c44e52", "#55a868"])
    plt.ylabel("секунды")
    plt.title("Spark: один узел vs кластер")
    plt.savefig(FIG / "spark_local_vs_cluster.png", dpi=150)
    plt.close()


def fig_confusion_matrix():
    """Матрица ошибок из метрик обучения.

    train_cls.py уже сохраняет confusion_matrix и labels в cls_finetune.json,
    поэтому отдельный predictions.csv не нужен: второй прогон модели только
    ради картинки тратит десятки минут.
    """
    p = Path("data/metrics/cls_finetune_v2_off.json")

    if not p.exists():
        p = Path("data/metrics/cls_finetune.json")

    if not p.exists():
        return

    data = json.loads(p.read_text(encoding="utf-8"))
    test = data.get("test") or {}
    cm = test.get("confusion_matrix") or data.get("confusion_matrix")
    labels = test.get("labels") or data.get("labels")

    if not cm or not labels:
        return

    df = pd.DataFrame(cm, index=labels, columns=labels)
    # 64 класса в один heatmap не читаются: оставляем 20 самых населённых
    top = df.sum(axis=1).sort_values(ascending=False).head(20).index
    df = df.loc[top, top]
    plt.figure(figsize=(12, 10))
    sns.heatmap(
        df, annot=True, fmt="d", cmap="Blues", cbar=False, annot_kws={"size": 7}
    )
    plt.title("Confusion matrix (20 самых населённых брендов, test)")
    plt.xlabel("предсказано")
    plt.ylabel("истинный бренд")
    plt.xticks(rotation=45, ha="right", fontsize=8)
    plt.yticks(fontsize=8)
    plt.tight_layout()
    plt.savefig(FIG / "confusion_matrix.png", dpi=150)
    plt.close()


def fig_catalog_countries():
    """Бренды каталога по странам — показывает охват открытых данных."""
    p = Path("config/brands_catalog.csv")

    if not p.exists():
        return

    df = pd.read_csv(p)
    top = df["country"].value_counts().head(15)
    plt.figure(figsize=(9, 5))
    sns.barplot(x=top.values, y=top.index, color="#4c72b0")
    plt.xlabel("брендов в каталоге")
    plt.ylabel("страна (ISO)")
    plt.title(f"Каталог брендов по странам (всего {len(df)})")
    plt.tight_layout()
    plt.savefig(FIG / "catalog_countries.png", dpi=150)
    plt.close()


def fig_catalog_industries():
    p = Path("config/brands_catalog.csv")

    if not p.exists():
        return

    df = pd.read_csv(p)
    counts = df["industry"].value_counts()
    plt.figure(figsize=(8, 6))
    plt.pie(
        counts.values, labels=counts.index, autopct="%1.0f%%", textprops={"fontsize": 9}
    )
    plt.title(f"Отрасли каталога ({len(df)} брендов)")
    plt.tight_layout()
    plt.savefig(FIG / "catalog_industries.png", dpi=150)
    plt.close()


def fig_image_sizes():
    """Распределение разрешения собранных фото (сжатие/качество).

    В манифесте width/height могут быть нулями (стадия 03 не запрашивала
    `size` в iiprop), поэтому реальные размеры читаются из самих WebP/JPEG:
    это и есть фактическое разрешение финального датасета.
    """
    candidates = [
        Path("data/curated/splits_v2_rel.parquet"),
        Path("data/curated/splits.parquet"),
    ]
    p = next((path for path in candidates if path.exists()), None)

    if p is None:
        return

    df = pd.read_parquet(p)

    if df.empty:
        return

    dims = []

    for row in df.itertuples():
        raw = Path(str(row.file))

        if raw.is_absolute():
            img_path = raw
        else:
            img_path = Path("data/curated") / raw

            if not img_path.exists():
                img_path = (
                    Path("data/curated/images")
                    / row.industry
                    / row.brand
                    / (raw.stem + ".webp")
                )

        try:
            with Image.open(img_path) as im:
                dims.append((im.width, im.height, row.split))
        except Exception:
            continue

    if not dims:
        return

    dim_df = pd.DataFrame(dims, columns=["width", "height", "split"])
    plt.figure(figsize=(7.5, 5.2))
    ax = sns.scatterplot(
        data=dim_df,
        x="width",
        y="height",
        hue="split",
        alpha=0.55,
        s=16,
    )
    ax.set_xscale("log")
    ax.set_yscale("log")
    plt.title(f"Разрешения фото curated-датасета ({len(dim_df)} шт., log-шкала)")
    plt.xlabel("ширина, px")
    plt.ylabel("высота, px")
    plt.tight_layout()
    plt.savefig(FIG / "image_sizes.png", dpi=150)
    plt.close()


def fig_brands_curated():
    """Сколько фото на бренд после OCR-гейта — против дисбаланса классов."""
    p = Path("data/curated/splits.parquet")

    if not p.exists():
        return

    df = pd.read_parquet(p)

    if df.empty or "brand" not in df.columns:
        return

    counts = df["brand"].value_counts().head(30)
    plt.figure(figsize=(10, 8))
    sns.barplot(x=counts.values, y=counts.index, color="#55a868")
    plt.xlabel("фото")
    plt.ylabel("бренд")
    plt.title("Curated-датасет: фото на бренд (топ-30)")
    plt.tight_layout()
    plt.savefig(FIG / "brands_curated.png", dpi=150)
    plt.close()


def fig_etl_funnel():
    """Воронка ETL: сколько строк/файлов остаётся на каждом этапе."""
    p = Path("data/metrics/pipeline_funnel.json")

    if not p.exists():
        return

    steps = json.loads(p.read_text(encoding="utf-8"))
    # ключи JSON — английские; для подписей графика переводим в русский текст
    labels = {
        "commons_dump_rows": "дамп Commons (кортежей)",
        "candidates_by_filename": "кандидатов по имени файла",
        "after_brand_canonicalization": "после канонизации бренда",
        "downloaded_photos": "скачано фото (3 волны)",
        "passed_ocr_gate": "прошло OCR-гейт",
        "openfoodfacts_products": "products Open Food Facts",
        "final_dataset_rows": "в финальном датасете",
    }
    keys = list(steps)
    names = [labels.get(k, k) for k in keys]
    values = [steps[k] for k in keys]
    plt.figure(figsize=(9, 5))
    plt.barh(names[::-1], values[::-1], color="#c44e52")
    plt.xscale("log")
    plt.xlabel("строк/файлов (лог. шкала)")
    plt.title("Воронка обработки данных")

    for i, v in enumerate(values[::-1]):
        plt.text(v, i, f" {v:,}", va="center", fontsize=9)

    plt.tight_layout()
    plt.savefig(FIG / "etl_funnel.png", dpi=150)
    plt.close()


def fig_license_by_industry():
    p = Path("data/curated/splits_v2.parquet")

    if not p.exists():
        p = Path("data/curated/splits.parquet")

    if not p.exists():
        return

    df = pd.read_parquet(p)

    if df.empty or not {"license", "industry"} <= set(df.columns):
        return

    ct = pd.crosstab(df["industry"], df["license"])

    if ct.empty:
        return

    ct.plot(kind="barh", stacked=True, figsize=(9, 6), colormap="tab10")
    plt.xlabel("фото")
    plt.title("Лицензии по отраслям")
    plt.tight_layout()
    plt.savefig(FIG / "license_by_industry.png", dpi=150)
    plt.close()


def fig_experiments_comparison():
    """Сравнение всех прогонов классификатора по top-1 на тесте."""
    p = Path("data/metrics/summary_results.json")

    if not p.exists():
        return

    data = json.loads(p.read_text(encoding="utf-8"))
    # clean-подмножество считается на другом (меньшем) тесте — в общее
    rows = [
        (e["name"], float(e["top1"]), int(e.get("classes", 0)))
        for e in data["experiments"]
        if "clean" not in e["name"]
    ]
    rows.sort(key=lambda r: r[1])
    names = [f"{n} ({c} кл.)" for n, _, c in rows]
    values = [v for _, v, _ in rows]
    plt.figure(figsize=(10, 5))
    bars = plt.barh(names, values, color="#4c72b0")
    plt.xlim(0, 1.0)
    plt.xlabel("top-1 на тестовой выборке")
    plt.title("Сравнение экспериментов классификатора")

    for bar, value in zip(bars, values):
        plt.text(
            value + 0.01,
            bar.get_y() + bar.get_height() / 2,
            f"{value:.3f}",
            va="center",
            fontsize=9,
        )

    plt.tight_layout()
    plt.savefig(FIG / "experiments_comparison.png", dpi=150)
    plt.close()


def fig_architecture():
    """Схема архитектуры пайплайна обработки данных."""
    fig, ax = plt.subplots(figsize=(14, 7.5))
    ax.set_xlim(0, 124)
    ax.set_ylim(0, 64)
    ax.axis("off")

    def box(x, y, w, h, text, color="#eef2f7", fs=8):
        patch = FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.25,rounding_size=1.2",
            linewidth=1.2,
            edgecolor="#4c566a",
            facecolor=color,
        )
        ax.add_patch(patch)
        ax.text(
            x + w / 2,
            y + h / 2,
            text,
            ha="center",
            va="center",
            fontsize=fs,
        )

    def arrow(x1, y1, x2, y2, style="->"):
        ax.annotate(
            "",
            xy=(x2, y2),
            xytext=(x1, y1),
            arrowprops=dict(arrowstyle=style, color="#4c566a", lw=1.4),
        )

    top_y, top_h = 49, 10
    src = "#fdf0d5"
    etl = "#dceaf7"
    cur = "#d8f3dc"
    ml = "#f3e8ff"
    out = "#ffe5e5"

    box(2, top_y, 14, top_h, "Commons SQL-дамп\n17,6 ГиБ\n151 млн строк", src)
    box(19, top_y, 15, top_h, "01 Парсинг\nAho-Corasick\n1,93 млн · 41 МБ", etl)
    box(37, top_y, 14, top_h, "02 Канонизация\npandas +\nAho-Corasick · 304 288", etl)
    box(54, top_y, 14, top_h, "03 Скачивание\nCommons API\n3 волны · 24 569", etl)
    box(
        71,
        top_y,
        15,
        top_h,
        "04 OCR-гейт\nRapidOCR + pHash\n2 122 записи / 124 бренда",
        etl,
    )
    box(89, top_y, 15, top_h, "05 Консолидация\nParquet + ZSTD\nmetadata.parquet", cur)
    box(107, top_y, 15, top_h, "curated/\n3 415 записей\n124 бренда", cur)
    for x1, x2 in ((16, 19), (34, 37), (51, 54), (68, 71), (86, 89), (104, 107)):
        arrow(x1, top_y + top_h / 2, x2, top_y + top_h / 2)

    box(2, 29, 14, 10, "Open Food Facts\nJSONL\n12,93 ГБ · 4,95 млн", src)
    box(19, 29, 15, 10, "06 Spark OFF\n2 820 записей\nпартиции brand", etl)
    arrow(16, 34, 19, 34)
    arrow(34, 39, 89, 49)

    box(2, 8, 14, 10, "Логотипы\nWikidata P154\n110 файлов", src)
    box(20, 8, 15, 10, "pretrain\nproduct / logo\nEfficientNet-B0", ml)
    box(38, 8, 14, 10, "finetune\n119 классов\n224px", ml)
    box(55, 8, 14, 10, "CLIP\nViT-B-32\nzero-shot", ml)
    box(72, 8, 17, 10, "models/ + metrics/\nS3: bm-kalinina-\nartifacts", out)
    box(92, 8, 15, 10, "Отчёт,\nдашборды,\nпрезентация", out)
    arrow(16, 13, 20, 13)
    arrow(35, 13, 38, 13)
    arrow(52, 13, 55, 13)
    arrow(69, 13, 72, 13)
    arrow(89, 13, 92, 13)
    arrow(96.5, 49, 40, 18)
    ax.text(
        69,
        2.5,
        "Один узел вычислений (VPS, 4 vCPU), Spark local[*]",
        ha="center",
        fontsize=8,
        style="italic",
        color="#4a4a4a",
    )

    plt.tight_layout()
    plt.savefig(FIG / "architecture.png", dpi=150)
    plt.close()


def fig_pipeline_dag():
    """DAG пайплайна: стадии ETL, обучение, оценка и выгрузка артефактов."""
    fig, ax = plt.subplots(figsize=(10, 7.4))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 80)
    ax.axis("off")

    def box(x, y, w, h, text, color="#eef2f7", fs=9.5):
        patch = FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.25,rounding_size=0.9",
            linewidth=1.1,
            edgecolor="#4c566a",
            facecolor=color,
        )
        ax.add_patch(patch)
        ax.text(
            x + w / 2,
            y + h / 2,
            text,
            ha="center",
            va="center",
            fontsize=fs,
        )

    def arrow(x1, y1, x2, y2):
        ax.annotate(
            "",
            xy=(x2, y2),
            xytext=(x1, y1),
            arrowprops=dict(
                arrowstyle="->",
                color="#4c566a",
                lw=1.4,
                shrinkA=2,
                shrinkB=2,
            ),
        )

    def poly_arrow(points):
        xs = [pt[0] for pt in points]
        ys = [pt[1] for pt in points]
        ax.plot(xs[:-1], ys[:-1], color="#4c566a", lw=1.4)
        arrow(xs[-2], ys[-2], xs[-1], ys[-1])

    ax.text(
        50,
        77.5,
        "DAG пайплайна brand-monitoring",
        ha="center",
        fontsize=15,
        fontweight="bold",
    )
    ax.text(
        50,
        73.8,
        "Spark 4.0.1 local[*] · один узел (VPS, 4 vCPU) · "
        "01→02→03→04→05, 06→05 · splits → pretrain → finetune / CLIP → "
        "metrics → S3 → DataSphere",
        ha="center",
        fontsize=8.2,
        color="#555555",
    )

    src = "#fdf0d5"
    etl = "#dceaf7"
    cur = "#d8f3dc"
    ml = "#f3e8ff"
    out = "#ffe5e5"

    # Ряд 1: уличный слой Commons
    box(1, 58, 16, 12, "Commons SQL-дамп\n17,6 ГиБ\n151 024 555 строк", src, 9)
    box(
        19,
        58,
        15,
        12,
        "01 Парсинг\nPython + PyArrow\nAho-Corasick\n1,93 млн → 41 МБ",
        etl,
        8.5,
    )
    box(
        36,
        58,
        17,
        12,
        "02 Канонизация\npandas + Aho\n304 288 · 223 бренда",
        etl,
        9,
    )
    box(55, 58, 16, 12, "03 Скачивание\nCommons API\n24 569 JPEG", etl, 9)
    box(
        73,
        58,
        26,
        12,
        "04 OCR-гейт + pHash\nRapidOCR · 2 122 записи\n2 118 WebP / 124 бренда",
        etl,
        9,
    )
    for x1, x2 in [(17, 19), (34, 36), (53, 55), (71, 73)]:
        arrow(x1, 64, x2, 64)

    # Ряд 2: Open Food Facts и консолидация
    box(1, 39, 16, 11, "Open Food Facts\n12,93 ГБ\n4,95 млн записей", src, 9)
    box(
        19,
        39,
        25,
        11,
        "06 OFF (Spark 4.0.1)\nrlike + when() без UDF\n2 820 записей",
        etl,
        9,
    )
    box(
        66,
        39,
        30,
        11,
        "05 Консолидация (Spark)\nParquet+ZSTD · partition industry/brand\n"
        "metadata.parquet + splits",
        etl,
        8.4,
    )
    arrow(17, 44.5, 19, 44.5)
    arrow(44, 44.5, 66, 44.5)
    arrow(86, 58, 81, 50)

    # Ряд 3: сплиты и ML-стадии
    box(1, 21, 19, 11, "CLIP ViT-B-32\nzero-shot · 85 классов\n512 фото", ml, 8.6)
    box(
        43,
        21,
        23,
        11,
        "splits_v2_rel.parquet\n3 415 записей · 124 бренда\n"
        "3 411 файлов (2 118 WebP +\n1 293 JPEG)",
        cur,
        8.0,
    )
    box(68, 21, 14, 11, "pretrain\nproduct/logo\n5 эпох", ml, 8.8)
    box(84, 21, 15, 11, "finetune\n119 классов\n12 эпох", ml, 8.8)
    arrow(78, 39, 56, 32)
    arrow(43, 26.5, 20, 26.5)
    arrow(66, 26.5, 68, 26.5)
    arrow(82, 26.5, 84, 26.5)

    # Ряд 4: метрики, отчёт, S3/DataSphere
    box(
        43,
        3,
        17,
        11,
        "metrics/ + figures/\nhistories · confusion\npredictions · 20 PNG",
        out,
        8.2,
    )
    box(62, 3, 16, 11, "report.docx\npresentation.pptx\nдашборды", out, 8.4)
    box(
        80,
        3,
        19,
        11,
        "S3: bm-kalinina-artifacts\n→ DataSphere 01/02/04\nSpark · оценка",
        out,
        8.2,
    )
    arrow(19, 21, 45, 14)
    arrow(88, 21, 58, 14)
    arrow(60, 8.5, 62, 8.5)
    poly_arrow([(51.5, 3), (51.5, 1.0), (89.5, 1.0), (89.5, 3)])

    plt.tight_layout()
    Path("dag").mkdir(exist_ok=True)
    plt.savefig(Path("dag") / "pipeline_dag.png", dpi=150)
    plt.close()


FIGURES = [
    fig_architecture,
    fig_candidates_per_brand,
    fig_license_pie,
    fig_training_curves,
    fig_spark_local_vs_cluster,
    fig_confusion_matrix,
    fig_catalog_countries,
    fig_catalog_industries,
    fig_image_sizes,
    fig_brands_curated,
    fig_etl_funnel,
    fig_license_by_industry,
    fig_experiments_comparison,
    fig_pipeline_dag,
]


if __name__ == "__main__":
    done = 0

    for fn in FIGURES:
        try:
            fn()
            done += 1
        except Exception as exc:
            print(f"пропуск {fn.__name__}: {type(exc).__name__}: {exc}")

    made = sorted(p.name for p in FIG.glob("*.png"))
    print(f"готово {done} графиков, PNG в {FIG}: {len(made)} файлов")

    for name in made:
        print("  ", name)
