# brand-monitoring — пакет для сдачи

Проект: распознавание брендов по фотографиям на открытых данных.
Автоматизация машинного обучения · Итоговый проект по автоматизации ML-пайплайна
на больших данных. Декабрь 2026. Автор: Калинина Виктория.

- Яндекс Диск (папка «Проект_ИМО»): https://disk.yandex.ru/d/PNFBovFv_u_g5Q
- DataSphere: https://datasphere.yandex.cloud/communities/bt1t9eoomes31pn7ntr8/projects/bt1duubncebofrd82mab
- GitHub: https://github.com/vikalinet/open_brands_bigdata

## Что в архивах

### `brand_monitoring_dataset_v2.tar.gz` (~500 МБ)

```
curated/
  images/              2118 WebP — уличный слой, партиции industry/brand
  off_images/          1293 JPEG — полка (Open Food Facts), партиции brand
  metadata.parquet/    метаданные партиционированные (industry=*)
  splits_v2_rel.parquet  ГЛАВНЫЙ манифест: 3415 строк, относительные пути
  splits.parquet       старая версия (только улица, 2122 строки)
```

Датасет слоя curated: улица (Wikimedia Commons) + полка (Open Food Facts).
**124 бренда**, 3 415 записей (уникальных файлов 3 411: 2 118 WebP + 1 293 JPEG;
4 лишние записи — 3 повтора Frisco и пара Makro/MAKRO с совпавшим регистром).
В train 119 брендов → 119 классов модели; тест 516 записей, после фильтра
`label_map` оценено 512, в тесте встречаются 88 классов из 119.
Сплиты: train 2394 / val 505 / test 516.

**Используйте `splits_v2_rel.parquet`**, а не `splits_v2.parquet`:
в нём пути относительные (`images/<industry>/<brand>/<name>.webp`,
`off_images/<brand>/<code>.jpg`), все пути разрешаются в существующие файлы
(3 411 уникальных файлов на 3 415 записей).
Исходный `splits_v2.parquet` ссылался на абсолютные пути VPS
(`/root/bm/...`) и вне сервера не работал.

Поля манифеста: `file`, `brand`, `industry`, `license`, `commercial_ok`,
`author`, `source_url`, `phash_cluster`, `width`, `height`, `split`, `code`.

**Лицензии:** CC BY-SA 2565 (75,1%), PD 458 (13,4%), CC BY 238 (7,0%),
CC0 154 (4,5%). Коммерчески пригодны 850 фото (`commercial_ok=true`).

### `brand_monitoring_artifacts.tar.gz` (~50 МБ)

```
models/
  checkpoint_efficientnet_b0_119cls.pt  финальная модель, 119 классов
  checkpoint_pretrain.pt                pretrain-стадия (product/logo)
  classes_119.json                      порядок классов для softmax
metrics/       cls_finetune_v2_off.json, histories.json, dataset_stats.csv,
               pipeline_funnel.json, summary_results.json и др.
figures/       20 PNG: структура каталога, архитектура, воронка, кривые,
               confusion matrix, лицензии, примеры предсказаний
notebooks/executed/ (01, 02, 04 — исполненные копии с выводами)
dag/pipeline_dag.png (DAG-схема пайплайна)
README.md, report.md / report.docx (в папке Яндекс Диска —
«Калинина Виктория — Итоговый проект по автоматизации ML-пайплайна на больших данных.docx»), presentation.pptx,
screenshots/ (3 скриншота: остановка DataSphere, структура бакета, каталог)
```

## Как воспроизвести

```bash
pip install -r requirements.txt

# 1. ETL из исходных дампов (17,6 ГиБ + 12,93 ГБ, скачиваются отдельно)
python etl/01_parse_commons_dump.py                    # 151 млн строк -> 1,93 млн кандидатов, ~64 мин
python etl/02_filter_candidates.py
python etl/03_download_candidates.py
python etl/04_ocr_gate.py
python etl/06_openfoodfacts.py --any-country --workers 8
python etl/05_build_parquet.py

# 2. Сплиты и обучение финальной модели (119 классов)
python tools/brands/build_splits_v2.py
python training/train_cls.py --stage pretrain --epochs 5
python training/train_cls.py --stage finetune --epochs 12 \
    --manifest data/curated/splits_v2_rel.parquet

# 3. Метрики и графики
python training/clip_baseline.py --manifest data/curated/splits_v2_rel.parquet
python tools/brands/build_histories.py
python tools/cloud/reeval.py
python analysis/dashboards.py
python tools/cloud/make_examples_cls.py
```

## Результаты (test)

| Конфигурация | Классов | top-1 | top-5 | macro-F1 |
|---|---|---|---|---|
| CLIP ViT-B-32 zero-shot | 85 | 0,4707 | 0,6406 | — |
| EfficientNet-B0, только улица | 113 | 0,5080 | 0,6656 | 0,3059 |
| EfficientNet-B0, улица + OFF | 119 | 0,5156 | 0,6680 | 0,4041 |
| то же, 38 верифицированных брендов (30 чистых уличных + 8 продуктовых) | 38 | 0,5973 | 0,7651 | 0,3128 |

## Ограничения

- Кластер Yandex Data Processing не использовался: ETL, OCR и обучение
  выполнены на одном узле (VPS Beget, 4 vCPU, Spark `local[*]`).
  Основные по времени стадии (gzip, API, OCR) не распараллеливаются
  средствами Spark — выбрана экономия ресурсов. Облачные артефакты
  выгружены в бакет `bm-kalinina-artifacts` (~640 МБ).
- Детекция объектов (YOLO) и синтетические композиты в объём не вошли.
- Метки уличного слоя частично шумные: 30 чистых / 17 смешанных /
  17 шумных классов из 64; разметка в `config/brand_quality.json`.

## Код

https://github.com/vikalinet/open_brands_bigdata
