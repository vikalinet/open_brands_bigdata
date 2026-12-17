# HANDOVER: OFF-слой (Open Food Facts) — шаги, скрипты, известные проблемы

> Для продолжения работы в новой сессии. Все пути — от корня
> `D:\luita\Projects\brand-monitoring` (актуальный статус — `README.md`,
> `reports/report.md`; этот файл — история работ по OFF-слою). Замеры в файле — 12.2026.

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

## 4. Статус фиксов `etl/06_openfoodfacts.py`

Все 6 проблем закрыты (проверено на реальном дампе 12.2026, 12.93 ГБ):

- [✅] `countries` — строка → `rlike`-паттерн (п.1). Формат: `"South Africa"`
      либо `"France, Germany, South Africa"`, иногда с префиксом `"en:South Africa"`;
- [✅] **ВАЖНОЕ ОТКРЫТИЕ: в JSONL-дампе поля `image_front_url` /
      `image_small_url` НЕТ** (0 из 400 000 проверенных строк) — они появляются
      только в API. В дампе фото лежат в `images.selected.front.<lang>`
      (поля `rev`, `imgid`). URL строится вручную в `front_url_expr()`:
      `https://images.openfoodfacts.org/images/products/<3>/<3>/<3>/<остаток>
      /front_<lang>.<rev>.<size>.jpg`, код дополняется нулями до 13 знаков.
      Проверено HEAD-запросами — HTTP 200 image/jpeg;
- [✅] Файловый маппинг по product code вместо `pdf.index < len(files)` (п.3);
- [✅] `brands` — строка, `brands_tags` — массив с префиксом региона
      (`xx:woolworths-food`). Двоеточие = недопустимое имя папки в Windows,
      поэтому имя класса берётся из каталога через `_brand_rules()`
      (алиасы + `deny_regex`, приоритет у длинных). `aliases_regex` в каталоге
      — ГОТОВЫЙ регекс `(FNB|First National Bank)`, резать его по `|` нельзя;
- [✅] Консервативно `commercial_ok=False`, автор фото сохраняется в
      `photo_uploader` (из `images.uploaded.<id>.uploader`) для атрибуции;
- [✅] `shuffle_partitions=64` + явная `StructType` (`off_schema()`) —
      без схемы Spark читал бы 13 ГБ дважды и раздул `images` в сотни полей.

Новое: `etl/00_probe_off_dump.py` — инспекция дампа и замер долей без Spark
(HANDOVER §3 шаги 2 и 4), работает на недокачанном файле.

Остаётся:
- [ ] прогнать `etl/06` на полном дампе (нужен JDK 17 — на машине Java нет);
- [ ] пер-photo лицензия из `images` (сейчас консервативно CC BY-SA).

## 5. Уроки замеров (не потерять)

- **OFF API отдаёт 503 при частых запросах** — API только для оценки объёмов,
  сбор всегда через JSONL-дамп (это же усиливает обоснование Spark);
- **Wikidata Blazegraph**: property path в `FILTER` молча даёт 0 — только
  тройные паттерны (см. `fetch_logo_assets.py:build_query`); тяжёлые `COUNT`
  по Европе/Азии — 504, объём регулируется `LIMIT`;
- вежливые заголовки обязательны: User-Agent из `settings.yaml`.

## 6. Окружение (Windows, локально) — состояние 12.2026

- Python 3.13.7, pandas, pyyaml, requests, **pyarrow**, **pyspark 4.0.1** — есть;
- **JDK 17 установлен** (Eclipse Temurin 17.0.21.1, winget):
  `C:\Program Files\Eclipse Adoptium\jdk-17.0.21.10002-hotspot`;
  `JAVA_HOME` и `PATH` прописаны установщиком на уровне машины, но в
  уже открытой сессии их нет — перед запуском:

  ```powershell
  $env:JAVA_HOME='C:\Program Files\Eclipse Adoptium\jdk-17.0.21.10002-hotspot'
  $env:PATH="$env:JAVA_HOME\bin;$env:PATH"
  $env:PYTHONIOENCODING='utf-8'
  $env:SPARK_LOCAL_IP='127.0.0.1'
  ```

- Spark local mode **работает**: читает JSONL, считает, фильтрует
  (проверено: 22 563 строки африканского сэмпла за ~2 мин);
- `data/` в git не попадает (`.gitignore`), ключи — в `.env` (по `.env.example`).

**Два ограничения Windows, найденных при тесте (в Linux их нет):**

1. **Python-worker Spark не поднимается** — `Python worker failed to connect
   back`: драйвер регистрируется как `host.docker.internal` (записан Docker
   Desktop в `C:\Windows\System32\drivers\etc\hosts`), а правило брандмауэра
   для `python.exe` требует admin. Поэтому в `etl/06` сознательно **нет UDF и
   `toPandas()`**: канонизация бренда — каскад `when()/rlike` (`brand_expr`),
   срез на скачивание — `collect()`. Это ещё и быстрее (не отключает
   оптимизатор Catalyst).
2. **Любая запись Spark'ом падает без `winutils.exe`**
   (`HADOOP_HOME and hadoop.home.dir are unset`) — и Parquet, и JSON.
   Чтение работает. Лечится `HADOOP_HOME` + `bin\winutils.exe` либо прогоном
   стадии в DataSphere (Linux, winutils не нужен).

Поэтому локально сейчас проверяется вся фильтрационная логика, а физическая
запись зон — только в облаке.

**Тестовые артефакты (gitignored):** `data/raw/openfoodfacts/products_africa.jsonl`
— 22 563 строки «африканские страны ИЛИ бренд из каталога», выгружено из
полного дампа; на нём `etl/06` даёт 14 009 → 715 → 124 → 122 (сходится с
независимым `etl/00_probe_off_dump.py`).

## 7. Что после OFF-слоя (порядок из PLAN.md)

1. Уличные фото: прогон `etl/01→04` по каталогу брендов (~полдня, дамп Commons);
2. `etl/07_open_images.py` (TODO): Unsplash/Pexels по каталогу;
3. `etl/05`: консолидация metadata.parquet + колонка `region`;
4. обучение `training/train_cls.py` (GPU-конфигурация DataSphere);
5. дашборды `analysis/dashboards.py`, отчёт по `reports/report_template.md`,
   затраты в `analysis/cost_report.md`, уборка ресурсов (скриншоты).
