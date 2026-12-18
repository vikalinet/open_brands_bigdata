"""Стадия 06: Open Food Facts — продуктовый домен (Spark + скачивание).

Вход:  OFF JSONL-дамп (openfoodfacts-products.jsonl.gz, ~13 ГБ, ~5 млн записей)
Выход: staged/off_meta/ (Parquet, партиции по brand) + raw/openfoodfacts/<brand>/

Что выяснено на реальном дампе (проверено 12.2026, etl/00_probe_off_dump.py):
  * поля image_front_url / image_small_url в JSONL-дампе НЕТ — они появляются
    только в API; в дампе фото лежат в images.selected.<view>.<lang>;
  * therefore URL front-фото СТРОИТСЯ вручную:
        https://images.openfoodfacts.org/images/products/<path>/front_<lang>.<rev>.<size>.jpg
    где <path> — код продукта, дополненный нулями до 13 знаков и разбитый
    на блоки 3/3/3/остаток (проверено HEAD-запросами: HTTP 200);
  * countries — строка "France, Germany, South Africa" → фильтр через rlike;
  * brands — строка, brands_tags — массив → фильтр по склейке обоих;
  * per-photo лицензии в дампе нет → консервативно commercial_ok=False,
    автор (uploaded.<id>.uploader) сохраняется для атрибуции.

Фиксы HANDOVER §4 закрыты; схема объявлена явно (пункт критерия «определение
схемы») — это ещё и ускоряет чтение 13-гигабайтного JSONL.
"""

from __future__ import annotations

import argparse
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests
from pyspark.sql import functions as F
from pyspark.sql.types import (
    ArrayType,
    MapType,
    StringType,
    StructField,
    StructType,
)
from pyspark.sql.window import Window

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from etl.common import load_brands_catalog, load_settings, zone  # noqa: E402
from etl.spark_session import get_spark  # noqa: E402

IMG_BASE = "https://images.openfoodfacts.org/images/products/"


# ── Схема (пункт критерия «определение схемы») ───────────────────────────────


def off_schema() -> StructType:
    """Явная схема нужных полей дампа.

    Указывать схему вместо inferSchema обязательно: inferSchema читал бы
    13 ГБ дважды, а авто-схема раздула бы images в сотни полей
    (upload-ид «1»…«40» и все языки).
    """
    rev_struct = StructType(
        [
            StructField("rev", StringType()),
            StructField("imgid", StringType()),
        ]
    )
    return StructType(
        [
            StructField("code", StringType()),
            StructField("brands", StringType()),
            StructField("brands_tags", ArrayType(StringType())),
            StructField("countries", StringType()),
            StructField("countries_tags", ArrayType(StringType())),
            StructField("image_front_url", StringType()),  # есть в API, нет в дампе
            StructField("image_small_url", StringType()),  # то же
            StructField(
                "images",
                StructType(
                    [
                        StructField(
                            "selected",
                            StructType(
                                [
                                    StructField(
                                        "front", MapType(StringType(), rev_struct)
                                    ),
                                ]
                            ),
                        ),
                        StructField(
                            "uploaded",
                            MapType(
                                StringType(),
                                StructType(
                                    [
                                        StructField("uploader", StringType()),
                                    ]
                                ),
                            ),
                        ),
                    ]
                ),
            ),
        ]
    )


# ── Построение URL front-фото из images.selected.front ───────────────────────


def front_url_expr(img_size: int = 400):
    """Колонка со ссылкой на фото упаковки (или None, если front-фото нет)."""
    front = F.col("images.selected.front")
    lang = F.when(front.getItem("en").isNotNull(), F.lit("en")).otherwise(
        F.element_at(F.map_keys(front), 1)
    )
    rev = F.coalesce(
        front.getItem("en").getField("rev"),
        F.element_at(F.map_values(front), 1).getField("rev"),
    )
    # код → путь: GTIN дополняем нулями до 13 знаков, режем 3/3/3/остаток
    code = F.when(F.length("code") >= 13, F.col("code")).otherwise(
        F.lpad(F.col("code"), 13, "0")
    )
    path = F.concat_ws(
        "/",
        F.substring(code, 1, 3),
        F.substring(code, 4, 3),
        F.substring(code, 7, 3),
        F.substring(code, 10, F.length(code) - 9),
    )
    return F.concat(
        F.lit(IMG_BASE),
        path,
        F.lit("/front_"),
        lang,
        F.lit("."),
        rev,
        F.lit(f".{img_size}.jpg"),
    )


# ── Каталог брендов → регекс и канонические имена ────────────────────────────


def _build_country_pattern(countries: list[str]) -> str:
    """Регекс для countries-строки (HANDOVER §4, п.1)."""
    return "|".join(re.escape(c) for c in countries)


def _catalog_rows(catalog) -> list:
    return list(catalog) if not isinstance(catalog, dict) else list(catalog.values())


def _s(value) -> str:
    """Значение ячейки каталога → строка.

    pandas читает пустые CSV-ячейки как NaN (float), а NaN — truthy:
    `str(nan)` дало бы deny-паттерн «nan» и отсекло ВСЕ записи. Поэтому
    пустые/нечисловые значения приводим к "".
    """
    if value is None:
        return ""
    if isinstance(value, float) and value != value:  # NaN
        return ""
    return str(value).strip()


def _build_brand_patterns(catalog) -> str:
    """Регекс-предфильтр «бренд или алиас» (HANDOVER §4, п.4), case-insensitive.

    ВНИМАНИЕ: aliases_regex в каталоге — УЖЕ готовый регекс (например
    «(FNB|First National Bank)»), поэтому его НЕЛЬЗЯ резать по «|» —
    скобки ломаются. Берём строку целиком как (?:…)-альтернативу.
    """
    parts: list[str] = []
    for b in _catalog_rows(catalog):
        if isinstance(b, dict):
            name = _s(b.get("brand"))
            if name:
                parts.append(re.escape(name))
            al = _s(b.get("aliases_regex"))
            if al:
                parts.append(f"(?:{al})")
        elif _s(b):
            parts.append(re.escape(_s(b)))
    if not parts:
        raise ValueError(
            "каталог брендов пуст — фильтр соберёт всё; "
            "проверьте config/brands_catalog.csv"
        )
    raw = "(?i)" + "|".join(parts)
    try:  # битый алиас-регекс иначе уронит весь прогон на анализе
        re.compile(raw)
    except re.error as exc:
        raise ValueError(f"битый aliases_regex в каталоге брендов: {exc}") from exc
    return raw


def _safe_name(name: str) -> str:
    """Имя бренда → безопасное имя папки/класса (Windows-совместимо)."""
    return re.sub(r"[^\w.\-]+", "_", name.strip()).strip("_") or "unknown"


def _strip_tag_prefix(tag: str) -> str:
    """Срезает языковой/региональный префикс OFF: 'xx:woolworths-food' →
    'woolworths food', 'en:south-africa' → 'south africa'."""
    tag = str(tag).split(":")[-1]
    return tag.replace("-", " ").strip().lower()


def _compile(pattern: str, src: str) -> re.Pattern:
    """Компиляция с границами слова; понятная ошибка на битом регексе."""
    try:
        return re.compile(f"(?i)(?<!\\w)(?:{pattern})(?!\\w)")
    except re.error as exc:
        raise ValueError(f"битый регекс '{src}': {exc}") from exc


def _brand_rules(catalog) -> list[tuple[re.Pattern, str, re.Pattern | None]]:
    """[(регекс, канон, deny-регекс)] по каталогу — точная канонизация бренда.

    Правила нужны, а не только rlike-предфильтр: в OFF «WOOLWORTHS FOOD» и тег
    «xx:woolworths-food» должны попасть в ОДИН класс Woolworths, а не в класс с
    сырым тегом (двоеточие в теге — недопустимое имя папки в Windows).
    Сортировка по убыванию длины: «First National Bank» важнее «FNB».
    deny_regex отбраковывает ложные срабатывания (Shoprite USA и т.п.).
    """
    triples: list[tuple[str, str, str]] = []
    for b in _catalog_rows(catalog):
        if isinstance(b, dict):
            name = _s(b.get("brand"))
            if not name:
                continue
            canon = _safe_name(name)
            deny = _s(b.get("deny_regex"))
            triples.append((re.escape(name), canon, deny))
            al = _s(b.get("aliases_regex"))
            if al and al.lower() != name.lower():
                triples.append((al, canon, deny))
        elif _s(b):
            name = _s(b)
            triples.append((re.escape(name), _safe_name(name), ""))
    triples.sort(key=lambda t: len(t[0]), reverse=True)
    rules = [
        (_compile(pat, pat), canon, _compile(deny, f"deny:{canon}") if deny else None)
        for pat, canon, deny in triples
    ]
    if not rules:
        raise ValueError("каталог брендов пуст — проверьте config/brands_catalog.csv")
    return rules


def _tags_clean_expr(col_name: str = "brands_tags"):
    """brands_tags → чистая строка для поиска: 'xx:woolworths-food' →
    'woolworths food'. Делается на стороне Spark (без Python UDF)."""
    tags = F.coalesce(F.col(col_name), F.array())
    cleaned = F.transform(
        tags,
        lambda t: F.regexp_replace(
            F.element_at(F.split(t, F.lit(":")), F.lit(-1)), F.lit("-"), F.lit(" ")
        ),
    )
    return F.lower(F.concat_ws(" ; ", cleaned))


def brand_expr(rules) -> "F.Column":
    """Каскад when() → каноническое имя бренда по правилам каталога.

    Реализовано выражениями Spark, а НЕ Python UDF: UDF выключает оптимизатор
    Catalyst, не сериализуется в local mode на Windows (падает с
    "Python worker failed to connect back") и тормозит на 10⁶ строк.
    Правила идут в порядке убывания длины алиаса, поэтому when() сам
    обеспечивает приоритет «First National Bank» > «FNB».
    """
    hay = F.concat_ws(
        " || ", F.lower(F.coalesce(F.col("brands"), F.lit(""))), _tags_clean_expr()
    )
    expr = None
    for pat, canon, deny in rules:
        cond = hay.rlike(pat.pattern)
        if deny is not None:
            cond = cond & ~hay.rlike(deny.pattern)
        expr = (
            F.when(cond, F.lit(canon))
            if expr is None
            else expr.when(cond, F.lit(canon))
        )
    return expr.otherwise(F.lit(None)) if expr is not None else F.lit(None)


# ── Скачивание ───────────────────────────────────────────────────────────────


def _download_one(job):
    """Скачать одно фото. Возвращает (code, path|None)."""
    session, out_root, code, brand, url = job
    if not url or not brand:
        return code, None
    out_dir = Path(out_root) / brand
    out_dir.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^\w.-]", "_", str(code))
    target = out_dir / f"{safe}.jpg"
    if target.exists() and target.stat().st_size > 0:
        return code, str(target)
    try:
        r = session.get(url, timeout=60)
        r.raise_for_status()
        target.write_bytes(r.content)
        return code, str(target)
    except requests.RequestException:
        return code, None


# ── Основная функция ─────────────────────────────────────────────────────────


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", default="data/raw/openfoodfacts/products.jsonl.gz")
    ap.add_argument(
        "--limit-total",
        type=int,
        default=0,
        help="обрезать выборку до N записей (тестовый прогон)",
    )
    ap.add_argument(
        "--no-download",
        action="store_true",
        help="только отфильтровать и записать Parquet",
    )
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument(
        "--count-stages",
        action="store_true",
        help="count sizes after each stage (each count = full scan of the 13 GB dump;"
        "enable only when the ETL report needs the numbers)",
    )
    ap.add_argument(
        "--any-country",
        action="store_true",
        help="skip country filter (global brand catalog slice)",
    )
    ap.add_argument(
        "--count-only",
        action="store_true",
        help="count only: no parquet write (needs winutils on Windows)",
    )
    args = ap.parse_args()

    settings = load_settings()
    off = settings["openfoodfacts"]
    img_size = int(off.get("image_size", 400))
    spark = get_spark(settings, "06-openfoodfacts")

    raw_off = zone(settings, "raw_off")
    staged_off = zone(settings, "staged_off")

    def stage_count(frame, label):
        """Размер стадии — только по флагу: каждый count пересчитывает дамп."""
        if not args.count_stages:
            return None
        n = frame.count()
        print(f"  {label}: {n:,}".replace(",", " "))
        return n

    print(f"читаем дамп: {args.dump}")
    df = spark.read.schema(off_schema()).json(args.dump)
    stage_count(df, "строк в дампе")

    # 1. страны — строка, фильтр через rlike (HANDOVER §4, п.1)
    if not args.any_country:
        country_re = _build_country_pattern(off["countries"])
        df = df.where(F.col("countries").rlike(country_re))
        stage_count(df, "прошли фильтр стран")
    else:
        print("any-country: country filter skipped")

    # 4. бренд: brands (строка) + brands_tags (массив) → предфильтр по склейке
    catalog_df = load_brands_catalog()
    brand_re = _build_brand_patterns(catalog_df.to_dict("records"))

    tags_str = F.concat_ws(" ; ", F.coalesce(F.col("brands_tags"), F.array()))
    haystack = F.concat_ws(" || ", F.coalesce(F.col("brands"), F.lit("")), tags_str)
    df = df.where(haystack.rlike(brand_re))
    stage_count(df, "прошли предфильтр каталога брендов")

    # 2. URL front-фото строим из images (в дампе image_front_url нет)
    df = df.withColumn("image_url", front_url_expr(img_size))
    df = df.where(F.col("image_url").isNotNull() & F.col("code").isNotNull())
    stage_count(df, "есть front-фото")

    # каноническое имя бренда (п.3 HANDOVER): правила каталога вместо сырого
    # тега OFF. В теге есть префикс 'xx:' (невалидное имя папки в Windows),
    # и «WOOLWORTHS FOOD» обязано попасть в тот же класс, что «Woolworths».
    df = df.withColumn("brand", brand_expr(_brand_rules(catalog_df.to_dict("records"))))
    df = df.where(F.col("brand").isNotNull())
    stage_count(df, "канонический бренд присвоен")

    # автор фото для атрибуции (первый загруженный снимок)
    df = df.withColumn(
        "photo_uploader",
        F.element_at(F.map_values(F.col("images.uploaded")), 1).getField("uploader"),
    )

    keep = [
        "code",
        "brand",
        "brands",
        "brands_tags",
        "countries",
        "image_url",
        "photo_uploader",
    ]

    # 6. балансировка: не более max_per_brand на бренд (п.6 HANDOVER)
    w = Window.partitionBy("brand").orderBy(F.rand(seed=42))
    df = (
        df.withColumn("rn", F.row_number().over(w))
        .where(F.col("rn") <= int(off["max_per_brand"]))
        .drop("rn")
    )

    if args.limit_total:
        df = df.orderBy(F.rand(seed=7)).limit(args.limit_total)

    # 5. лицензия: per-photo лицензии в дампе нет → консервативно research
    df = (
        df.withColumn("license", F.lit("ODbL (данные) + фото CC BY-SA (per-photo нет)"))
        .withColumn("commercial_ok", F.lit(False))
        .withColumn("domain", F.lit("product"))
        .select(keep + ["license", "commercial_ok", "domain"])
        .cache()
    )

    n_final = df.count()
    n_brands = df.select("brand").distinct().count()
    if args.count_only:
        print(f"count-only: rows={n_final} brands={n_brands}")
        spark.stop()
        return
    df.write.mode("overwrite").partitionBy("brand").parquet(staged_off)
    print(f"в выборке: продуктов={n_final:,} брендов={n_brands}".replace(",", " "))
    print(f"Parquet: {staged_off}")

    if args.no_download:
        print("--no-download: скачивание пропущено")
        spark.stop()
        return

    # 3. скачивание: маппинг code → файл (не positional, как было в заглушке).
    #    collect() вместо toPandas(): toPandas() поднимает Python-worker,
    #    который на Windows блокируется брандмауэром без admin-правила.
    #    Здесь это ещё и экономнее — на driver едут только 3 узкие колонки.
    rows = df.select("code", "brand", "image_url").collect()
    session = requests.Session()
    session.headers["User-Agent"] = settings["collect"]["user_agent"]

    jobs = [(session, raw_off, r.code, r.brand, r.image_url) for r in rows]
    with ThreadPoolExecutor(args.workers) as pool:
        results = dict(pool.map(_download_one, jobs))

    downloaded = [
        {"code": r.code, "brand": r.brand, "file": results[r.code]}
        for r in rows
        if results.get(r.code)
    ]
    pd.DataFrame(downloaded).to_parquet(
        "data/staged/off_downloaded.parquet", index=False
    )

    print(f"скачано фото: {len(downloaded):,} из {len(rows):,}".replace(",", " "))
    print("метаданные скачанного: data/staged/off_downloaded.parquet")
    spark.stop()


if __name__ == "__main__":
    main()
