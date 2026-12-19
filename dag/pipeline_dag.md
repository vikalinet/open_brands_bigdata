# DAG пайплайна (критерий «представление DAG»)

Схема отражает **фактически выполненный** пайплайн проекта `brand-monitoring`.
Графическая версия: `pipeline_dag.png`.

![DAG пайплайна brand-monitoring](pipeline_dag.png)

## Диаграмма

```mermaid
flowchart TD
    A0[(SQL-дамп Commons\n17,6 ГиБ, 151 024 555 строк)] --> S01
    A1[(Open Food Facts JSONL\n12,93 ГБ, 4,95 млн записей)] --> S06
    A2[(Логотипы Wikidata P154\n110 файлов, strict)] --> PRE

    subgraph ETL[ETL: локально / VPS, Spark local[*]]
        S01[01_parse_commons_dump.py\nPython-поток + Aho-Corasick префильтр\n1 932 501 кандидат → 41 МБ Parquet+ZSTD] --> S02[02_filter_candidates.py\npandas + Aho-Corasick\n304 288 кандидатов, 223 бренда]
        S02 --> S03[03_download_candidates.py\nCommons API: лицензии + скачивание,\n3 волны → 24 569 JPEG]
        S03 --> S04[04_ocr_gate.py\nRapidOCR + pHash-кластеры\n2 122 записи / 124 бренда]
        S06[06_openfoodfacts.py\nSpark: страны + каталог, партиции brand\n2 820 записей] --> S05
        S04 --> S05[05_build_parquet.py\nParquet+ZSTD, partition industry/brand\nmetadata.parquet + splits.parquet]
    end

    S05 --> SPL[build_splits_v2.py\n3 415 записей / 124 бренда\nsplits_v2.parquet + splits_v2_rel.parquet]
    S06 --> SPL
    SPL --> PRE[pretrain: product/logo\nEfficientNet-B0 @224px]
    PRE --> FT[finetune: 119 классов\nEfficientNet-B0 @224px]
    SPL --> FT
    SPL --> CLIP[clip_baseline.py\nCLIP ViT-B-32 zero-shot]
    FT & CLIP --> MET[metrics/ + figures/]
    MET --> REP[report.md/.docx + presentation.pptx]
    S05 --> UP[upload_artifacts.py\n→ s3://bm-kalinina-artifacts]
    MET --> UP
    M[models/final/] --> UP
```

> Детекция (YOLOv8s), синтетические композиты и OpenLogo в объём работы не
> вошли и в DAG не показаны (см. `reports/report.md` §6.3).

## Стадии: входы/выходы

| ID | Стадия | Вход | Выход | Технология |
|---|---|---|---|---|
| 00 | probe OFF | `raw/openfoodfacts/*.jsonl.gz` | отчёт об инспекции | Python/RapidOCR |
| 01 | parse dump | `raw/commons_dump/*.sql.gz` | `staged/dump_parsed` (27 партиций `first_letter`, 1 932 501 кандидат) | Python-поток, pyarrow, Aho-Corasick |
| 02 | filter | `staged/dump_parsed` + `config/brands_catalog.csv` | `staged/candidates_meta` (304 288 кандидатов, 223 бренда) | Python/pandas, Aho-Corasick + regex |
| 03 | download | `staged/candidates_meta` | `raw/candidates/` + `staged/candidates_meta_enriched.parquet` | Commons API, ThreadPool |
| 04 | ocr gate | `raw/candidates/` + enriched-манифест | `curated/images/*.webp`, `curated/splits.parquet` | RapidOCR, pHash, ThreadPool |
| 05 | build | `curated/splits.parquet` | `curated/metadata.parquet` (партиции `industry/brand`) | Spark (+ pandas-fallback) |
| 06 | OFF | `raw/openfoodfacts/products.jsonl.gz` | `staged/off_meta`, `raw/openfoodfacts/<brand>/`, `staged/off_downloaded.parquet` | Spark window + ThreadPool |
| SPL | splits v2 | `curated/splits.parquet` + `staged/off_downloaded.parquet` | `curated/splits_v2.parquet` + `splits_v2_rel.parquet` | pandas |
| PRE | pretrain | `splits_v2_rel.parquet` + логотипы P154 | `models/final/checkpoint_pretrain.pt`, `metrics/cls_pretrain.json` | timm EfficientNet-B0, PyTorch |
| FT | finetune | `splits_v2_rel.parquet` + pretrain-чекпойнт | `models/final/checkpoint_efficientnet_b0_119cls.pt`, `metrics/cls_finetune_v2_off.json` | timm EfficientNet-B0, PyTorch |
| CLIP | baseline | `splits_v2_rel.parquet` | `metrics/clip_baseline.json` | open_clip ViT-B-32 |
| DASH | визуализации | `data/metrics/*` + splits | `reports/figures/*.png` | matplotlib / seaborn |
| UP | выгрузка в S3 | `curated/`, `staged/`, `models/`, `metrics/`, `reports/figures/` | бакет `bm-kalinina-artifacts` (3 750 файлов, 640,05 МБ) | boto3 |

## Оркестрация

- Стадии 01→02 запускаются фоновым раннером `tools/brands/run_street_pipeline.py`
  (ждёт окончания загрузки дампа Commons, пишет логи в `data/`).
- Стадии 03–06, сплиты, обучение и метрики запускаются отдельными командами
  из `README.md` (§7) — вручную/скриптами на одном узле (VPS Beget, 4 vCPU,
  Spark `local[*]`); Managed Airflow не разворачивался.
- Ноутбуки DataSphere (`notebooks/01,02,04`) — демонстрационные: читают уже
  готовые артефакты из бакета и пересчитывают агрегаты/метрики; сам ETL они
  не заменяют.
