"""Стадия 00: инспекция OFF-дампа + смоук-тест фильтров из 06 (без Spark).

Зачем:
  1. HANDOVER §3 шаг 2 — посмотреть фактические поля ДО прогона Spark;
  2. HANDOVER §3 шаг 4 — замерить фактическую долю «страна + бренд + фото»
     вместо прогноза «5–15 тыс.»;
  3. проверить регекс-фильтры и построение URL из 06_openfoodfacts.py на
     реальном дампе, когда JDK/Spark ещё не подняты.

Важно: в JSONL-дампе НЕТ поля image_front_url (оно есть только в API).
Фронт-фото берётся из images.selected.front.<lang> и URL строится по тому же
правилу, что в 06_openfoodfacts.py (front_url_expr).

Прогон (можно на недокачанном дампе — хвост просто пропускается):
    python etl/00_probe_off_dump.py --max-lines 2000000
"""

from __future__ import annotations

import argparse
import gzip
import importlib.util
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from etl.common import load_brands_catalog, load_settings  # noqa: E402

DUMP = ROOT / "data" / "raw" / "openfoodfacts" / "products.jsonl.gz"


def open_dump(path: Path):
    """Открыть дамп по сигнатуре: gzip (.gz) или plain JSONL.

    Раньше всегда открывался gzip.open, из-за чего на распакованном срезе
    (products_africa.jsonl) читалось 0 строк без внятной ошибки.
    """
    with path.open("rb") as raw:
        magic = raw.read(2)
    if magic == b"\x1f\x8b":
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return path.open("rt", encoding="utf-8", errors="replace")


def load_off_module():
    """Загрузить etl/06_openfoodfacts.py (имя начинается с цифры — importlib).

    pyspark импортируется на уровне модуля, поэтому без JDK модуль не
    поднимется — в этом случае фильтры собираются локально (см. fallback).
    """
    path = ROOT / "etl" / "06_openfoodfacts.py"
    spec = importlib.util.spec_from_file_location("off06", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def code_to_path(code: str) -> str:
    """GTIN → путь 3/3/3/остаток (зеркало front_url_expr из 06)."""
    code = str(code)
    if len(code) < 13:
        code = code.rjust(13, "0")
    return "/".join([code[0:3], code[3:6], code[6:9], code[9:]])


def front_url(product: dict, img_size: int = 400) -> tuple[str | None, str | None]:
    """(url, uploader) фронт-фото продукта из images.selected.front."""
    imgs = product.get("images") or {}
    sel = imgs.get("selected") or {}
    front = sel.get("front") or {}
    if not isinstance(front, dict) or not front:
        return None, None
    lang, rev = "en", None
    if "en" in front:
        rev = (front["en"] or {}).get("rev")
    else:
        lang = sorted(front.keys())[0]
        rev = (front[lang] or {}).get("rev")
    if not rev:
        return None, None
    url = (
        f"https://images.openfoodfacts.org/images/products/"
        f"{code_to_path(product.get('code', ''))}/front_{lang}.{rev}.{img_size}.jpg"
    )
    uploaded = imgs.get("uploaded") or {}
    uploader = None
    if uploaded:
        first = uploaded.get("1") or next(iter(uploaded.values()), {})
        uploader = (first or {}).get("uploader")
    return url, uploader


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--max-lines",
        type=int,
        default=2_000_000,
        help="сколько строк дампа прочитать (0 = все)",
    )
    ap.add_argument("--show-samples", type=int, default=3)
    ap.add_argument("--dump", default=str(DUMP))
    ap.add_argument(
        "--check-urls",
        type=int,
        default=3,
        help="сколько построенных URL проверить HEAD-запросом",
    )
    args = ap.parse_args()

    settings = load_settings()
    off = settings["openfoodfacts"]
    img_size = int(off.get("image_size", 400))

    # фильтры — те же функции, что в проде; без JDK собираем локально
    rules = None
    try:
        mod = load_off_module()
        country_re = re.compile(mod._build_country_pattern(off["countries"]))
        catalog_df = load_brands_catalog()
        rules = mod._brand_rules(catalog_df.to_dict("records"))
        strip_prefix = mod._strip_tag_prefix
        print(f"фильтры импортированы из 06_openfoodfacts.py (правил: {len(rules)})")
    except Exception as exc:  # нет pyspark — повторяем правило локально
        print(f"06 не импортирован ({type(exc).__name__}: {exc}) — локальный fallback")
        country_re = re.compile("|".join(re.escape(c) for c in off["countries"]))
        pats = []
        for r in load_brands_catalog().to_dict("records"):
            if r.get("brand"):
                pats.append(re.escape(str(r["brand"])))
            al = str(r.get("aliases_regex", "") or "").strip()
            if al:
                pats.append(f"(?:{al})")
        brand_re = re.compile("(?i)" + "|".join(pats))

        def strip_prefix(t):
            return str(t).split(":")[-1].replace("-", " ").lower()

    def match_brand(raw, tags):
        """Канонический бренд по правилам каталога (как UDF в 06)."""
        parts = [str(raw or "").lower()] + [strip_prefix(t) for t in (tags or [])]
        hay = " || ".join(parts)
        if rules is None:
            return "ANY" if brand_re.search(hay) else None
        for pat, canon, deny in rules:
            if pat.search(hay):
                return None if (deny and deny.search(hay)) else canon
        return None

    catalog_df = load_brands_catalog()
    print(f"каталог брендов: {len(catalog_df)} строк")
    print(f"country_re: {country_re.pattern[:110]}")

    total = hit_country = hit_brand = hit_img = hit_all = 0
    brands_found: Counter[str] = Counter()
    countries_found: Counter[str] = Counter()
    samples: list[dict] = []
    url_candidates: list[str] = []
    skipped_tail = 0

    path = Path(args.dump)
    if not path.exists():
        raise SystemExit(f"нет дампа: {path}")

    with open_dump(path) as fh:
        lines = iter(fh)
        while True:
            if args.max_lines and total >= args.max_lines:
                break
            try:
                line = next(lines)
            except StopIteration:
                break
            except (EOFError, OSError):
                skipped_tail += 1  # недокачанный хвост gzip
                break
            line = line.strip()
            if not line:
                continue
            try:
                p = json.loads(line)
            except json.JSONDecodeError:
                skipped_tail += 1
                continue
            total += 1

            countries = p.get("countries") or ""
            by_country = bool(country_re.search(countries))

            tags = p.get("brands_tags") or []
            brands_raw = p.get("brands") or ""
            canon = match_brand(brands_raw, tags)
            by_brand = canon is not None

            url, uploader = front_url(p, img_size)
            by_img = url is not None

            hit_country += by_country
            hit_brand += by_brand
            hit_img += by_img
            if by_country and by_brand and by_img:
                hit_all += 1
                countries_found[countries] += 1
                brands_found[str(canon)] += 1
                url_candidates.append(url)
                if len(samples) < args.show_samples:
                    samples.append(
                        {
                            "code": p.get("code"),
                            "brands": brands_raw,
                            "brands_tags": tags,
                            "countries": countries,
                            "uploader": uploader,
                            "img": url[:88],
                        }
                    )

    def pct(n):
        return f"{n:,} ({100.0 * n / max(total, 1):.2f}%)".replace(",", " ")

    print("\n── Шаг 4: доли (прогноз был 5–15 тыс. packshots) ──")
    print(
        f"прочитано строк            : {total:,}".replace(",", " ")
        + (f"  (недокачанный хвост пропущен: {skipped_tail})" if skipped_tail else "")
    )
    print(f"нужная страна              : {pct(hit_country)}")
    print(f"бренд из каталога          : {pct(hit_brand)}")
    print(f"есть front-фото (images)   : {pct(hit_img)}")
    print(f"ВСЁ ВМЕСТЕ                 : {pct(hit_all)}")
    print(f"уникальных брендов в выборке: {len(brands_found)}")
    if total:
        proj = int(hit_all * 4_950_000 / total)
        print(f"проекция на весь дамп (~5 млн): {proj:,}".replace(",", " "))

    print("\n── Шаг 2: примеры записей, прошедших все фильтры ──")
    for s in samples:
        print(json.dumps(s, ensure_ascii=False))

    if countries_found:
        print("\nтоп стран:")
        for c, n in countries_found.most_common(10):
            print(f"  {n:5d}  {c[:66]}")
    if brands_found:
        print("топ брендов:")
        for b, n in brands_found.most_common(15):
            print(f"  {n:5d}  {b[:50]}")

    # проверка живости построенных URL
    if args.check_urls and url_candidates:
        print(f"\n── HEAD-проверка {min(args.check_urls, len(url_candidates))} URL ──")
        try:
            import requests

            s = requests.Session()
            s.headers["User-Agent"] = settings["collect"]["user_agent"]
            for u in url_candidates[: args.check_urls]:
                try:
                    r = s.head(u, timeout=30)
                    print(
                        f"  {r.status_code} {r.headers.get('Content-Length', '-'):>8} "
                        f"{r.headers.get('Content-Type', '-')}  {u[-58:]}"
                    )
                except Exception as exc:
                    print(f"  ERR {type(exc).__name__}  {u[-58:]}")
        except ImportError:
            print("  requests не установлен — пропущено")

    if skipped_tail:
        print("\nвнимание: дамп читался не до конца — доли extrapolированы по части")


if __name__ == "__main__":
    main()
