# BigData: ETL-пайплайн обработки и загрузки данных

Учебный проект по дисциплине «Большие данные». Пайплайн собирает данные из
разнородных источников (XML Pascal VOC, JSON предсказаний, YAML фактов),
обрабатывает их в PySpark и загружает в ClickHouse и Yandex Object Storage.

## 1. Описание проекта (15 баллов)

**Цель:** построить конвейер обработки больших данных для системы поиска
изображений по логотипам (DAM-система).

**Задачи:**
- Импорт аннотаций из 8503 XML-файлов (8503 изображения, 25 587 объектов,
  110 брендов) в 7 внешних датасетов.
- Загрузка 40 884 предсказаний детектора из 18 JSON-файлов.
- Сбор метрик из 31 экспериментальных сводок + 465 фактов из 3 YAML.
- Построение DAG-диаграммы пайплайна.
- Загрузка в ClickHouse (OLAP) и Object Storage (архив).

**Объём данных:**
- Входные XML: ~8.7 МБ
- Входные JSON: ~6.95 МБ
- Выходные Parquet: ~99 МБ (annotations) + ~3.3 МБ (predictions)
- Витрина (staging): 476 строк, 0.032 МБ CSV

## 2. Хранение (15 баллов)

### Форматы и сжатие
| Источник | Тип | Исходный | Parquet (snappy) | Коэффициент |
|----------|-----|----------|-------------------|-------------|
| XML (Pascal VOC) | 8503 файла | 8.7 МБ | 18.07 МБ | 2.07x (расширение из-за мелких файлов) |
| JSON (предсказания) | 18 файлов | 6.95 МБ | 1.66 МБ | 4.18x (сжатие) |
| YAML (факты) | 3 файла | — | 0.014 МБ | — |

### Партиционирование
- **annotations**: `domain` + `brand` — 110 партиций по бренду, позволяет
  быстро извлекать данные по конкретному бренду (partition pruning).
- **predictions**: `dataset` + `model` — партиционирование по датасету и модели
  детектора.
- **metrics**: `domain` — по домену (logos / faces / ablations).

### Схема хранения на диске
```
output/
├── annotations/          # Этап 1: XML → Parquet
│   ├── snappy/           # snappy-сжатие (default)
│   │   ├── domain=logos/brand=Audi/
│   │   ├── domain=logos/brand=BMW/
│   │   └── ...
│   ├── gzip/             # gzip-версия
│   └── zstd/             # zstd-версия
├── predictions/          # Этап 2: JSON → Parquet
│   ├── snappy/
│   └── gzip/
├── metrics/              # Этап 3: метрики
│   ├── parquet/
│   │   └── domain=ablations/
│   └── csv/
├── facts/                # Этап 3: факты из YAML
├── staging/              # Витрина (ready for analysis)
│   ├── experiment_runs.jsonl
│   └── facts.jsonl
├── dag.png               # DAG-диаграмма пайплайна
└── report.json           # Отчёт (метаданные этапов)
```

## 3. Обработка (25 баллов)

### PySpark-пайплайн (5 этапов)

```
run_pipeline.py --stages 1,2,3,4,5
```

#### Этап 1: XML → Parquet (аннотации)
- **Изменение типа файлов**: XML (Pascal VOC) → Parquet (колоночный).
- **Определение схемы**: Spark сам выводит схему из XML через `spark.read.xml()`.
- **Сжатие**: 3 кодека (snappy, gzip, zstd), сравнение коэффициентов.
- **Партиционирование**: `partitionBy(domain, brand)`.
- **Кеширование**: DataFrame кэшируется перед финальной записью.
- **DAG**: этап 1 → этап 2 → этап 3 → этап 4 (последовательный).

```python
spark.read.xml(paths, rowTag='annotation')
df.write.partitionBy('domain', 'brand').mode('overwrite').parquet(path)
```

#### Этап 2: JSON → Parquet (предсказания)
- **Изменение типа файлов**: JSON → Parquet.
- **Определение схемы**: Spark автоматически выводит схему из JSON.
- **Сжатие**: snappy (default) vs gzip — snappy быстрее, gzip лучше сжимает.
- **Партиционирование**: `partitionBy('dataset', 'model')`.
- **Partition pruning**: фильтр по модели сокращает чтение.

```python
spark.read.json(paths)
df.write.partitionBy('dataset', 'model').mode('overwrite').parquet(path)
```

#### Этап 3: Метрики и факты
- Объединение 31 экспериментальной сводки в единую таблицу метрик.
- Загрузка 465 фактов из 3 YAML-файлов.
- Кеширование metric_store: без кэша 2.62с → с кэшем 0.37с (~7x ускорение).

#### Этап 4: DAG-диаграмма
- Построение графа пайплайна через matplotlib.
- Визуализация зависимостей между этапами.
- Сохранение физических планов Spark (`explain`) для трёх таблиц: видно
  partition pruning, pushdown фильтров и колоночное отсечение.

#### Этап 5: Обучение модели (PySpark MLlib)
- Суррогатная модель скоринга детектора: RandomForestRegressor предсказывает
  итоговый `score` обнаружения по его признакам (геометрия bbox + отклики
  детектора logoness/objectness/text_score/margin).
- Train/test сплит 80/20 (seed=7), обработка пропусков (`text_score` заполняется
  нулём — отсутствие текстового отклика равносильно 0).
- Метрики считаются через JVM-агрегаты (RMSE/MAE/R²), без зависимости от
  Python-worker. Модель и метрики сохраняются в `output/training/`.

```python
assembler = VectorAssembler(inputCols=FEATURES, outputCol="features")
rf = RandomForestRegressor(labelCol="score", numTrees=50, maxDepth=12, seed=7)
model = Pipeline(stages=[assembler, rf]).fit(train)
```

### Ключевые технические решения
- **JVM-only ETL**: для обхода блокировки локальных сокетов (Python worker
  не может подключиться к драйверу) — все операции через JVM-источники, а
  обучение идёт на алгоритмах MLlib (они исполняются на JVM).
- **Spark 4.0.1** с Temurin JDK 17 (JBR Android Studio не совместим:
  отсутствует модуль `jdk.incubator.vector`).
- **winutils** (hadoop-3.3.5) для Hadoop-совместимости на Windows.

## 4. Обучение модели (20 баллов)

### 4.1 Исполняемая модель пайплайна (этап 5)

На корпусе из 40 884 обнаружений обучена **суррогатная модель скоринга**
(`RandomForestRegressor`, PySpark MLlib). Задача: по дешёвым признакам
кандидата предсказать итоговый `score` детектора, чтобы фильтровать ложные
срабатывания без повтора тяжёлого прогона нейросети (по сути дистилляция
скоринговой головы).

| Параметр | Значение |
|----------|----------|
| Алгоритм | RandomForestRegressor (50 деревьев, глубина 12) |
| Признаки | bbox_x/y/w/h/area, logoness, margin, objectness, text_score |
| Цель | `score` (итоговая уверенность детектора) |
| Сплит | 32 684 train / 8 200 test (seed=7) |
| **RMSE** | **0.078** |
| **MAE** | **0.056** |
| **R²** | **0.912** |

Важность признаков (модель опирается на отклики детектора, а не на геометрию):

| Признак | Важность |
|---------|----------|
| objectness | 0.559 |
| text_score | 0.239 |
| margin | 0.129 |
| logoness | 0.024 |
| геометрия bbox | < 0.012 каждый |

Артефакты: `output/training/model/` (модель MLlib),
`output/training/metrics.json`, `output/training/test_predictions/`.

### 4.2 Данные для моделей детекции (источник обучения)

Признаки и метки для этапа 5 приходят из реальных экспериментов детекции
логотипов, перенесённых в репозиторий:

- **Датасеты**: flickr47, logodet, qmul, negatives (FPR-калибровка).
- **Модели-продюсеры**: base_k3, ens_k1/k3/k5 и датасет-специфичные варианты.
- **Метрики качества детекции** (в витрине `metrics`): mAP@0.5, precision,
  recall и др. — собраны из 31 сводки экспериментов.

Результаты ETL (таблицы `annotations`, `predictions`, `metrics`) — основа для
визуализации и анализа качества моделей.

## 5. Ссылки (20 баллов)

| Ресурс | Описание |
|--------|----------|
| **Yandex Object Storage** | Архив Parquet-файлов: `python storage/upload_s3.py --bucket <name>` |
| **ClickHouse** | OLAP-таблицы: `storage/clickhouse_ddl.sql` + `storage/load_clickhouse.py` |
| **GitHub** | Репозиторий с кодом и данными (этот проект) |
| **Yandex DataSphere** | Запуск ETL в облаке (аналогичный пайплайн) |
| **Скриншот структуры** | `ls -R output/` — структура каталогов с размерами |
| **Анализ затрат** | Стоимость хранения: ~100 МБ в Object Storage ≈ 0.004 ₽/мес |

### Анализ затрат (Yandex Cloud)
| Ресурс | Объём | Стоимость/мес |
|--------|-------|---------------|
| Object Storage (standard) | 100 МБ | ~0.004 ₽ |
| ClickHouse (tiny) | 100 МБ | ~200 ₽ |
| DataSphere (8 GB, 4 vCPU) | 24 ч | ~10 ₽/ч |

### Удаление ресурсов
После завершения задания ресурсы Object Storage и DataSphere должны быть
удалены:
```bash
# Очистка бакета
aws s3 rm s3://<bucket>/ --recursive --endpoint-url https://storage.yandexcloud.net
# Удаление бакета
aws s3 rb s3://<bucket> --endpoint-url https://storage.yandexcloud.net
# Удаление DataSphere cluster
yc dataspaces cluster delete <cluster-id>
```

## 6. Презентация (5 баллов)

### Структура презентации (5-7 слайдов)

1. **Титульный** — название, автор, дисциплина
2. **Проблема и цель** — DAM-система, поиск по логотипам, проблема разнородных данных
3. **Архитектура ETL** — DAG-диаграмма (см. `output/dag.png`), 5 этапов
4. **Хранение** — XML/JSON/YAML → Parquet, сравнение сжатия, партиционирование
5. **Обработка** — PySpark, кеширование (0.50с → 0.13с), partition pruning
6. **Обучение модели** — RandomForest-суррогат скоринга: R²=0.912, RMSE=0.078
7. **Результаты и загрузка** — 25587 объектов, 40884 предсказаний, 280 метрик;
   ClickHouse (OLAP) + Object Storage (архив), затраты

### Скриншоты для презентации
- `output/dag.png` — DAG-диаграмма пайплайна
- `ls -R output/` — структура каталогов
- `cat output/training/metrics.json` — метрики обученной модели
- `clickhouse-client "SELECT count() FROM picvario.annotations"` — проверка загрузки

## Запуск

```bash
# 1. Setup (если нужно)
setup_windows.bat

# 2. Запуск ETL + обучение модели
python run_pipeline.py --stages 1,2,3,4,5

# 3. Загрузка в ClickHouse (если установлен)
python storage/load_clickhouse.py --ddl

# 4. Загрузка в Object Storage
python storage/upload_s3.py --bucket my-bucket
```

## Структура репозитория

```
.
├── configs/          # Константы датасетов
├── data/
│   ├── manifests/    # Манифесты датасетов (JSON)
│   ├── corpus/       # Предсказания детектора (18 JSON)
│   └── annotations/  # XML-аннотации (8503 файла)
├── experiments/      # 31 эксперимент (summary.json, README.md)
├── facts/            # 465 фактов из 3 YAML
├── pipelines/        # PySpark-этапы (stage1_xml.py ... stage5_train.py)
├── output/           # Результаты ETL (генерируются, не в git)
│   ├── annotations/  #   Parquet XML (snappy/gzip/zstd)
│   ├── predictions/  #   Parquet предсказаний
│   ├── metrics/      #   витрина метрик
│   ├── facts/        #   факты
│   ├── training/     #   модель MLlib + метрики
│   ├── plans/        #   физические планы Spark
│   ├── dag.png       #   DAG-диаграмма
│   └── report.json   #   сводка этапов
├── storage/          # ClickHouse DDL, загрузка в S3/ClickHouse
├── figures/          # иллюстрации
├── run_pipeline.py   # Точка входа
├── requirements.txt  # Python-зависимости
├── setup_windows.bat # Setup для Windows
└── .gitignore        # Исключения (рантаймы, тяжёлые данные)
```

## Требования

- Python 3.11–3.12
- Java 17 (Temurin JDK)
- PySpark 4.0.1
- (Опционально) ClickHouse client
