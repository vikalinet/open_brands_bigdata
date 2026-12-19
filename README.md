# Big Data: распознавание брендов по фотографиям на открытых данных

**Итоговый проект по автоматизации ML-пайплайна на больших данных — Калинина Виктория**

Система мониторинга присутствия брендов на фотографиях из открытых источников:
Spark-ETL фильтрует метаданные Wikimedia Commons и дамп Open Food Facts,
OCR-гейт и лицензионный фильтр собирают датасет, а EfficientNet-B0
классифицирует бренд на уличных фото и упаковках. Второй домен (packshots
Open Food Facts) проверен отдельно: добавление полки к уличным фото даёт
+0,8 п.п. top-1 и **+9,8 п.п. macro-F1**.

> Отчёт: `reports/report.md` / `reports/report.docx` (11 рисунков встроены).
> Презентация: `reports/presentation.pptx` (7 слайдов).
> Детальный DAG и обоснования: `dag/pipeline_dag.md`,
> `docs/open_data_sources.md`.

## 1. Ключевые цифры

| Показатель | Значение |
|---|---|
| Сырьё Commons | SQL-дамп `image`, **17,6 ГиБ gzip (18 921 390 341 байт), 151 024 555 строк** |
| Сырьё Open Food Facts | JSONL-дамп, **12,93 ГБ, 4,95 млн записей** |
| Кандидаты после парсинга/канонизации | 1 932 501 → **304 288** (223 бренда) |
| Скачано через Commons API (3 волны) | 24 569 JPEG (4,6 ГБ) |
| Прошли OCR-гейт | **2 122 записи** (2 118 уникальных WebP), 124 бренда (проход 8,6%) |
| Packshots OFF | 2 820 скачано; **1 293** вошли в curated (пересечение 65 брендов) |
| **Итоговый curated-датасет** | **3 415 записей (3 411 уникальных файлов), 124 бренда** (509 МиБ; Parquet+ZSTD/WebP) |
| Сплиты (pHash-кластеры) | train 2 394 / val 505 / test 516 |

**Согласование чисел:** в curated **124 бренда**; в train присутствуют
**119** → 119 классов модели (`classes_119.json`). Тест — **516** записей;
после фильтра `label_map` оценено **512** (4 записи 3 брендов), реально
в тесте встречаются **88** классов из 119 (`n_classes_eval=88`). Уникальных
файлов 3 411 (2 118 WebP + 1 293 JPEG), а 3 415 записей манифеста включают
3 повторные записи Frisco и пару `Makro.webp`/`MAKRO.webp` с совпавшим
регистром имени; локально в `data/curated` 3 538 файлов, в бакете 3 537
(без устаревшего `splits_v2.parquet`).
| Лицензии | CC BY-SA 2 565, PD 458, CC BY 238, CC0 154; коммерчески пригодны 850 |
| Качество меток (64 уличных класса) | 30 clean / 17 mixed / 17 noise (`config/brand_quality.json`) |
| **EfficientNet-B0, 119 классов** | **top-1 0,5156 · top-5 0,6680 · macro-F1 0,4041** |
| CLIP ViT-B-32 zero-shot (85 классов) | top-1 0,4707 · top-5 0,6406 |
| На 38 верифицированных брендах (30 чистых уличных классов + 8 продуктовых) | top-1 **0,5973** · top-5 0,7651 |

### Ключевые графики

![Воронка ETL: от 151 млн строк Commons до 3 415 фото](reports/figures/etl_funnel.png)

![Сравнение экспериментов классификатора](reports/figures/experiments_comparison.png)

![Кривые обучения](reports/figures/training_curves.png)

![Состав лицензий curated-датасета](reports/figures/license_pie.png)

## 2. Бизнес-задача

Бренд-мониторинг — систематическое наблюдение за присутствием брендов в
визуальном поле: на улицах, вывесках, в транспорте и на продуктовых полках.
Сейчас это ручная работа мерчандайзеров; проект автоматизирует её на
открытых данных с явными лицензиями. Два домена:

- **street** — уличные фото: вывески, фасады, рекламные щиты;
- **product** — packshots: упаковки продуктов на полке.

## 3. Данные и лицензии

| Слой | Источник | Объём | Роль |
|---|---|---|---|
| Метаданные Commons | SQL-дамп `image` (Wikimedia) | 17,6 ГиБ, 151 024 555 строк | big data для Spark-фильтрации |
| Уличные фото | Commons API (3 волны, адаптивный добор) | 2 122 записи (2 118 WebP), 124 бренда | fine-tuning + тест |
| Продукты OFF | JSONL `products.jsonl.gz` | 12,93 ГБ, 4,95 млн записей | второй домен, pretrain + fine-tuning |
| Каталог брендов | `config/brands_catalog.csv` | 459 брендов, 465 правил | канонизация, `deny_regex` от омонимов |

Политика лицензий:

- режим `research` (использован в датасете): CC0, PD/PD-textlogo, PDM, CC BY,
  CC BY-SA; **NC/ND отсекаются всегда**;
- каждая запись хранит `author`, `source_url`, `license`;
- CC BY-SA помечается `commercial_ok=False`: коммерчески пригодны 850 фото
  (CC0/PD/CC BY), для исследования доступны все 3 415.

## 4. Обоснование big data и Spark

- 151 млн строк Commons и 4,95 млн записей OFF (31,8 ГБ сжатых дампов) не
  помещаются в память одного процесса — нужна обработка вне памяти
  (потоковая и параллельная); отсюда Spark, в прогоне `local[*]`.
- Apache Spark выбран за нативные Parquet/партиционирование и работу с
  12,93 ГБ OFF JSONL (`etl/06`: фильтр стран через `rlike`, канонизация
  бренда каскадом `when()` с приоритетом длинных правил — без UDF, поэтому
  Catalyst не отключается); `etl/05` пишет curated в Parquet+ZSTD.
- Наивный `crossJoin` 151 млн × 459 невыполним. Для 1,93 млн кандидатов
  Commons стадия `etl/02` выполнена на **pandas + Aho-Corasick**: Spark-каскад
  из ~900 правил не компилируется Janino, а один проход по именам быстрее.
- **Масштабирование:** `get_spark()` берёт `master` из `config/settings.yaml` —
  переход на YARN/K8s не требует переписывания логики; фактический прогон —
  `local[*]` (4 vCPU) из экономии, поскольку gzip/API/OCR не параллелятся Spark.
- **Оговорка о развёртывании:** все прогоны выполнены на одном узле (VPS
  Beget, 4 vCPU, 5,8 ГБ RAM), Spark в режиме `local[*]`; кластер Yandex Data
  Processing не запускался — в отчёте это указано явно. Производные слои
  выгружены в бакет **`bm-kalinina-artifacts`** (3 750 файлов, 640,05 МБ,
  0 ₽/мес в пределах бесплатного 1 ГБ).
- Big data здесь — стадия ETL: из 151 млн строк в датасет попадает 3 415
  изображений, фильтрация и есть суть работы.

## 5. Архитектура и хранение

Полная схема — в `reports/report.md` (§1.4) и `dag/pipeline_dag.md`.

![Архитектура обработки данных (один узел, Spark local[*])](reports/figures/architecture.png)

```
Commons SQL-дамп 17,6 ГиБ ──01 Python-поток──> Parquet+ZSTD 41 МБ (1,93 млн кандидатов)
        ──02 pandas + Aho-Corasick: канонизация──> 304 288 кандидатов, 223 бренда
        ──03 Commons API: скачивание (3 волны)──> 24 569 JPEG
        ──04 RapidOCR + pHash-сплиты──> 2 122 записи (2 118 WebP), 124 бренда
OFF JSONL 12,93 ГБ ──06 Spark: страны+каталог──> 2 820 записей / packshots
        ──05 консолидация (Parquet+ZSTD, industry/brand)──>
             curated: 3 415 записей, 124 бренда (509 МиБ)
        ──> pretrain (product/logo) ──> finetune (бренды, 119 классов)
        ──> CLIP ViT-B-32 zero-shot baseline
```

![DAG пайплайна brand-monitoring](dag/pipeline_dag.png)

**Хранение:** медальон `raw/ → staged/ → curated/` — локальные зоны
(gitignored), рабочая копия слоёв. Облачное хранилище — **Yandex Object
Storage**, бакет **`bm-kalinina-artifacts`**: 3 750 файлов / 640,05 МБ
(`curated/` 533,36 МБ, `staged/` 56,92 МБ, `models/final/` 33,27 МБ,
`metrics/` 0,35 МБ, `reports/figures/` 16,15 МБ); сырьё `raw/` в облако не
загружается. Приёмы оптимизации: Parquet + ZSTD, WebP q85, партиционирование
`first_letter` (27 партиций) и `industry/brand` (17 отраслей / 124 бренда),
батчи по 500 тыс. строк против small files, явные схемы (`StructType` /
`pa.schema`). Загрузка производных слоёв — `tools/cloud/upload_artifacts.py`.

### Обработка данных (шесть пунктов)

| Пункт | Реализация |
|---|---|
| Изменение типа файлов | SQL-дамп → Parquet+ZSTD (17,6 ГиБ / 151 млн строк → 41 МБ / 1,93 млн кандидатов); JPEG → WebP q85 (1,2 ГБ → 479 МБ); OFF JSONL → Parquet |
| Определение схемы | явные `StructType`/`pa.schema` (01, 02, 06) и Hive-партиции (05); реальный `printSchema()` — в отчёте §3.2 |
| Сжатие | Parquet+ZSTD, WebP q85, отбор OFF; батчи по 500 тыс. строк |
| Партиционирование | `first_letter` (27 партиций) → `industry/brand` (17 отраслей / 124 бренда, 124 файла) |
| Кеширование | `.cache()` в `etl/05` и `etl/06`; один проход Aho-Corasick в `etl/02`; `when()` без UDF сохраняет Catalyst |
| DAG | `dag/pipeline_dag.md` + `reports/figures/architecture.png`: 01→02→03→04→05, 06→05, 05→splits→pretrain→finetune/CLIP |

Подробные таблицы «до/после», `printSchema()` и схема стадий — в `reports/report.md` §3.

## 6. Результаты обучения

Обучение на CPU (VPS, 4 vCPU): pretrain 905 с (5 эпох), finetune 2 384 с
(12 эпох). Архитектура — **EfficientNet-B0 @224px**: по результатам сравнения
с ConvNeXt-tiny (в используемой версии timm он давал одинаковый выход на
шумовом тесте) выбрана EfficientNet-B0; val/test переведены на
детерминированные Resize+CenterCrop.

**Пайплайн и автоматизация:** PyTorch + timm, `training/train_cls.py
--stage pretrain` (2 класса `product`/`logo`, 5 эпох) → `--stage finetune`
(119 классов, 12 эпох) с загрузкой весов pretrain без головы; манифест
`splits_v2_rel.parquet`; train-аугментации (RandomResizedCrop 224,
ColorJitter, Rotation 10°, HorizontalFlip), val/test — Resize 255 +
CenterCrop 224; `AdamW lr=5e-4`, `CosineAnnealingLR`,
`CrossEntropyLoss(label_smoothing=0.05)`, `WeightedRandomSampler`;
`batch=12`, CPU VPS 4 vCPU. Каждая эпоха логируется (val top-1/top-5/
macro-F1); `train_cls.py` сохраняет `checkpoint_{stage}.pt`, `classes.json`,
`data/metrics/cls_{stage}.json` (`train_seconds`, `history`, `val`, `test`).
Для финальной конфигурации `cls_finetune_v2_off.json` — результат
переоценки (`n=512`, `n_classes_eval=88`, метрики и матрица), а история
эпох и время обучения — в `histories.json` (`finetune_off`),
`summary_results.json` и `data/train_ft_v2.log`. Пост-шаги —
`build_histories.py`, `tools/cloud/reeval.py`, `clip_baseline.py`,
`analysis/dashboards.py`.
Ноутбук 04 читает метрики из S3 через boto3 (ключи — секреты проекта
DataSphere) и строит сравнение/confusion/кривые.

**Работоспособность:** top-1 0,5156 против 0,0084 у случайного угадывания
(≈61×), top-5 0,6680 против 0,0420 (≈16×), macro-F1 0,4041; модель обходит
CLIP zero-shot (0,4707/0,6406), чекпойнт 16,9 МБ работает на CPU.
Абсолютный top-1 ограничен 119 классами, long-tail и шумом меток; на 38
верифицированных брендах top-1 0,5973.

| Эксперимент (test) | Классов | N | top-1 | top-5 | macro-F1 |
|---|---|---|---|---|---|
| CLIP ViT-B-32 zero-shot | 85 | 512 | 0,4707 | 0,6406 | — |
| Только улицы, ≥3 фото | 64 | 300 | 0,5433 | 0,7233 | 0,3436 |
| Только улицы, все | 113 | 317 | 0,5080 | 0,6656 | 0,3059 |
| **Улицы + Open Food Facts** | **119** | **516** | **0,5156** | **0,6680** | **0,4041** |
| То же, 38 верифицированных брендов* | 38 | 149 | **0,5973** | 0,7651 | 0,3128 |

*В столбце N — размер тестового сплита; `evaluate()` отфильтровывает строки
брендов, отсутствующих в train-`label_map`: для финальной модели оценено
512 из 516 строк (`cls_finetune_v2_off.json`: `n=512`, `n_classes_eval=88`),
для 113 классов — 311 из 317. Всего в curated 124 бренда; в train 119 →
119 классов модели; 88 классов встречаются в тесте из 119.*

*38 верифицированных брендов = 30 чистых уличных классов + 8 продуктовых (OFF).*

Главные выводы:

1. **Второй домен (OFF) даёт +0,8 п.п. top-1 и +9,8 п.п. macro-F1** —
   выигрывают редкие классы long-tail.
2. **Шум меток — ограничитель, но не единственная причина ошибок:** ручной
   аудит 64 уличных классов дал 30 clean / 17 mixed / 17 noise; на 38
   верифицированных брендах (30 чистых уличных классов + 8 продуктовых)
   top-1 0,5973. Крупный разнородный класс работает как «мусорная
   корзина» ошибок.
3. **Невоспроизводимость на малом наборе:** ранее полученные 0,5967 (64
   класса) при повторном прогоне не подтвердились (0,5433) — разброс ±5 п.п.
   из-за другого pretrain-чекпойнта; в отчётности только воспроизводимые числа.
4. Переход 160 → 224px дал +5 п.п. top-1 на раннем эксперименте: на 160px
   мелкие вывески неразличимы.

*Примечание:* число 0,5973 на 38 верифицированных брендах (30 чистых
уличных классов + 8 продуктовых) относится к итоговой
конфигурации 119 классов и приведено в отчёте; ранние эксперименты на
64 классах (0,547 / 0,597) в отчёт не выносятся как невоспроизводимые.

Метрики и артефакты: `data/metrics/` (JSON/CSV), графики —
`reports/figures/` (20 PNG: 13 графиков `analysis/dashboards.py`, схема
архитектуры, структура каталога, примеры предсказаний и контактные листы;
DAG-схема — `dag/pipeline_dag.png`),
чекпойнты — `models/final/` и `models/cls/`. Архивы для сдачи —
`dist/brand_monitoring_dataset_v2.tar.gz` (~533 МБ) и
`dist/brand_monitoring_artifacts.tar.gz` (~47 МБ), см.
`reports/README_ARCHIVE.md`.

## 7. Воспроизведение

### Окружение

```bash
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Нужны JDK 17 (Spark local mode), Python 3.10+; на Windows — `winutils.exe` /
`hadoop.dll` (авто-подхватываются `etl/spark_session.py` из `tools/hadoop/bin`).
Переменные для облака (опционально): `AWS_ACCESS_KEY_ID`,
`AWS_SECRET_ACCESS_KEY`, `BM_BUCKET`, `BM_STORAGE=local|s3` (см. `.env.example`).

### Полный цикл

```bash
# 0. Скачать дампы (не входят в git):
#    commonswiki-latest-image.sql.gz -> data/raw/commons_dump/   (~17,6 ГиБ)
#    openfoodfacts-products.jsonl.gz -> data/raw/openfoodfacts/  (~12,93 ГБ)
#    (проверить поля OFF: python etl/00_probe_off_dump.py)

# 1. Уличный слой: Commons
python etl/01_parse_commons_dump.py        # 151 024 555 строк -> 1 932 501 кандидат, ~64 мин
python etl/02_filter_candidates.py         # канонизация брендов -> 304 288 кандидатов
python etl/03_download_candidates.py --workers 8
python etl/03_download_candidates.py --rate-file data/metrics/ocr_rate.json \
       --target-per-brand 120              # адаптивный добор (волна 2; опционально)
python etl/04_ocr_gate.py                  # OCR-гейт + pHash (антидубли) -> 2 122 записи

# 2. Слой Open Food Facts
python etl/06_openfoodfacts.py --any-country --workers 8

# 3. Консолидация и финальные сплиты
python etl/05_build_parquet.py             # metadata.parquet + splits.parquet
python tools/brands/build_splits_v2.py     # splits_v2.parquet + splits_v2_rel.parquet

# 4. Обучение и оценка финальной модели (119 классов)
python training/train_cls.py --stage pretrain --epochs 5
python training/train_cls.py --stage finetune --epochs 12 \
       --manifest data/curated/splits_v2_rel.parquet
python training/clip_baseline.py --manifest data/curated/splits_v2_rel.parquet
python training/export_artifacts.py
python tools/cloud/reeval.py               # метрики и predictions.csv без обучения

# 5. Метрики, графики, отчёт и презентация
python tools/brands/build_histories.py
python analysis/dashboards.py
python tools/cloud/make_examples_cls.py    # примеры предсказаний финальной модели
python tools/brands/md_to_docx.py reports/report.md reports/report.docx
python tools/brands/make_presentation.py
```

> Если датасет уже распакован из `dist/brand_monitoring_dataset_v2.tar.gz`,
> используйте готовый манифест `splits_v2_rel.parquet` (относительные пути)
> вместо пересборки сплитов. Собрать графики и отчёт можно без дампов:
> `data/metrics/` и изображения входят в архивы.

## 8. Структура репозитория

```
brand-monitoring/
├── README.md
├── dag/                 pipeline_dag.md — DAG стадий
├── docs/                open_data_sources.md
├── config/              settings.yaml, brands_catalog.csv, brand_quality.json
├── etl/                 00_probe_off_dump.py, 01..06 стадии, common.py, spark_session.py
├── training/            train_cls.py, clip_baseline.py, export_artifacts.py
├── synthesis/           fetch_logo_assets.py (логотипы Wikidata P154)
├── analysis/            dashboards.py
├── tools/brands/        сбор, каталог, сплиты, md_to_docx.py, make_presentation.py
├── tools/cloud/         upload_artifacts.py, reeval.py, evaluate_clean.py, make_notebooks.py
├── notebooks/           4 ноутбука DataSphere + executed/ (исполненные копии с выводами)
├── reports/             report.md/.docx, presentation.pptx, README_ARCHIVE.md, figures/
├── dist/                архивы датасета и артефактов (gitignored)
└── data/                зоны raw/staged/curated, metrics (gitignored; metrics в архиве)
```

## 9. Что не выполнено / ограничения

- **Один узел вычислений:** Spark работал в `local[*]` на VPS (4 vCPU,
  5,8 ГБ RAM). Кластер Data Processing не использовался: по условиям
  критерия достаточно одного узла с явным указанием, а основные по
  времени стадии (gzip-парсинг 01, Commons API 03, OCR 04) не
  распараллеливаются средствами Spark — выбрана экономия ресурсов.
  Производные артефакты хранятся в Object Storage (`bm-kalinina-artifacts`,
  640 МБ, 0 ₽/мес), демонстрационные ноутбуки — в DataSphere `brand-monitoring`.
- **Детекция YOLOv8s и синтетика** — вне базового объёма заявки; в
  репозиторий не входят (рабочие заготовки остались вне сдачи в `notes/`).
- **Метки уличного слоя частично шумные** (30 clean / 17 mixed / 17 noise из
  64 классов) — зафиксировано в `config/brand_quality.json` и отчёте.
- **Яндекс Диск:** папка «Проект_ИМО» со ссылкой https://disk.yandex.ru/d/PNFBovFv_u_g5Q;
  внутри отчёт `Калинина Виктория — Итоговый проект по автоматизации ML-пайплайна на больших данных.docx` (Word/PDF), `presentation.pptx`,
  `README.md`, `README_ARCHIVE.md` и архивы.

## 10. Ссылки и затраты

- Код (GitHub): https://github.com/vikalinet/open_brands_bigdata
- Бакет Object Storage:
  https://console.yandex.cloud/folders/b1gb8escnm3kdgvh0815/storage/buckets/bm-kalinina-artifacts?versionsDisplay=false
  (3 750 файлов / 640,05 МБ: `curated/`, `staged/`, `models/final/`, `metrics/`, `reports/figures/`)
- DataSphere (проект `brand-monitoring`, доступ для просмотра):
  https://datasphere.yandex.cloud/communities/bt1t9eoomes31pn7ntr8/projects/bt1duubncebofrd82mab
- Яндекс Диск, папка «Проект_ИМО»: https://disk.yandex.ru/d/PNFBovFv_u_g5Q
- Отчёт (в папке Диска — под именем `Калинина Виктория — Итоговый проект по автоматизации ML-пайплайна на больших данных.docx`): `reports/report.docx`
- Презентация: `reports/presentation.pptx`
- README и описание архивов: `README.md`, `reports/README_ARCHIVE.md`
- Исполненные ноутбуки с выводами: `notebooks/executed/` (01, 02, 04);
  в DataSphere — проект `brand-monitoring`
- Архивы: `dist/brand_monitoring_dataset_v2.tar.gz`,
  `dist/brand_monitoring_artifacts.tar.gz`
- Затраты: расчёт по тарифам (минимум ≈110–190 ₽) и фактические расходы
  приведены в `reports/report.md` §6.2 (Object Storage 640 МБ — 0 ₽/мес).
