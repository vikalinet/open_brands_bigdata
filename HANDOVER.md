# HANDOVER: OFF-слой (Open Food Facts) — шаги, скрипты, известные проблемы

> Для продолжения работы в новой сессии. Все пути — от корня
> `D:\projects\Logo\brand-monitoring`. Замеры в файле — 12.2026.

## 1. Текущее состояние проекта

**Готово и проверено:**
- скелет репо: `PLAN.md`, `README.md`, `etl/`, `synthesis/`, `training/`,
  `analysis/`, `reports/`, `config/settings.yaml`, `docs/open_data_sources.md`;
- легаси-наработки внутри репо: `tools/brands/` (23 скрипта сбора с
  OCR-гейтом), `data/raw/legacy_african_brands_ocr/` (440 файлов, 53 бренда,
  `metadata_licenses.csv` — лицензии и атрибуция), история итераций —
  `docs/STATUS_legacy.md`;
- `synthesis/fetch_logo_assets.py` — рабочий, прогнан: Африка → 188 организаций,
  **110 логотипов скачано** (все strict: PD/CC0), 51 отсечён лицензией;
  результат: `data/raw/logo_assets/` (в git не попадает);
- заявка на проект: `reports/application_form.md` (базовый объём: OFF-packshots
  ~15 тыс. + уличные фото ~8 тыс. ≈ 4,3–4,5 ГБ; логотипы/синтетика/глобальный
  срез — TODO).

**Замеры (API/SPARQL, 12.2026):** OFF глобально **4 949 357 продуктов**;
ЮАР 10 828; Кения 806; Нигерия ~1–3 тыс. (API отдал 503 — см. §5);
Wikidata P154: 167 тыс. глобально / 188 Африка; дамп Commons ~110 млн строк.

**Целевой объём OFF-слоя:** африканский срез ~13–20 тыс. записей, из них с
брендом и фото — замерить при первом прогоне (прогноз 5–15 тыс. packshots).

## 2. Скрипты OFF-слоя

| Файл | Роль |
|---|---|
| `etl/06_openfoodfacts.py` | главный: Spark-фильтрация дампа + скачивание фото |
| `etl/common.py` | зоны хранения (`zone()`), лицензии (`license_allowed`), S3 |
| `etl/spark_session.py` | Spark-сессия (local / Dataproc), Parquet+ZSTD |
| `config/settings.yaml` | блок `openfoodfacts:` — страны, лимиты, URL дампа |
| `data/raw/openfoodfacts/products.jsonl.gz` | куда класть дамп (gitignored) |

## 3. Шаги по порядку

### Шаг 1 — скачать дамп (~10–15 ГБ, 20–60 мин)

```powershell
# из корня brand-monitoring
New-Item -ItemType Directory -Force data\raw\openfoodfacts
curl.exe -L -o data\raw\openfoodfacts\products.jsonl.gz `
  https://world.openfoodfacts.org/data/openfoodfacts-products.jsonl.gz
```

### Шаг 2 — инспекция дампа (обязательно перед прогоном!)

Проверить фактические поля: есть ли `image_front_url` (или только `images`),
формат `countries` (строка вида `en:South Africa,en:France`), `brands`/`brands_tags`:

```powershell
python -c "import gzip,json; [print(json.dumps({k: str(v)[:80] for k,v in json.loads(l).items() if k in ('code','brands','brands_tags','countries','image_front_url','images')}, ensure_ascii=False)) for _,l in zip(range(3), gzip.open(r'data\raw\openfoodfacts\products.jsonl.gz','rt',encoding='utf-8'))]"
```

Результат шага决定, как чинить фильтры в §4 (формат полей в дампах OFF
меняется между версиями).

### Шаг 3 — поправить `etl/06_openfoodfacts.py` (см. §4), затем прогон

Требуется JDK для локального Spark (см. §6). Прогон:

```powershell
$env:PYTHONIOENCODING='utf-8'
python etl\06_openfoodfacts.py
```

Ожидание: фильтрация ~5 млн записей 15–40 мин (local mode); скачивание
~10–15 тыс. фото — 1–2 ч (8 потоков, вежливый троттлинг).
Выход: `data/staged/off_meta*` (Parquet) + `data/raw/openfoodfacts/<brand>/`.

### Шаг 4 — замерить долю бренд+фото

Сколько строк имело одновременно `brands` и фото — записать фактическое число
в `docs/open_data_sources.md` (раздел A) вместо прогноза «5–15 тыс.»,
и уточнить итоговый объём датасета в `reports/application_form.md`
(если сильно отличается от ~2,2 ГБ packshots).

### Шаг 5 — (позже, в облаке)

При переносе в Yandex: зоны в Object Storage (`BM_STORAGE=s3` в `.env`,
ключи `AWS_ACCESS_KEY_ID/SECRET`), прогон повторить в DataSphere; финальный
распределённый прогон — Data Processing (сроки/цены в `analysis/cost_estimate.md`).

## 4. Известные проблемы `etl/06_openfoodfacts.py` (чек-лист фиксов)

Скрипт — заготовка, перед запуском поправить:

1. **Фильтр стран не сработает**: сейчас `array_contains(lit-массив, col)`,
   а `countries` — строка `en:South Africa,en:France`. Заменить на:

   ```python
   import re
   pattern = "|".join(re.escape(c) for c in settings["openfoodfacts"]["countries"])
   df = df.where(F.col("countries").rlike(pattern))
   ```

2. **`image_front_url` может отсутствовать в дампе** — тогда строить URL из
   `images` (ключи `front_*`, поле `imgid`) или взять `image_small_url`.
   Решение зависит от шага 2 §3.
3. **Маппинг файлов сломан**: `pdf[pdf.index < len(files)]` — заглушка;
   собрать словарь `brand -> [files]` из результатов `fetch()` напрямую.
4. **Бренды**: поле `brands` может содержать несколько брендов через запятую;
   надёжнее фильтровать по `brands_tags` (теги) или сначала `split(",")`.
5. **Лицензии фото**: в дампе нет per-photo лицензии; консервативно помечать
   CC BY-SA (`commercial_ok=False`), TODO — вытащить атрибуцию из `images`.
6. **Окно-балансировка** (`row_number().over(Window...)` по `brand`) —
   работает, но проверить shuffle-партиции при 5 млн строк
   (`spark.sql.shuffle.partitions=64` в settings).

## 5. Уроки замеров (не потерять)

- **OFF API отдаёт 503 при частых запросах** — API только для оценки объёмов,
  сбор всегда через JSONL-дамп (это же усиливает обоснование Spark);
- **Wikidata Blazegraph**: property path в `FILTER` молча даёт 0 — только
  тройные паттерны (см. `fetch_logo_assets.py:build_query`); тяжёлые `COUNT`
  по Европе/Азии — 504, объём регулируется `LIMIT`;
- вежливые заголовки обязательны: User-Agent из `settings.yaml`.

## 6. Окружение (Windows, локально)

- Python 3.14 (`pythoncore-3.14-64`), pandas 3.1.2, pyyaml, requests — есть;
- pyarrow приехал с pandas 3.x (parquet сохраняется);
- ** pyspark не установлен** — `pip install pyspark` (~минута);
- **для Spark нужен JDK 17** (например, Eclipse Temurin): установить,
  проверить `java -version`; иначе local mode не стартует;
- кириллица в консоли: перед запуском `$env:PYTHONIOENCODING='utf-8'`;
- `data/` в git не попадает (`.gitignore`), ключи — в `.env` (по `.env.example`).

## 7. Что после OFF-слоя (порядок из PLAN.md)

1. Уличные фото: прогон `etl/01→04` по каталогу брендов (~полдня, дамп Commons);
2. `etl/07_open_images.py` (TODO): Unsplash/Pexels по каталогу;
3. `etl/05`: консолидация metadata.parquet + колонка `region`;
4. обучение `training/train_cls.py` (GPU-конфигурация DataSphere);
5. дашборды `analysis/dashboards.py`, отчёт по `reports/report_template.md`,
   затраты в `analysis/cost_report.md`, уборка ресурсов (скриншоты).
