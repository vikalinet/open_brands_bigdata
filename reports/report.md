# Распознавание брендов по фотографиям на открытых данных

**Автоматизация машинного обучения · Итоговый проект по автоматизации ML-пайплайна на больших данных · Калинина Виктория · декабрь 2026**

> Все числа в отчёте — замеры, а не оценки. Там, где требование не выполнено,
> это сказано прямо и объяснена причина.

---

## 1. Описание проекта

### 1.1. Бизнес-задача

Бренд-мониторинг — систематическое наблюдение за присутствием брендов в
визуальном поле: на улицах, вывесках, в транспорте и на продуктовых полках.
Сегодня такую работу вручную делают мерчандайзеры и полевые агенты; на
масштабе города это дорого и нерегулярно.

Проект решает задачу **классификации бренда по фотографии** в двух доменах:

- **street** — уличные фото: вывески, фасады, рекламные щиты;
- **product** — packshots: упаковки продуктов на полке.

Отдельная ценность — **второй домен**: модель, обученная только на вывесках,
не переносится на упаковки, и наоборот. Проверка переноса между доменами —
одна из содержательных частей работы.

Целевые пользователи: отделы маркетинга FMCG-производителей, ритейл-сети,
исследовательские агентства. Ключевое ограничение — легальность: датасет
собирается только из открытых источников с явными лицензиями.

### 1.2. Данные и их характеристики

| Слой | Тип | Объём | Как получен |
|---|---|---|---|
| Метаданные Commons | SQL-дамп `image`, gzip | **17,6 ГиБ (18 921 390 341 байт), 151 024 555 строк** | dumps.wikimedia.org |
| Продукты Open Food Facts | JSONL, gzip | **12,93 ГБ, 4,95 млн записей** | world.openfoodfacts.org |
| Кандидаты после фильтра | JPEG | 24 569 файлов | Commons API (3 волны) |
| Прошли OCR-гейт | JPEG→WebP | 2 122 записи (2 118 уникальных WebP), 124 бренда | RapidOCR + whitelist брендов |
| Packshots OFF | JPEG | 2 820 файлов, 199 брендов | Spark-фильтрация дампа + скачивание |
| **Итоговый датасет** | JPEG + WebP + Parquet | **3 415 записей (3 411 уникальных файлов), 124 бренда** | объединение слоёв |

Сплиты: train 2 394 / val 505 / test 516. Разбиение — по кластерам pHash для
уличного слоя (защита от утечки: один объект в разных ракурсах не попадает
одновременно в train и test) и стратифицированно по бренду для packshots.

**Согласование чисел.** В curated — **124 бренда**; в train присутствуют
**119** — это классы модели (`classes_119.json`; 5 брендов есть только в
val/test). Тест — **516 записей**; `evaluate()` отбрасывает бренды, которых
нет в train-`label_map`, поэтому оценено **512 строк** (4 записи 3 брендов),
а реально в тесте встречаются **88 классов** из 119 (`n_classes_eval=88`).
По файлам: в `splits_v2_rel.parquet` 3 415 записей (2 122 уличных + 1 293 OFF),
уникальных файлов 3 411 (2 118 WebP + 1 293 JPEG) — 3 повторные записи Frisco
и пара `Makro.webp`/`MAKRO.webp` с совпавшим регистром имени на диске.
Локально в `data/curated` 3 538 файлов (включая устаревший `splits_v2.parquet`,
124 партиции `metadata.parquet` и 3 манифеста); в бакет выгружено 3 537
(устаревший `splits_v2.parquet` не загружается).

Каталог брендов: 459 записей в `config/brands_catalog.csv` с регексами,
алиасами и `deny_regex` (отсечение омонимов: `Game`, `Liberty`, `Albany`).

Качество меток: ручная проверка всех классов уличного слоя дала
**30 чистых / 17 смешанных / 17 шумных**. Шум — следствие того, что класс
изначально определялся по совпадению слова в имени файла с брендом: в наборе
оказались надгробия с фамилией Spier, станция метро Koo, указатели улиц
с суффиксом «-weg». Ручная разметка зафиксирована в `config/brand_quality.json`.
В отчёте поэтому приводятся две цифры: на всех классах и на чистых.

### 1.3. Обоснование big data и выбора фреймворка

Сырьё — **151 млн строк метаданных Commons** и **4,95 млн записей OFF**,
суммарно 31,8 ГБ в сжатом виде. Это не помещается в память одного процесса
(5 ГБ RAM на VPS), поэтому нужна обработка вне памяти — потоковая и
параллельная; отсюда Spark (в прогоне — `local[*]` на одном узле).

Задача не сводится к «прочитать таблицу»: нужна канонизация бренда по 900+
правилам без `crossJoin` (наивное произведение 151 млн × 459 = 6,9·10¹⁰ строк
невыполнимо). В `etl/06` Spark фильтрует 12,93 ГБ OFF JSONL через `rlike` и
канонизирует бренд каскадом `when()` с приоритетом длинных правил без UDF
(Catalyst не отключается); `etl/05` пишет curated в Parquet+ZSTD. На Commons
стадия `etl/02` для 1,93 млн кандидатов выполнена на pandas + Aho-Corasick:
один проход по именам быстрее, чем Spark-каскад из ~900 правил, который не
компилируется Janino. Это и есть обработка больших данных по объёму и
сложности, а не только по размеру.

**Масштабирование.** Обработка построена на потоковом чтении (01), параллельном
скачивании/OCR (03–04) и Spark DataFrame API (05–06, ноутбук 02);
`get_spark()` берёт `master` из `config/settings.yaml` — переход на YARN/K8s
не требует переписывания логики. Фактический прогон выполнен на одном узле
`local[*]` (4 vCPU) из экономии: узкие стадии (gzip, API, OCR) не
распараллеливаются Spark, а Spark-объём (12,93 ГБ OFF и 640 МБ curated)
уложился в минуты.

**Что важно понимать про объём:** в датасет попадает 3 415 изображений из
151 млн строк сырья. Big data здесь — стадия ETL, а не итоговая выборка.
Фильтрация и есть суть работы; downstream-обучение — small data.

### 1.4. Архитектура

```
Commons SQL-дамп (17,6 ГиБ)          OFF JSONL (12,93 ГБ)
        │                                   │
   01 parse (Python, поток)            06 Spark (4 потока)
        │ 151 024 555 строк                 │ 2 820 продуктов
   02 pandas+Aho-Corasick: канонизация     │
        │ 304 288 кандидатов                │
   03 Commons API: скачивание               │
        │ 24 569 JPEG                       │
   04 OCR-гейт (RapidOCR)                   │
        │ 2 122 фото                        │
        └──────────────┬────────────────────┘
                       │
            05 консолидация Parquet+ZSTD
                       │
              3 415 записей / 124 бренда
                       │
        ┌──────────────┴───────────────┐
   pretrain (product/logo)        finetune (бренды)
   EfficientNet-B0                EfficientNet-B0
        └──────────────┬───────────────┘
                       │
        CLIP ViT-B-32 zero-shot baseline
```

**Развёртывание:** все прогоны — один узел (VPS, 4 vCPU, 5,8 ГБ RAM),
Spark в режиме `local[*]`. Кластер Yandex Data Processing не
использовался: по условиям критерия достаточно одного узла, а основные
по времени стадии (gzip, API, OCR) не распараллеливаются Spark — выбрана
экономия ресурсов (подробнее в §6.3).

![Рис. 1. Архитектура пайплайна обработки данных (один узел, Spark local[*])](figures/architecture.png)

### 1.5. Визуализации

Графики генерируются `analysis/dashboards.py` (14 функций: 13 графиков в
`reports/figures/` и DAG-схема `dag/pipeline_dag.png`) и
`tools/cloud/make_examples_cls.py`; всего в `reports/figures/` 20 PNG
(включая схему архитектуры и структуру каталога из §1.6). Ключевые:

| Файл | Что показывает |
|---|---|
| `etl_funnel.png` | воронка 151 млн → 3 415, логарифмическая шкала |
| `experiments_comparison.png` | сравнение 5 конфигураций по top-1 |
| `training_curves.png` | val top-1 по эпохам: pretrain, +OFF, только уличные, CLIP |
| `confusion_matrix.png` | 20 самых населённых брендов, test |
| `license_pie.png` | состав лицензий: 75,1% CC BY-SA, 13,4% PD |
| `candidates_per_brand.png` | кандидаты до OCR-гейта |
| `image_sizes.png` | разрешения после ETL |

![Рис. 2. Воронка ETL: от 151 024 555 строк Commons до 3 415 фото](figures/etl_funnel.png)

![Рис. 3. Распределение curated-датасета по брендам](figures/brands_curated.png)

### 1.6. Структура проекта, код и README

Код проекта — в репозитории GitHub:
https://github.com/vikalinet/open_brands_bigdata (ветка `main`); структура
каталогов — на Рис. 4. Назначение ключевых каталогов:

| Каталог / файл | Назначение |
|---|---|
| `etl/` | стадии 00–06: парсинг Commons, канонизация, скачивание, OCR-гейт, Spark-консолидация, OFF; `common.py`, `spark_session.py` |
| `training/` | `train_cls.py` (pretrain/finetune), `clip_baseline.py`, `export_artifacts.py` |
| `synthesis/` | `fetch_logo_assets.py` — логотипы Wikidata P154 |
| `analysis/` | `dashboards.py` — 13 графиков и дашбордов + DAG-схема `dag/pipeline_dag.png` |
| `tools/brands/`, `tools/cloud/` | сборка каталога, сплитов, историй и отчёта (`md_to_docx.py`, `make_presentation.py`); выгрузка в S3 (`upload_artifacts.py`), `reeval.py`, `make_examples_cls.py`, генератор ноутбуков |
| `notebooks/` | 4 ноутбука DataSphere: 01 — хранение в S3, 02 — Spark-обработка, 03 — GPU-демо (опционально), 04 — оценка и сравнение; исполненные копии с выводами 01/02/04 — `notebooks/executed/` |
| `config/`, `dag/`, `docs/` | `settings.yaml`, каталог брендов, `brand_quality.json`; DAG стадий; обзор открытых источников и лицензий |
| `reports/` | `report.md/.docx`, `presentation.pptx`, `README_ARCHIVE.md`, `figures/` (20 PNG), `screenshots/` (скриншоты облака) |
| `data/`, `models/final/`, `dist/` | локальные зоны `raw → staged → curated` + `metrics/`; финальные чекпойнты; архивы датасета и артефактов |

![Рис. 4. Структура каталога проекта (репозиторий, данные, артефакты)](figures/project_structure.png)

**README и инструкция воспроизведения.** `README.md` (разделы 7–8) содержит
окружение, полный цикл команд ETL → сплиты → обучение → метрики и структуру
репозитория; файл входит в репозиторий GitHub, архив
`brand_monitoring_artifacts.tar.gz` и папку проекта на Яндекс Диске.
**Итоговые визуализации и дашборды** — `analysis/dashboards.py` (14 функций) и
`tools/cloud/make_examples_cls.py`; 20 PNG в `reports/figures/`, ключевые
включены в отчёт и README.

---

## 2. Хранение данных

### 2.1. Выбор системы

Выбрано **объектное хранилище Yandex Object Storage** (S3-совместимое):
создан бакет `bm-kalinina-artifacts` в каталоге `kalinina-victoria`
(**3 750 файлов, 640,05 МБ**). Локальные зоны `data/raw → staged → curated`
используются как рабочая копия слоёв.

Обоснование:

- в датасете доминируют **бинарные объекты** (изображения), а не строки:
  объектное хранилище с HTTP-доступом читается моделью и ноутбуками
  напрямую, без СУБД и сериализации;
- **ClickHouse и PostgreSQL не используются:** ClickHouse оптимизирован под
  аналитические агрегаты по строкам, а у нас потоковая запись Parquet и
  JOIN с каталогом из 459 брендов — Spark справляется с этим напрямую;
- стоимость: Object Storage 2,376 ₽/ГБ/мес; 640 МБ укладываются в бесплатный
  1 ГБ → **0 ₽/мес** (для сравнения, хранилище DataSphere — 12,9 ₽/ГБ/мес);
- интеграция: DataSphere и Data Processing подключают бакет как `s3a://`
  без промежуточных выгрузок; DataSphere — вычислительный сервис, артефакты
  хранятся в Object Storage;
- бакет настроен приватно (доступ по ключам сервисного аккаунта), класс
  хранения Standard, версионирование отключено.

### 2.2. Стратегия оптимизации хранения

**Медальонная архитектура** трёх зон:

- `raw/` — исходные дампы, кандидаты, скачанные фото (перезаписываемо);
- `staged/` — распарсенные и отфильтрованные метаданные в Parquet;
- `curated/` — финальный датасет: изображения + `metadata.parquet`.

Приёмы:

1. **Parquet + ZSTD.** Сырой SQL-дамп 17,6 ГиБ (151 024 555 строк) после
   потокового Aho-Corasick-префильтра по каталогу брендов сжимается в
   41 МБ Parquet+ZSTD (1 932 501 строка-кандидат, 27 партиций
   `first_letter`). Колоночное хранение читает только нужные поля.
2. **Партиционирование** дважды: `first_letter` на стадии 01 (27 партиций —
   обход лимита памяти при потоковом парсинге) и `industry/brand` в curated
   (17 отраслей / 124 бренда; запросы по отрасли читают одну папку).
3. **Борьба с small files:** батч по 500 тыс. отобранных строк перед записью
   Parquet — 1,93 млн кандидатов дают 31 файл на 27 партиций вместо сотен
   мелких файлов.
4. **Явная схема** (`StructType` в `off_schema()`): без неё Spark вытягивал
   бы вложенные `images` в сотни полей и читал 13 ГБ дважды.

**Фактическое размещение в бакете `bm-kalinina-artifacts`:**

| Префикс | Файлов | Размер |
|---|---:|---:|
| `curated/` (изображения, `metadata.parquet`, splits) | 3 537 | 533,36 МБ |
| `staged/` (dump_parsed, candidates_meta, off_meta, OCR-результаты) | 173 | 56,92 МБ |
| `models/final/` (чекпойнты 119 классов и pretrain, classes_119.json) | 3 | 33,27 МБ |
| `metrics/` (JSON/CSV экспериментов + `industry_stats` из ноутбука 02) | 17 | 0,35 МБ |
| `reports/figures/` (графики, схема, структура каталога) | 20 | 16,15 МБ |
| **Итого** | **3 750** | **640,05 МБ** |

Сырьё `raw/` (17,6 ГиБ Commons + 12,93 ГБ OFF + скачанные кандидаты) в бакет
не загружается: оно восстанавливается стадиями 01–06, а в облако выгружены
только производные слои (~640 МБ). Скриншот структуры
бакета — Рис. 15 (текущий объём 640,05 МБ = 610,40 МиБ; на скриншоте консоли
610,59 МиБ — до замены двух примеров предсказаний).

### 2.3. Схема ETL-пайплайна

Порядок стадий (полный DAG — `dag/pipeline_dag.md`, схема — Рис. 1):

| # | Стадия | Вход → выход | Время (замер) | Технология |
|---|---|---|---|---|
| 01 | Парсинг SQL-дампа + префильтр по каталогу | 17,6 ГиБ / 151 024 555 строк → 41 МБ Parquet, 1 932 501 кандидат | **64,2 мин** (39 183 строк/с) | Python-поток, PyArrow, Aho-Corasick |
| 02 | Канонизация бренда | 1,93 млн → 304 288 кандидатов, 223 бренда | 22 мин | Python/pandas, Aho-Corasick + regex |
| 03 | Скачивание | Commons API → 24 569 JPEG | 3 ч 25 мин (3 волны) | Commons API, curl, ThreadPool |
| 04 | OCR-гейт + pHash | 24 569 → 2 122 записи / 124 бренда | ~4 ч (VPS) | RapidOCR/onnxruntime, ImageHash, ProcessPool |
| 05 | Консолидация | `splits.parquet` → `metadata.parquet` + stats | 1 мин | Spark / pandas+pyarrow fallback |
| 06 | Open Food Facts | 12,93 ГБ JSONL → 2 820 записей | — (в общем прогоне) | Spark 4.0.1, ThreadPool |
| — | Сплиты v2 | `splits.parquet` + `off_downloaded` → `splits_v2_rel.parquet` | <1 мин | pandas |

**Используемые сервисы:**

| Сервис | Роль в пайплайне |
|---|---|
| Wikimedia Commons SQL-дамп (dumps.wikimedia.org) | исходные метаданные, стадия 01 |
| Wikimedia Commons API | лицензии, метаданные и скачивание фото, стадия 03 |
| Open Food Facts JSONL-дамп | продуктовый домен, стадия 06 |
| Apache Spark 4.0.1 (`local[*]`) | `metadata.parquet` (05), OFF JSONL (06: `rlike` + `when()`) |
| PyArrow + pyahocorasick + pandas | потоковый парсинг (01) и канонизация бренда (02) |
| RapidOCR (onnxruntime) + ImageHash | OCR-гейт и pHash-кластеры (04) |
| VPS Beget (4 vCPU, 5,8 ГБ RAM) | ETL, OCR, обучение и оценка |
| PyTorch + timm (EfficientNet-B0), open_clip (ViT-B-32) | pretrain/finetune и CLIP-baseline |
| Yandex Object Storage (`bm-kalinina-artifacts`) | хранение curated/staged/models/metrics/figures (3 750 файлов, 640,05 МБ) |
| Yandex DataSphere (`brand-monitoring`) | демонстрационные ноутбуки 01/02/04, читают артефакты из S3 |
| GitHub (`vikalinet/open_brands_bigdata`) | код, отчёт, презентация |

---

## 3. Обработка данных

Подраздел построен строго по пунктам критерия.

**Стратегия обработки.** Сырьё `raw/` проходит потоковый парсинг 01 и
Spark-фильтрацию OFF (06); результаты складываются в `staged/`. После
OCR-гейта (04) и консолидации (05) формируется `curated/` с Parquet+ZSTD и
WebP q85. Вычисления идут на одном узле VPS (Spark `local[*]`); в Object
Storage выгружаются только производные слои (640 МБ), сырьё остаётся
локально. Ниже — преобразования по шести пунктам критерия.

### 3.1. Изменение типа файлов

- **SQL → Parquet:** `etl/01_parse_commons_dump.py` читает gzip-поток
  (блок 4 МиБ), режет по границе кортежей, прогоняет имя файла через
  Aho-Corasick по алиасам каталога брендов (префильтр), извлекает
  `(img_name, img_size, img_width, img_height)` и пишет Parquet+ZSTD по
  буквам `first_letter`. Из 151 024 555 строк дампа в Parquet остаётся
  1 932 501 кандидат (41 МБ).
- **JPEG → WebP:** `etl/04_ocr_gate.py` конвертирует с quality 85 —
  уличные изображения занимают 479 МБ (2 118 уникальных WebP-файлов) вместо
  ~1,2 ГБ JPEG.
- **JSONL → Parquet:** `etl/06_openfoodfacts.py` строит `StructType` схемы
  и пишет `staged/off_meta`.

Фактические объёмы до/после (замер по диску):

| Что | До | После |
|---|---|---|
| Метаданные Commons | 17,6 ГиБ gzip (151 024 555 строк) | 41 МБ Parquet+ZSTD (1 932 501 кандидат, 31 файл) |
| Уличные изображения (curated) | ~1,2 ГБ JPEG | 479 МБ WebP q85 (2 118 WebP-файлов) |
| OFF-слой | 12,93 ГБ JSONL | 0,2 МБ `staged/off_meta` (2 820 записей, 112 файлов) |
| **Итого curated** | — | **509 МиБ (533,6 МБ), 3 538 файлов локально; 3 537 — в бакете** (без устаревшего `splits_v2.parquet`) |

### 3.2. Определение схемы

Явная схема задана в четырёх местах: `off_schema()` (PySpark `StructType`,
OFF), `pa.schema` в `etl/01_parse_commons_dump.py` и
`etl/02_filter_candidates.py`, Hive-партиционирование в
`etl/05_build_parquet.py`, а также параметры ETL в `config/settings.yaml`
(страны, лимиты на бренд, размер изображения, порог OCR,
`shuffle_partitions=64`).

Реальный `printSchema()` для `data/staged/off_meta` (PySpark 4.0.1):

```
root
 |-- code: string (nullable = true)
 |-- brands: string (nullable = true)
 |-- brands_tags: array (nullable = true)
 |    |-- element: string (containsNull = true)
 |-- countries: string (nullable = true)
 |-- countries_tags: array (nullable = true)
 |    |-- element: string (containsNull = true)
 |-- image_front_url: string (nullable = true)
 |-- image_small_url: string (nullable = true)
 |-- images: struct (nullable = true)
 |    |-- selected: struct (nullable = true)
 |    |    |-- front: map (nullable = true)
 |    |    |    |-- key: string
 |    |    |    |-- value: struct (valueContainsNull = true)
 |    |    |    |    |-- rev: string (nullable = true)
 |    |    |    |    |-- imgid: string (nullable = true)
 |    |-- uploaded: map (nullable = true)
 |    |    |-- key: string
 |    |    |-- value: struct (valueContainsNull = true)
 |    |    |    |-- uploader: string (nullable = true)
 |-- license: string (nullable = false)
 |-- commercial_ok: boolean (nullable = false)
 |-- domain: string (nullable = false)
```

Схема `data/staged/dump_parsed` (Parquet, schema-on-write на стадии 01):

```
root
 |-- img_name: string (nullable = true)
 |-- img_size: long (nullable = true)
 |-- img_width: integer (nullable = true)
 |-- img_height: integer (nullable = true)
```

Схема curated: `file, brand, license, commercial_ok, author, source_url,
width, height, status, industry, phash_cluster, split, code`.

### 3.3. Сжатие

| Объект | До | После | Метод |
|---|---|---|---|
| Метаданные Commons | 17,6 ГиБ (gzip, 151 млн строк) | 41 МБ (1,93 млн кандидатов) | префильтр + Parquet + ZSTD |
| Изображения | ~1,2 ГБ (JPEG) | 479 МБ (2 118 WebP) | WebP q=85 |
| OFF (источник) | 12,93 ГБ | 0,2 МБ (2 820 записей staged) | отбор + Parquet+ZSTD |

Фактические разрешения curated (3 415 фото, измерены по файлам): ширина
**85–1280 px** (медиана **1024**), высота **32–3376 px** (медиана **720**);
распределение по сплитам — Рис. 5.

![Рис. 5. Разрешения изображений curated-датасета после ETL (3 415 фото, лог-шкала)](figures/image_sizes.png)

### 3.4. Партиционирование

- `first_letter` (27 партиций): позволяет писать потоково, не держа 151 млн
  строк в RAM.
- `industry/brand` в curated: 17 отраслей / 124 партиции по брендам, ZSTD
  (124 файла `metadata.parquet/industry=*/brand=*/*.parquet`).
- **Small files:** батчи по 500 000 строк; при 151 млн строк без батчинга
  вышло бы ~300 мелких файлов на букву.

### 3.5. Кеширование

`.cache()` применён в `etl/05_build_parquet.py` (прочитанный DataFrame
сплитов кешируется и переиспользуется для записи партиционированного
`metadata.parquet` и агрегата статистики по лицензиям) и в
`etl/06_openfoodfacts.py` (отобранные записи OFF кешируются перед `count()`
и записью `staged/off_meta`). В `etl/06` каскад `rlike` + `when()` вместо
UDF сохраняет работу оптимизатора Catalyst. В `etl/02` Spark не используется:
канонизация идёт в pandas + Aho-Corasick за один проход по 1,93 млн имён.

### 3.6. DAG

Полная диаграмма зависимостей — `dag/pipeline_dag.md` (Mermaid) и графическая
схема на Рис. 6. Стадии 01–06 независимы по данным: 02 зависит от 01,
04 от 03, консолидация 05 — от 04 и 06; далее splits_v2 → pretrain → finetune /
CLIP → metrics/figures, а выгрузка артефактов в S3 → ноутбуки DataSphere
01/02/04. Managed Airflow не разворачивался: стадии запускались скриптами;
порядок 01→02 обеспечивает фоновый раннер `tools/brands/run_street_pipeline.py`
(дожидается окончания загрузки дампа, запускает стадии и пишет логи в
`data/etl01_parse_full.log`, `data/etl02_filter.log`). Артефакты читаются
ноутбуками DataSphere из S3 через `s3a://`/boto3 без пересчёта ETL.

![Рис. 6. DAG пайплайна brand-monitoring: стадии ETL, обучение, оценка и выгрузка артефактов](../dag/pipeline_dag.png)

---

## 4. Обучение модели

### 4.1. Пайплайн анализа и автоматизация

**Библиотеки:** PyTorch 2.15 (CPU), torchvision, timm (EfficientNet-B0),
open_clip_torch (CLIP ViT-B-32), pandas + pyarrow (манифесты и метрики),
matplotlib + seaborn (графики); ETL-часть — PySpark 4.0.1, boto3 (S3),
RapidOCR + ImageHash. Обучение — в venv на VPS (4 vCPU, 5,8 ГБ RAM, CPU).

**Подключение и создание сессий:**

- **Spark:** фабрика `get_spark()` (`etl/spark_session.py`) создаёт `SparkSession`
  по `config/settings.yaml`: `master=local[*]`, Parquet+ZSTD, AQE,
  `shuffle_partitions=64`; для S3 (`BM_STORAGE=s3`, `BM_SPARK_LOCAL_S3=1`) —
  пакеты `hadoop-aws` и `fs.s3a.*`; на Linux сохраняется `local[*]`, на Windows
  драйвер принудительно переводится на loopback/`local`.
- **Object Storage (ноутбук 04 в DataSphere):** `boto3.client("s3",
  endpoint_url="https://storage.yandexcloud.net", region_name="ru-central1",
  config=Config(signature_version="s3v4"))`; ключи — из секретов проекта
  (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`), бакет — `BM_BUCKET`
  (`bm-kalinina-artifacts`); ноутбук читает `metrics/*.json` и
  `curated/splits_v2_rel.parquet` из S3.
- **PyTorch:** `device = "cuda" if torch.cuda.is_available() else "cpu"` (прогон —
  CPU); AMP (`torch.amp.autocast` + `GradScaler`) включается только на CUDA;
  модель создаётся `timm.create_model("efficientnet_b0", pretrained=True,
  num_classes=...)`, чекпойнт грузится `torch.load(..., map_location=device)`.

**Пайплайн анализа (шаги и автоматизированные элементы):**

1. **Манифест → Dataset → DataLoader.** `train_cls.py --stage pretrain|finetune`
   (флаги `--manifest`, `--epochs`, `--min-class-size`); финальный манифест —
   `data/curated/splits_v2_rel.parquet` (3 415 фото); `BrandDataset` +
   `DataLoader(batch_size=12, num_workers=0)` с `WeightedRandomSampler`
   (вес объекта 1/частота класса) для long-tail.
2. **Аугментации.** train: `RandomResizedCrop(224, scale=(0.7, 1.0))`,
   `ColorJitter(0.2, 0.2, 0.2)`, `RandomRotation(10°)`,
   `RandomHorizontalFlip`; val/test: `Resize(255)` + `CenterCrop(224)`;
   нормализация ImageNet (`mean=[0.485, 0.456, 0.406]`,
   `std=[0.229, 0.224, 0.225]`).
3. **Две стадии.** `--stage pretrain` (2 класса `product`/`logo`, 5 эпох) →
   `--stage finetune` (119 брендов, 12 эпох): из
   `models/cls/checkpoint_pretrain.pt` загружаются все веса, кроме головы
   (`head.`, `classifier.`, `strict=False`); голова создаётся под 119 классов.
4. **Оптимизация.** `AdamW(lr=5e-4)`, `CosineAnnealingLR(T_max=epochs)`,
   `CrossEntropyLoss(label_smoothing=0.05)`.
5. **Логирование и оценка.** После каждой эпохи — `evaluate()` на val
   (top-1, top-5, macro-F1, confusion matrix) и строка истории в лог
   (`data/train_*.log`); `train_cls.py` сохраняет `checkpoint_{stage}.pt`,
   `classes.json` и `data/metrics/cls_{stage}.json` (`train_seconds`,
   `history`, `val`, `test`). Для финальной конфигурации
   `cls_finetune_v2_off.json` — результат переоценки (`n=512`,
   `n_classes_eval=88`, top-1/top-5/macro-F1 и confusion matrix), а история
   эпох и время обучения лежат в `histories.json` (ключ `finetune_off`),
   `summary_results.json` и логе `data/train_ft_v2.log`.
6. **Автоматизированные пост-шаги.** `tools/brands/build_histories.py` →
   `histories.json` (кривые обучения); `tools/cloud/reeval.py` — пересчёт
   метрик и `predictions.csv` без обучения; `training/clip_baseline.py` —
   zero-shot CLIP; `analysis/dashboards.py` — 14 графиков
   (13 в `reports/figures/` + DAG-схема `dag/pipeline_dag.png`);
   `tools/cloud/make_examples_cls.py` — примеры верных/ошибочных
   предсказаний; ноутбук 04 пересчитывает таблицу сравнения, confusion matrix
   и кривые из S3.

### 4.2. Архитектура модели

**EfficientNet-B0 (timm) @224×224** — CNN из блоков MBConv (depthwise separable
convolution + squeeze-and-excitation), инициализирована весами ImageNet; голова
заменяется под число классов. Чекпойнт финальной модели —
`models/final/checkpoint_efficientnet_b0_119cls.pt` (16,9 МБ), классы —
`models/final/classes_119.json`.

Двухстадийный transfer learning:

1. **pretrain — «что это за объект» (2 класса).** `product` — 2 820 packshots
   Open Food Facts, `logo` — 110 ассетов Wikidata P154; всего 2 930 примеров,
   2 491 train / 439 val (= test, 15%, `random_state=42`). 5 эпох; задача
   тривиальная и служит инициализацией: test top-1 **0,9954**, top-5 **1,0**,
   macro-F1 **0,9725**.
2. **finetune — бренд (119 классов).** `splits_v2_rel.parquet`: 3 415 записей
   (3 411 файлов), 2 394 train / 505 val / 516 test (сплиты по pHash-кластерам);
   веса из pretrain без головы; 124 бренда в curated → 119 классов в train;
   `WeightedRandomSampler` для long-tail (медиана 17 фото на класс). 12 эпох.

**CLIP ViT-B-32 zero-shot** — baseline без обучения: `open_clip` с весами
`openai`, промпт `a photo featuring the {brand} logo or brand sign`, косинусное
сходство нормированных эмбеддингов изображения и текста; `min_class_size=3`
(85 классов, 512 тестовых фото).

> **Выбор архитектуры.** В ходе работы сравнивались ConvNeXt-Tiny и
> EfficientNet-B0: ConvNeXt-Tiny в используемой версии timm давал одинаковый
> выход на шумовом тесте, поэтому выбрана EfficientNet-B0 (`arch:
> efficientnet_b0` в `config/settings.yaml`) — стабильное обучение и точность
> на шумных метках. Детекция (YOLOv8s) и синтетические композиты в объём
> работы не вошли.

### 4.3. Результаты обучения

| Эксперимент | классов | test | top-1 | top-5 | macro-F1 |
|---|---|---|---|---|---|
| Случайное угадывание (119 классов) | 119 | — | 0,0084 | 0,0420 | — |
| CLIP zero-shot | 85 | 512 | 0,4707 | 0,6406 | — |
| Только уличные, порог ≥3 | 64 | 300 | 0,5433 | 0,7233 | 0,3436 |
| Только уличные, все | 113 | 317 | 0,5080 | 0,6656 | 0,3059 |
| **Уличные + OFF** | **119** | **516** | **0,5156** | **0,6680** | **0,4041** |
| Уличные + OFF, 38 верифицированных брендов* | 38 | 149 | **0,5973** | 0,7651 | 0,3128 |

В столбце `test` — размер тестового сплита. Всего в curated **124 бренда**;
в train присутствуют **119** — это классы модели (`classes_119.json`). Тест
содержит **516** записей; `evaluate()` отбрасывает строки брендов, которых
нет в train-`label_map`, поэтому для финальной модели оценено **512 из 516**
строк (`cls_finetune_v2_off.json`: `n=512`, `n_classes_eval=88` — 88 классов
из 119 встречаются в тесте; для 113 классов — 311 из 317). *38 верифицированных
брендов = 30 чистых уличных классов + 8 продуктовых (OFF).

**Время обучения (VPS, CPU 4 vCPU, batch 12, 224px):** pretrain — **905,5 с**
(15,1 мин, 5 эпох), finetune — **2 384,0 с** (39,7 мин, 12 эпох); суммарно
~54,8 мин. AMP в коде включается только при наличии CUDA; обучение выполнено на
CPU.

**Работоспособность алгоритма.** На 119 классах top-1 0,5156 против 0,0084 у
случайного угадывания (≈61×), top-5 0,6680 против 0,0420 (≈16×), macro-F1
0,4041. Модель превосходит CLIP zero-shot (0,4707 top-1 / 0,6406 top-5), хотя
классов у неё больше (119 против 85). На 38 верифицированных брендах
(30 чистых уличных классов + 8 продуктовых; 149 тестовых фото) top-1
**0,5973**, top-5 **0,7651**, macro-F1 0,3128. Чекпойнт занимает 16,9 МБ
и работает на CPU; примеры верных/ошибочных предсказаний — Рис. 10–11
(финальная 119-классовая модель), confusion matrix — Рис. 9.

**Интерпретация качества.** Абсолютный top-1 0,5156 выглядит скромно из-за
119 классов, long-tail (у 48 брендов 1–2 фото) и шума меток (30 clean /
17 mixed / 17 noise из 64 уличных классов). При этом модель в ~61 раз лучше
случайного угадывания (0,0084), превосходит CLIP zero-shot (0,4707 на 85
классах) и на 38 верифицированных брендах достигает 0,5973 top-1 и 0,7651
top-5; для production-уровня нужны больше данных на класс, чистка меток и
детекция/кроп логотипа.

**Главный вывод — вклад второй доменной выборки.** При почти одинаковом
числе классов (113 против 119) добавление 1 293 packshots дало
**+0,8 п.п. top-1 и +9,8 п.п. macro-F1**. Рост macro-F1 означает, что
выиграли именно редкие классы: у 65 брендов появились дополнительные
примеры, и long-tail перестал «размывать» softmax.

**Вторая находка — невоспроизводимость.** Ранее полученный результат
0,5967 top-1 (64 класса) при повторном прогоне на том же коде и тех же
сплитах **не воспроизвёлся**: получено 0,5433. Причина — другая
инициализация: прежний pretrain-чекпойнт обучался на 237 фото, текущий — на
2 820. Разброс ±5 п.п. на малом наборе — это свойство задачи, и в отчёте
приводятся только воспроизводимые числа.

**Где модель ошибается** (по confusion matrix): основные путаницы —
продуктовые бренды одной категории (Woolworths ↔ Checkers, Clover ↔
Lancewood) и омонимы каталога. На 224px мелкие логотипы на уличных фото
теряются — это ограничение разрешения, а не архитектуры.

![Рис. 7. Сравнение экспериментов по top-1](figures/experiments_comparison.png)

![Рис. 8. Кривые обучения: val top-1 по эпохам](figures/training_curves.png)

![Рис. 9. Confusion matrix, 20 самых населённых брендов test](figures/confusion_matrix.png)

![Рис. 10. Примеры верных предсказаний финальной модели (119 классов)](figures/predictions_correct.png)

![Рис. 11. Примеры ошибок финальной модели (119 классов)](figures/predictions_wrong.png)

---

## 5. Правовые заметки

- **Политика лицензий:** режим `research` — разрешены CC0, PD, PD-textlogo,
  PDM, CC BY, CC BY-SA; NC и ND отсекаются всегда.
- **Состав датасета:** CC BY-SA 2 565 (75,1%), PD 458 (13,4%),
  CC BY 238 (7,0%), CC0 154 (4,5%). **Коммерчески пригодны только 850 фото**
  (PD/CC BY/CC0) — остальные размечены `commercial_ok=false` и годятся для
  исследования.
- **Атрибуция:** для каждого фото сохраняются `author`, `source_url`,
  `license`.
- **Товарные знаки:** изображения логотипов используются в исследовательских
  целях; БД не претендует на права на знаки.

![Рис. 12. Состав лицензий curated-датасета](figures/license_pie.png)

![Рис. 13. Лицензии по отраслям](figures/license_by_industry.png)

---

## 6. Ссылки, затраты, уборка

### 6.1. Ссылки

| Что | Ссылка |
|---|---|
| GitHub | https://github.com/vikalinet/open_brands_bigdata |
| Бакет Object Storage | https://console.yandex.cloud/folders/b1gb8escnm3kdgvh0815/storage/buckets/bm-kalinina-artifacts?versionsDisplay=false |
| DataSphere (проект `brand-monitoring`, просмотр) | https://datasphere.yandex.cloud/communities/bt1t9eoomes31pn7ntr8/projects/bt1duubncebofrd82mab |
| Яндекс Диск — папка «Проект_ИМО» | https://disk.yandex.ru/d/PNFBovFv_u_g5Q |

Папка «Проект_ИМО» на Яндекс Диске: отчёт
`Калинина Виктория — Итоговый проект по автоматизации ML-пайплайна на больших данных.docx` (и PDF при экспорте), `presentation.pptx`,
`README.md`, `README_ARCHIVE.md`, архивы `brand_monitoring_dataset_v2.tar.gz`
и `brand_monitoring_artifacts.tar.gz`.
Доступ к проекту DataSphere — у преподавателя (роль Admin); бакет
`bm-kalinina-artifacts` находится в каталоге `kalinina-victoria`.

### 6.2. Затраты

**Фактические расходы:** Object Storage — 3 750 файлов / 640,05 МБ
(610,40 МиБ в консоли) в пределах бесплатного объёма → **0 ₽/мес**;
вычислительные ресурсы DataSphere запускались только на один демонстрационный
сеанс ноутбуков 01→04→02: ~36 мин (по меткам выполнения и остановке
конфигурации в 08:35) × 18,72 ₽/ч для CPU `c1.4` → **≈ 11 ₽**. Кластер
Data Processing и GPU не запускались (0 ₽). Итог фактических расходов
Yandex Cloud за проект: **≈ 11 ₽** (детализация биллинга в учебном облаке
недоступна; оценка по длительности сеанса и тарифу 18,72 ₽/ч).

| Статья | Объём | Стоимость |
|---|---|---|
| Object Storage Standard | 640,05 МБ × 1 мес (≈ 0,61 ГиБ) | **0 ₽/мес** (в пределах бесплатного объёма) |
| DataSphere CPU `c1.4` | 1 сеанс ≈ 0,6 ч × 18,72 ₽/ч | **≈ 11 ₽** |
| Data Processing (1 master + 2 worker) | не создавался | 0 ₽ |
| GPU T4 | не использовался | 0 ₽ |
| **Итого фактические расходы** | | **≈ 11 ₽** |

Обучение шло на VPS Beget (CPU), поэтому GPU-время в облаке не
расходовалось; ресурсы остановлены (Рис. 14, 16), дальнейших списаний нет.

### 6.3. Ограничения

1. **Кластер Data Processing не использовался:** ETL, OCR и обучение
   выполнены на одном узле (VPS Beget, 4 vCPU, Spark `local[*]`); это
   явно указано в описании архитектуры. Основные по времени стадии
   (gzip-парсинг 01, Commons API 03, OCR 04) не
   распараллеливаются средствами Spark, поэтому кластер не дал бы
   пропорционального ускорения — выбрана экономия ресурсов. Обработка
   151 млн строк заняла 64,2 мин (39 183 строк/с). При этом Spark
   использовался: `etl/06` (12,93 ГБ / 4,95 млн записей OFF) и `etl/05`
   (curated Parquet+ZSTD, Hive-партиции), а в облаке ноутбук 02
   (`02_processing_spark.ipynb`) выполнен на Spark 4.0.1 (`local[*]`):
   чтение `curated/metadata.parquet` из S3, 2 122 строки, 17 отраслей,
   запись `metrics/industry_stats`.
2. **Детекция YOLOv8s и синтетика** — вне объёма: 30 тыс. композитов
   потребовали бы ~1,2 ГБ и ещё суток GPU-времени.
3. **Кластер Data Processing не создавался** — удалять кластер не нужно;
   вычислительные ресурсы DataSphere остановлены после демонстрационного
   сеанса (подтверждение — Рис. 14).

### 6.4. Воспроизведение

```bash
pip install -r requirements.txt
# 0–1. дампы Commons (17,6 ГиБ) и OFF (12,93 ГБ) -> data/raw/; ETL 01–06
python etl/01_parse_commons_dump.py
python etl/02_filter_candidates.py
python etl/03_download_candidates.py --workers 8
python etl/04_ocr_gate.py
python etl/06_openfoodfacts.py --any-country --workers 8
python etl/05_build_parquet.py
# 2. сплиты и обучение финальной модели (119 классов)
python tools/brands/build_splits_v2.py
python training/train_cls.py --stage pretrain --epochs 5
python training/train_cls.py --stage finetune --epochs 12 \
    --manifest data/curated/splits_v2_rel.parquet
# 3. оценка, метрики и графики
python training/clip_baseline.py --manifest data/curated/splits_v2_rel.parquet
python tools/brands/build_histories.py
python tools/cloud/reeval.py
python analysis/dashboards.py
python tools/cloud/make_examples_cls.py
```

Если датасет распакован из `brand_monitoring_dataset_v2.tar.gz`, используйте
готовый манифест `splits_v2_rel.parquet` (относительные пути); подробнее —
`README.md` §7–8.

### 6.5. Подтверждение остановки и удаления ресурсов

- **Кластер Data Processing не создавался** — на странице ресурсов проекта
  `Yandex Data Processing: 0`, узлов: `0` (удалять нечего, 0 ₽).
- **Виртуальные машины и вычислительные ресурсы Yandex Cloud:** после
  демонстрационного сеанса JupyterLab и вычислительная конфигурация DataSphere
  остановлены — статус **«Неактивный»**, «Нет активных конфигураций» (Рис. 14);
  активных ВМ и узлов нет. В каталоге `kalinina-victoria` — только 1 сервисный
  аккаунт, 1 бакет и VPC-сеть; ВМ, дисков и кластеров нет (Рис. 16).
- **Проект DataSphere `brand-monitoring`** (ID `bt1duubncebofrd82mab`): после сеанса
  неактивен; данные и артефакты остаются в бакете (3 750 файлов / 640,05 МБ,
  0 ₽/мес); хранилище проекта — 2,21 ГБ из 10 ГБ.
- **Статический ключ** сервисного аккаунта `vikalinet-sa-storage` хранится
  только в локальном `.env` (файл в `.gitignore`, не входит в git, архивы и
  папку на Диске/LMS) и отзывается сразу после сдачи; VPS Beget — внешний
  сервер вне Yandex Cloud (останавливается/удаляется после сдачи).

![Рис. 14. Проект DataSphere brand-monitoring после остановки: JupyterLab «Неактивный», активных конфигураций и узлов нет; Yandex Data Processing — 0](screenshots/datasphere_stopped.png)

![Рис. 15. Структура бакета bm-kalinina-artifacts в Yandex Object Storage: префиксы curated/, metrics/, models/, reports/, staged/](screenshots/bucket_structure.png)

![Рис. 16. Каталог kalinina-victoria в Yandex Cloud: 1 сервисный аккаунт, 1 бакет bm-kalinina-artifacts, VPC-сеть; виртуальных машин и кластеров нет](screenshots/folder_resources.png)
