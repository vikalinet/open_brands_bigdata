# DAG пайплайна (критерий «представление DAG»)

## Диаграмма

```mermaid
flowchart TD
    A0[(SQL-дамп Commons\n~110M строк, raw/)] --> S01
    A1[(Open Food Facts\nJSONL, raw/)] --> S06
    A2[(OpenLogo, raw/)] --> S05b
    A3[(логотипы PD-textlogo\n+ фоны)] --> SYN

    subgraph ETL[ETL, Apache Spark]
    S01[01_parse_commons_dump\nSQL → Parquet ZSTD] --> S02[02_filter_candidates\nbroadcast-join каталога]
    S02 --> S03[03_download_candidates\nAPI лицензии strict + скачивание]
    S06[06_openfoodfacts\nфильтр стран/брендов] --> S04
    S03 --> S04[04_ocr_gate\nOCR + YuNet + pHash-кластеры]
    S04 -- cache --> S05[05_build_parquet\nпартиции industry/brand]
    S05b[манифест публичного набора] --> S05
    end

    S05 --> CUR[(curated/\nmetadata + splits)]
    CUR --> T1[train_cls pretrain]
    CUR --> T2[train_cls finetune]
    CUR --> T3[clip_baseline]
    CUR --> PS[ocr_pseudo_bbox]
    SYN[make_synthetic\nbbox по построению] --> T4[train_det synthetic]
    PS --> T5[train_det finetune]

    T1 --> T2
    T2 & T3 & T5 --> EXP[export_artifacts\n→ s3://.../models/ + metrics/]
    EXP --> DASH[analysis/dashboards.py\n→ reports/figures/]
    DASH --> REP[отчёт + презентация]
```

## Стадии: входы/выходы

| ID | Стадия | Вход | Выход | Технология |
|---|---|---|---|---|
| 01 | parse dump | raw/commons_dump/*.sql.gz | staged/dump_parsed | Spark (партиции по first_letter) |
| 02 | filter | staged/dump_parsed + каталог | staged/candidates_meta | Spark broadcast-join |
| 03 | download | staged/candidates_meta | raw/candidates + staged/enriched | Commons API, ThreadPool |
| 04 | ocr gate | raw/candidates | curated/images + splits | RapidOCR, YuNet, pHash |
| 05 | build | staged/* | curated/metadata.parquet | Spark, партиции industry/brand |
| 06 | OFF | raw/openfoodfacts/products.jsonl.gz | staged/off_meta + raw/openfoodfacts | Spark window + ThreadPool |
| SYN | synthesis | raw/logo_assets | synthetic/shards + meta | OpenCV/Pillow |
| PS | pseudo bbox | curated/images | synthetic/pseudo_bbox | RapidOCR |
| T1–T5 | training | curated + synthetic | models/ + metrics | PyTorch/timm, YOLOv8, CLIP |
| EXP | export | models, metrics | s3 models/ metrics/ | boto3 |

## Автоматизация

- код стадий вызывается по порядку из одного ноутбука DataSphere (сквозной
  прогон) — минимальный вариант, DAG задан кодом и таблицей выше;
- опционально: Yandex Managed Airflow — каждая стадия становится задачей
  (`SparkSubmitOperator` для 01/02/05/06, `PythonOperator` для остальных),
  DAG-файл повторяет схему один-в-один.
