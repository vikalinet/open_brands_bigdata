# Big Data: распознавание брендов по фотографиям

**Итоговый проект курса «Big Data» — Фамилия Имя, группа №___**

Система мониторинга присутствия брендов в фотографиях из открытых источников:
ETL-пайплайн на больших данных фильтрует миллионы записей метаданных и готовит
обучающий датасет для распознавания африканских брендов — класса, который
отсутствует в мировых логодатасетах. Два домена: уличные фото (вывески,
витрины, транспорт) и продуктовые фото (упаковки, полки магазинов).

> Детальный план работ, календарь на 4 недели и риски — `PLAN.md`.
> DAG пайплайна — `dag/pipeline_dag.md`.

## 1. Бизнес-задача

Маркетинговым агентствам и бренд-менеджерам нужно понимать, как часто и в каком
контексте бренд виден «в природе»: витрины, транспорт, полки магазинов.
Ручная разметка стоит дорого и не масштабируется. Проект решает задачу
автоматически: пайплайн собирает фото под свободными лицензиями, очищает их
и обучает модели классификации и детекции логотипов.

## 2. Данные

| Слой | Источник | Объём | Роль | Лицензии |
|---|---|---|---|---|
| Raw metadata | SQL-дамп `image` Wikimedia Commons | ~110 млн строк, 2–4 ГБ gzip | big data для Spark-фильтрации | уточняется через API |
| Реальные уличные фото | Commons/Openverse API (пайплайн `tools/brands`) | 433+ фото, 53+ бренда | fine-tuning + тест | PD/CC0/CC BY/CC BY-SA |
| Open Food Facts + семейство (Products/Beauty/Pet Food) | JSONL-дамп products, фото упаковок | 10⁵–10⁶ записей | продуктовый домен, предобучение | ODbL + CC BY-SA/CC0 |
| Открытые фото-API | Unsplash, Pexels, Wikidata P154 | 10³–10⁵ фото/логотипов | street-домен + ассеты для синтетики | Unsplash License, Pexels License, PD-textlogo |
| Публичный логодатасет | OpenLogo (~27 тыс.) / LogoDet-3K (158 тыс.) | 10⁴–10⁵ фото | предобучение классификатора | смешанные CC / research-only |
| Синтетика | логотипы PD-textlogo + фоны | 50–100 тыс. композитов | обучение детекции, bbox по построению | — |

**Политика лицензий — сбор под коммерческое использование:**

- по умолчанию включён режим `strict`: принимаются только безусловно
  коммерчески безопасные лицензии — **CC0, PD/PD-textlogo, PDM, CC BY**
  (с атрибуцией автора);
- **NC/ND отсекаются всегда** — NC это и есть «некоммерческая» лицензия;
- нюанс про CC BY-SA: эта лицензия *разрешает* коммерческое использование,
  её условие — share-alike при распространении производных произведений;
  юридически неопределён только статус *весов* обученной модели. Поэтому
  CC BY-SA принимается лишь опционально (режим `research`) и каждая такая
  запись помечается `commercial_ok=False`;
- итог: один датасет обслуживает оба сценария — учебный (все фото) и
  коммерческий (`WHERE commercial_ok`). Полная таблица — §10, детали `PLAN.md` §11.

> Каталог дополнительных открытых источников с коммерчески безопасными
> лицензиями (семейство OFF, Wikidata P154, Unsplash/Pexels, USPTO) —
> `docs/open_data_sources.md`.

## 3. Обоснование big data и фреймворка

- исходный объём (10⁷⁺ строк метаданных Commons, JSONL-дамп OFF) не помещается
  в память одного процесса и оправдывает распределённую обработку;
- Apache Spark выбран за: нативные Parquet/партиционирование, зрелую экосистему,
  наличие managed-сервиса в Yandex Cloud (Data Processing), простой переход
  local mode → кластер без изменения кода;
- вычисления: один узел (Spark local mode в DataSphere) для разработки +
  один прогон на кластере Data Processing (1 master + 2 worker) — время
  обеих версий фиксируется для отчёта.

## 4. Архитектура

```mermaid
flowchart LR
  A1[SQL-дамп Commons\n~110M строк] --> B1
  A2[Open Food Facts\nJSONL-дамп] --> B3
  A3[OpenLogo] --> B5
  subgraph SPARK[Apache Spark]
    B1[01 parse dump\nSQL→Parquet] --> B2[02 filter\nкаталог брендов]
    B2 --> B3[03 download\nлицензии strict]
    B3 --> B4[04 OCR-гейт\npHash-кластеры]
    B4 --> B5[05 build parquet\nпартиции industry/brand]
    A2 --> B6[06 OFF filter\ncountries+brands] --> B4
  end
  B5 --> C[curated/\nметаданные + сплиты]
  C --> D1[train_cls\ntimm 2 стадии]
  C --> D2[clip_baseline\nzero-shot]
  E[synthesis\nbbox по построению] --> D3[train_det\nYOLOv8]
  D1 & D2 & D3 --> F[(Object Storage\nmodels/ + metrics/)]
  F --> G[дашборды\nотчёт, презентация]
```

## 5. Хранение

Yandex Object Storage (S3) — обоснование: изображения это blobs, которые
неудобно держать в БД; S3 дешевле и масштабируется без предела; интегрирован
с DataSphere и Data Processing; требуется заданием.

Оптимизация хранения: зонирование `raw/ → staged/ → curated/` (medallion),
Parquet + ZSTD для таблиц, WebP для картинок, партиционирование
`industry/brand`, tar-шарды для обучающих выборок.

## 6. Пайплайн обработки

Полный DAG: `dag/pipeline_dag.md`. Шесть пунктов критерия обработки закрываются
стадиями `etl/01..06_*.py` (смена форматов, схема, сжатие, партиционирование,
кеш, DAG).

## 7. Модели

1. **Классификация** (`training/train_cls.py`, timm + PyTorch): 2 стадии —
   предобучение на public_logos + OFF + синтетике, затем fine-tuning на
   африканских брендах. Метрики: top-1/top-5, macro-F1, confusion matrix.
2. **CLIP zero-shot baseline** (`training/clip_baseline.py`) для long-tail.
3. **Детекция** (`training/train_det.py`, YOLOv8): предобучение на синтетике,
   fine-tuning на псевдо-bbox из OCR; честный тест на ручной разметке.

## 8. Воспроизведение

### Создание репозитория с нуля

```bash
cd brand-monitoring
git init
git add .
git commit -m "Initial project skeleton"
# создать пустой репозиторий на GitHub, затем:
git remote add origin https://github.com/<логин>/brand-monitoring.git
git branch -M main
git push -u origin main
```

Перед запуском: `cp .env.example .env` и заполнить ключи Yandex Cloud;
каталог брендов скопировать в `config/brands_catalog.csv`
(пример — `brands_catalog.example.csv`); перенести пайплайн сбора из
`D:\projects\Logo\tools\brands` по инструкции в `tools/README.md`.

### Порядок запуска стадий

```bash
# 0. окружение
python -m venv .venv && . .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                             # заполнить ключи Yandex Cloud

# 1. данные: скачать commonswiki-latest-image.sql.gz с
#    https://dumps.wikimedia.org/commonswiki/latest/ в data/raw/commons_dump/

# 2. ETL (Spark local mode; в DataSphere запускается в ноутбуке)
python etl/01_parse_commons_dump.py
python etl/02_filter_candidates.py
python etl/03_download_candidates.py             # медленно: API + скачивание
python etl/04_ocr_gate.py
python etl/06_openfoodfacts.py
python etl/05_build_parquet.py

# 3. синтетика
python synthesis/make_synthetic.py
python synthesis/ocr_pseudo_bbox.py

# 4. обучение (GPU-конфигурация DataSphere)
python training/train_cls.py --stage pretrain
python training/train_cls.py --stage finetune
python training/clip_baseline.py
python training/train_det.py
python training/export_artifacts.py             # артефакты → s3://.../models/

# 5. дашборды
python analysis/dashboards.py
```

Переменные окружения: `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` (static keys
сервисного аккаунта), `BM_STORAGE=local|s3` (где лежат зоны данных).

### Статус кода

Скрипты `etl/`, `synthesis/`, `training/` — продуманные заготовки с явными
TODO-маркерами, а не готовое production-решение. Перед первым реальным
прогоном каждой стадии проверить:

- парсер SQL-дампа на реальном файле (экранирование `\'` и `\\` в `img_name`);
- формат bbox RapidOCR против рабочей версии в `tools/brands/collect_v2.py`;
- нормализацию лицензий объединить с существующей из `collect_v2.py`
  (сейчас две реализации — `etl/common.py` и сборщик);
- Spark-конфиги при переходе local mode → Dataproc (`fs.s3a.*` уже заданы в
  `etl/spark_session.py`).

## 9. Структура репозитория

```
brand-monitoring/
├── README.md, PLAN.md, dag/pipeline_dag.md
├── config/          settings.yaml, brands_catalog.csv
├── etl/             01..06 стадии Spark + common.py + spark_session.py
├── synthesis/       генерация композитов, псевдо-bbox из OCR
├── training/        train_cls, train_det, clip_baseline, export_artifacts
├── analysis/        dashboards.py, cost_report.md
├── tools/brands/    сборщик collect_v2.py (перенос из D:\projects\Logo)
├── reports/         отчёт, презентация, figures/
└── data/            (gitignored) локальные зоны, при BM_STORAGE=local
```

## 10. Правовые заметки

| Источник | Лицензия | Коммерческое дообучение модели |
|---|---|---|
| Commons CC0 / PD / PDM | свободные | да, без условий |
| Commons CC BY | атрибуция | да, с указанием автора (`author`, `source_url` в метаданных) |
| Commons CC BY-SA | share-alike | допустимо; статус весов модели неопределён — в strict-режиме не собирается |
| NC / ND | — | отсечены пайплайном всегда |
| Open Food Facts | ODbL (данные) + CC BY-SA/CC0 (фото) | да, при share-alike производной базы |
| Unsplash / Pexels | Unsplash License / Pexels License | да: коммерческое использование разрешено; продавать неизменённые копии фото нельзя |
| LogoDet-3K | research-only | нет — только исследовательский вариант |
| OpenLogo | смешанные CC (Flickr) | проверять пофото |
| Синтетика с логотипами | PD-textlogo + фоны | обучение внутри — ок; продажа датасета — после проверки ТЗ |

- атрибуция хранится в метаданных каждой записи (`author`, `source_url`, `license`);
- фото с крупными лицами отсекаются YuNet-фильтром;
- товарные знаки: распознавание (номинативное использование) допустимо;
  публикация/продажа датасета требует отдельной проверки;
- не юридическое заключение: для реального коммерческого запуска — аудит юристов.

## 11. Затраты и уборка

Предварительная оценка бюджета: `analysis/cost_estimate.md` — базовый
сценарий ≈ 3 200 ₽ за проект (декабрь 2026, с тарифами и источниками).
`analysis/cost_report.md` — таблица фактических затрат и чеклист удаления
ресурсов (кластер Dataproc, ВМ, остановка проекта DataSphere) со скриншотами.
