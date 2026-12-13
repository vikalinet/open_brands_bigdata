-- ClickHouse DDL для витрины данных ETL-пайплайна
-- Учебное задание: «Большие данные»
--
-- Применение:
--   clickhouse-client --query "$(cat storage/clickhouse_ddl.sql)"
--   или по одной команде через clickhouse-client --multiquery

CREATE DATABASE IF NOT EXISTS picvario;

-- 1. Аннотации (этап 1: XML Pascal VOC → Parquet → ClickHouse)
CREATE TABLE IF NOT EXISTS picvario.annotations
(
    image_file   String,
    domain       LowCardinality(String),
    brand        LowCardinality(String),
    object_name  LowCardinality(String),
    xmin         Float32,
    ymin         Float32,
    xmax         Float32,
    ymax         Float32,
    width        UInt16,
    height       UInt16,
    depth        UInt8,
    is_difficult UInt8,
    is_truncated UInt8,
    pose         LowCardinality(String)
)
ENGINE = MergeTree
PARTITION BY domain
ORDER BY (domain, brand, image_file)
SETTINGS index_granularity = 8192;

-- 2. Предсказания детектора (этап 2: JSON → Parquet → ClickHouse)
CREATE TABLE IF NOT EXISTS picvario.predictions
(
    dataset      LowCardinality(String),
    model        LowCardinality(String),
    image_file   String,
    brand        LowCardinality(String),
    confidence   Float32,
    xmin         Float32,
    ymin         Float32,
    xmax         Float32,
    ymax         Float32
)
ENGINE = MergeTree
PARTITION BY dataset
ORDER BY (dataset, model, image_file)
SETTINGS index_granularity = 8192;

-- 3. Метрики экспериментов (этап 3: summary.json → Parquet → ClickHouse)
CREATE TABLE IF NOT EXISTS picvario.metrics
(
    domain       LowCardinality(String),
    object_type  LowCardinality(String),
    object_id    String,
    metric       LowCardinality(String),
    value        Float64,
    kind         LowCardinality(String),
    status       LowCardinality(String)
)
ENGINE = MergeTree
PARTITION BY domain
ORDER BY (domain, object_id, metric)
SETTINGS index_granularity = 8192;

-- 4. Факты (этап 3: YAML → Parquet → ClickHouse)
CREATE TABLE IF NOT EXISTS picvario.facts
(
    domain           LowCardinality(String),
    fact_id          String,
    kind             LowCardinality(String),
    statement        String,
    value            Nullable(Float64),
    unit             LowCardinality(String),
    status           LowCardinality(String),
    source           String,
    scope            String,
    limitation_count UInt16,
    report_sections  String
)
ENGINE = MergeTree
PARTITION BY domain
ORDER BY (domain, fact_id)
SETTINGS index_granularity = 8192;

-- 5. Материализованная view: сводка по домену и бренду
CREATE TABLE IF NOT EXISTS picvario.brand_summary
(
    domain        LowCardinality(String),
    brand         LowCardinality(String),
    image_count   AggregateFunction(uniq, String),
    object_count  AggregateFunction(count, UInt64),
    avg_area      AggregateFunction(avg, Float32)
)
ENGINE = AggregatingMergeTree
PARTITION BY domain
ORDER BY (domain, brand)
SETTINGS index_granularity = 8192;

-- Заполнение brand_summary из annotations
INSERT INTO picvario.brand_summary
SELECT
    domain,
    brand,
    uniqState(image_file)            AS image_count,
    countState(CAST(1 AS UInt64))   AS object_count,
    avgState((xmax - xmin) * (ymax - ymin)) AS avg_area
FROM picvario.annotations
GROUP BY domain, brand;

-- Представление для удобного чтения итогов
CREATE VIEW IF NOT EXISTS picvario.v_brand_summary AS
SELECT
    domain,
    brand,
    uniqMerge(image_count)  AS unique_images,
    countMerge(object_count) AS total_objects,
    avgMerge(avg_area)      AS mean_bbox_area
FROM picvario.brand_summary
GROUP BY domain, brand;
