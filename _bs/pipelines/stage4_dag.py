"""Этап 4: визуализация DAG пайплайна.

Элемент ETL «представление DAG»: два уровня.

1. **Схема пайплайна** - ручной DOT-граф, описывающий зависимости между
   этапами и источниками. Отрисовывается через ``matplotlib`` (без graphviz).

2. **Физический план Spark** - ``df.explain(True)`` показывает DAG исполнения
   для конкретного DataFrame: shuffle, join, partition pruning, pushdown.
"""

from __future__ import annotations

from pathlib import Path

from pyspark.sql import DataFrame, SparkSession


def _build_dot() -> str:
    """DOT-диаграмма структуры пайплайна."""
    return (
        "digraph etl {\n"
        "  rankdir=LR;\n"
        '  node [shape=box, style=filled, fontname="DejaVu Sans"];\n'
        "  subgraph cluster_raw {\n"
        '    label="Raw sources";\n'
        '    style=dashed;\n'
        '    xml [label="XML\\n8503 файлов", fillcolor="#e0f0ff"];\n'
        '    json [label="JSON\\n18 файлов", fillcolor="#e0ffe0"];\n'
        '    yaml [label="YAML\\n3 файлов", fillcolor="#ffe0e0"];\n'
        "  }\n"
        "  subgraph cluster_transform {\n"
        '    label="Transform";\n'
        '    style=dashed;\n'
        '    xml_to_parquet [label="XML→Parquet\\n+ сжатие\\n+ партиции", fillcolor="#fff5e0"];\n'
        '    json_to_parquet [label="JSON→Parquet\\n+ партиции", fillcolor="#fff5e0"];\n'
        '    facts_to_df [label="YAML→JSONL\\n→ DataFrame", fillcolor="#fff5e0"];\n'
        '    train [label="Обучение модели\\nRandomForest (MLlib)", fillcolor="#f0e0ff"];\n'
        "  }\n"
        "  subgraph cluster_load {\n"
        '    label="Load";\n'
        '    style=dashed;\n'
        '    metrics_store [label="Метрики\\nlong format", fillcolor="#e0ffe0"];\n'
        '    load_ch [label="ClickHouse\\nMergeTree", fillcolor="#ffe0f0"];\n'
        '    upload [label="Object Storage\\nS3-compatible", fillcolor="#ffe0f0"];\n'
        "  }\n"
        "  xml -> xml_to_parquet;\n"
        "  json -> json_to_parquet;\n"
        "  yaml -> facts_to_df;\n"
        "  xml_to_parquet -> metrics_store;\n"
        "  json_to_parquet -> metrics_store;\n"
        "  facts_to_df -> metrics_store;\n"
        "  json_to_parquet -> train;\n"
        "  metrics_store -> load_ch;\n"
        "  metrics_store -> upload;\n"
        "}\n"
    )


def _render_dot(dot: str, out: Path) -> None:
    """Отрисовка DOT-диаграммы через matplotlib (без graphviz)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(14, 7))
    ax.set_xlim(0, 14)
    ax.set_ylim(0, 7)
    ax.axis("off")

    nodes = {
        "xml": (1, 3.5),
        "json": (1, 2.0),
        "yaml": (1, 0.5),
        "xml_to_parquet": (4, 3.5),
        "json_to_parquet": (4, 2.0),
        "facts_to_df": (4, 0.5),
        "metrics_store": (7.5, 2.5),
        "load_ch": (11, 3.5),
        "upload": (11, 1.0),
        "train": (8.0, 5.3),
    }
    edges = [
        ("xml", "xml_to_parquet"),
        ("json", "json_to_parquet"),
        ("yaml", "facts_to_df"),
        ("xml_to_parquet", "metrics_store"),
        ("json_to_parquet", "metrics_store"),
        ("facts_to_df", "metrics_store"),
        ("metrics_store", "load_ch"),
        ("metrics_store", "upload"),
        ("json_to_parquet", "train"),
    ]

    labels = {
        "xml": "XML\n8503 файлов",
        "json": "JSON\n18 файлов",
        "yaml": "YAML\n3 файлов",
        "xml_to_parquet": "XML→Parquet\nСжатие\nПартиции",
        "json_to_parquet": "JSON→Parquet\nПартиции",
        "facts_to_df": "YAML→JSONL\n→ DataFrame",
        "metrics_store": "Витрина метрик\n(long format)",
        "load_ch": "ClickHouse\nMergeTree",
        "upload": "Object Storage\nS3-compatible",
        "train": "Обучение модели\nRandomForest (MLlib)",
    }

    for key, (x, y) in nodes.items():
        ax.add_patch(
            matplotlib.patches.FancyBboxPatch(
                (x - 1, y - 0.4), 2, 0.8,
                boxstyle="round,pad=0.1",
                facecolor="#e0f0ff",
                edgecolor="#333",
                linewidth=1.5,
            )
        )
        ax.text(x, y, labels.get(key, key), ha="center", va="center",
                fontsize=8, family="monospace")

    for src, dst in edges:
        x1, y1 = nodes[src]
        x2, y2 = nodes[dst]
        ax.annotate(
            "", xy=(x2 - 1.1, y2), xytext=(x1 + 0.9, y1),
            arrowprops=dict(arrowstyle="->", color="#555", lw=1.5),
        )

    ax.set_title("DAG ETL-пайплайна (учебный проект)", fontsize=14, pad=20)
    fig.savefig(str(out), dpi=120, bbox_inches="tight")
    plt.close(fig)
    print(f"[dag] диаграмма сохранена: {out}")


def render_pipeline_dag(out: Path) -> None:
    dot = _build_dot()
    out.write_text(dot, encoding="utf-8")
    _render_dot(dot, out)


def print_plans(spark: SparkSession, frames: dict[str, DataFrame], plans_dir: Path) -> None:
    """Сохраняет физические планы Spark для каждого DataFrame в plans_dir.

    ``frames`` - словарь {метка: DataFrame}. Пустые пропускаются.
    Полный план (Parsed/Analyzed/Optimized/Physical) пишется в файл,
    в консоль выводится только сводка.
    """
    plans_dir = Path(plans_dir)
    plans_dir.mkdir(parents=True, exist_ok=True)

    for label, df in frames.items():
        # queryExecution().toString() даёт полный DAG; explain() возвращает None
        plan = df._jdf.queryExecution().toString()
        lines = ["\n" + "=" * 60, f"  Физический план: {label}", "=" * 60, plan, "=" * 60]
        text = "\n".join(lines)
        out = plans_dir / f"{label}.txt"
        out.write_text(text, encoding="utf-8")
        n_lines = len(plan.splitlines())
        print(f"  {label}: план {n_lines} строк -> {out.name}")
