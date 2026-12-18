"""Загрузка логотипов-ассетов: Wikidata P154 -> raw/logo_assets (strict).

Источник: Wikidata (свойство P154 «logo image»), файлы — Wikimedia Commons.
Лицензия каждого файла проверяется через extmetadata по политике из
config/settings.yaml:
  strict   — PD-textlogo/CC0/PD сохраняются с commercial_ok=True;
  research — дополнительно CC BY-SA с commercial_ok=False.

Региональный сбор: континент организации определяется цепочкой
P495 (страна происхождения) -> P30 (континент). Каждый регион собирается
отдельным SPARQL-запросом со своим лимитом (--per-region-limit) — объём
данных регулируется и остаётся сбалансированным по регионам. Выход
партиционируется по регионам: logos/<region>/<brand>/.

Запуск:
    python synthesis/fetch_logo_assets.py --regions africa --per-region-limit 200
    python synthesis/fetch_logo_assets.py --regions all --per-region-limit 500
    python synthesis/fetch_logo_assets.py --countries Q258,Q1033,Q114
    python synthesis/fetch_logo_assets.py --regions africa --brand-catalog

Выход:
    data/raw/logo_assets/logos/<region>/<brand>/<file>.png
    data/raw/logo_assets/meta.parquet (+ meta.csv для просмотра)
"""

from __future__ import annotations

import argparse
import re
import sys
import time
import urllib.parse
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from etl.common import license_allowed, load_settings, normalize_license

SPARQL_ENDPOINT = "https://query.wikidata.org/sparql"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"

# Континенты Wikidata (P30) — регионы для партиционирования и лимитов
CONTINENTS = {
    "africa": "Q15",
    "europe": "Q46",
    "asia": "Q48",
    "north_america": "Q49",
    "south_america": "Q18",
    "oceania": "Q55643",
}

QUERY_TEMPLATE = """
SELECT ?item ?itemLabel ?logo ?country WHERE {{
  ?item wdt:P154 ?logo .
  {filters}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
}}
LIMIT {limit}
"""


def build_query(
    region_qid: str | None, country_qids: list[str] | None, limit: int
) -> str:
    """Важно: Blazegraph (движок Wikidata) не поддерживает property path
    в FILTER — проверено: FILTER(?item/wdt:P495/wdt:P30 = ...) всегда даёт 0.
    Поэтому регионы/страны задаются обычными тройными паттернами."""
    if region_qid:
        filters = f"?item wdt:P495 ?country .\n" f"  ?country wdt:P30 wd:{region_qid} ."
        if country_qids:
            inside = ", ".join(f"wd:{q}" for q in country_qids)
            filters += f"\n  FILTER(?country IN ({inside}))"
    elif country_qids:
        inside = ", ".join(f"wd:{q}" for q in country_qids)
        filters = (
            f"OPTIONAL {{ ?item wdt:P495 ?country . }}\n"
            f"  FILTER(?country IN ({inside}))"
        )
    else:
        filters = "OPTIONAL { ?item wdt:P495 ?country . }"
    return QUERY_TEMPLATE.format(filters=filters, limit=limit)


def run_sparql(query: str, session: requests.Session) -> list[dict]:
    r = session.post(
        SPARQL_ENDPOINT,
        data={"query": query, "format": "json"},
        headers={"Accept": "application/sparql-results+json"},
        timeout=180,
    )
    r.raise_for_status()
    return r.json()["results"]["bindings"]


def filename_from_uri(uri: str) -> str:
    """Special:FilePath/<Имя_файла.svg> -> Имя_файла.svg"""
    return urllib.parse.unquote(uri.rsplit("/", 1)[-1])


def commons_imageinfo(
    session: requests.Session, title: str, thumb_width: int
) -> dict | None:
    """imageinfo + extmetadata + thumburl (SVG конвертируется в PNG).

    TODO: объединить с аналогичной функцией etl/03_download_candidates.py —
    сейчас дублируется, чтобы скрипт оставался автономным.
    """
    params = {
        "action": "query",
        "format": "json",
        "prop": "imageinfo",
        "iiprop": "extmetadata|url|user",
        "iiurlwidth": str(thumb_width),
        "titles": f"File:{title}",
    }
    for attempt in range(3):
        try:
            r = session.get(COMMONS_API, params=params, timeout=20)
            if r.status_code == 429:
                time.sleep(int(r.headers.get("retry-after", 10)))
                continue
            pages = r.json()["query"]["pages"]
            infos = next(iter(pages.values())).get("imageinfo")
            return infos[0] if infos else None
        except (requests.RequestException, ValueError):
            time.sleep(2**attempt)
    return None


def sanitize(name: str) -> str:
    return re.sub(r"[^\w\-]+", "_", name).strip("_")[:80] or "brand"


def process_region(
    region: str,
    bindings: list[dict],
    settings: dict,
    session: requests.Session,
    catalog: set[str] | None,
    out_root: Path,
    thumb_width: int,
    throttle: float,
) -> list[dict]:
    rows: list[dict] = []
    for b in bindings:
        label = b.get("itemLabel", {}).get("value", "").strip()
        if not label or label.startswith("Q"):
            continue
        if catalog and label.lower() not in catalog:
            continue

        title = filename_from_uri(b["logo"]["value"])
        if Path(title).suffix.lower() not in (".svg", ".png", ".jpg", ".jpeg"):
            continue

        time.sleep(throttle)
        info = commons_imageinfo(session, title, thumb_width)
        if not info:
            rows.append(
                {
                    "brand": label,
                    "region": region,
                    "file": title,
                    "status": "no_imageinfo",
                }
            )
            continue

        ext = info.get("extmetadata") or {}
        lic = normalize_license((ext.get("LicenseShortName", {}) or {}).get("value"))
        allowed, commercial_ok = license_allowed(lic, settings)
        if not allowed:
            rows.append(
                {
                    "brand": label,
                    "region": region,
                    "file": title,
                    "license": lic,
                    "status": "rejected_license",
                }
            )
            continue

        url = info.get("thumburl") or info.get("url")
        try:
            r = session.get(url, timeout=60)
            r.raise_for_status()
        except requests.RequestException:
            rows.append(
                {
                    "brand": label,
                    "region": region,
                    "file": title,
                    "license": lic,
                    "status": "download_failed",
                }
            )
            continue

        out_dir = out_root / "logos" / region / sanitize(label)
        out_dir.mkdir(parents=True, exist_ok=True)
        # thumb отдаёт PNG даже для исходных SVG — расширение .png единообразно
        out = out_dir / f"{sanitize(Path(title).stem)}.png"
        out.write_bytes(r.content)

        rows.append(
            {
                "brand": label,
                "region": region,
                "qid": b["item"]["value"].rsplit("/", 1)[-1],
                "country": b.get("country", {}).get("value", ""),
                "file": str(out),
                "license": lic,
                "commercial_ok": commercial_ok,
                "author": re.sub(
                    r"<[^>]+>", "", (ext.get("Artist", {}) or {}).get("value", "")
                ),
                "source_url": info.get("descriptionurl", ""),
                "status": "ok",
            }
        )
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--regions",
        default="africa",
        help="africa,europe,asia,north_america,south_america,"
        "oceania или all; вперемешку через запятую",
    )
    ap.add_argument(
        "--countries",
        type=str,
        default=None,
        help="кастомные QID стран через запятую — вместо региона",
    )
    ap.add_argument(
        "--brand-catalog",
        action="store_true",
        help="дополнительно фильтровать по config/brands_catalog.csv",
    )
    ap.add_argument(
        "--per-region-limit",
        type=int,
        default=500,
        help="лимит организаций на регион (управляет объёмом)",
    )
    ap.add_argument("--thumb-width", type=int, default=512)
    ap.add_argument("--throttle", type=float, default=0.3)
    ap.add_argument("--out-dir", default="data/raw/logo_assets")
    args = ap.parse_args()

    settings = load_settings()
    session = requests.Session()
    session.headers["User-Agent"] = settings["collect"]["user_agent"]

    if args.countries:
        regions = {"custom": (None, [q.strip() for q in args.countries.split(",")])}
    else:
        wanted = (
            list(CONTINENTS)
            if args.regions.strip().lower() == "all"
            else [r.strip().lower() for r in args.regions.split(",")]
        )
        unknown = [r for r in wanted if r not in CONTINENTS]
        if unknown:
            raise SystemExit(
                f"неизвестные регионы: {unknown}; "
                f"доступны: {list(CONTINENTS)} + all"
            )
        regions = {r: (CONTINENTS[r], None) for r in wanted}

    catalog: set[str] | None = None
    if args.brand_catalog:
        from etl.common import load_brands_catalog

        catalog = {b.lower() for b in load_brands_catalog()["brand"]}

    out_root = Path(args.out_dir)
    all_rows: list[dict] = []

    for region, (region_qid, country_qids) in regions.items():
        query = build_query(region_qid, country_qids, args.per_region_limit)
        print(f"[{region}] SPARQL-запрос (лимит {args.per_region_limit})...")
        try:
            bindings = run_sparql(query, session)
        except requests.RequestException as e:
            print(f"[{region}] SPARQL не удался: {e}")
            continue
        print(f"[{region}] организаций с логотипом: {len(bindings)}")
        rows = process_region(
            region,
            bindings,
            settings,
            session,
            catalog,
            out_root,
            args.thumb_width,
            args.throttle,
        )
        ok = sum(r["status"] == "ok" for r in rows)
        print(f"[{region}] сохранено: {ok}")
        all_rows.extend(rows)

    df = pd.DataFrame(all_rows)
    out_root.mkdir(parents=True, exist_ok=True)
    try:
        df.to_parquet(out_root / "meta.parquet", index=False)
    except Exception as e:  # pyarrow может отсутствовать локально
        print(f"pyarrow недоступен ({type(e).__name__}) — сохранён только CSV")
    df.to_csv(out_root / "meta.csv", index=False)

    if len(df):
        print("\nИтог по регионам:")
        print(df[df.status == "ok"].groupby("region").size().to_string())
        print(f"\nстатусы: {df.status.value_counts().to_dict()}")
        strict_ok = int(((df.status == "ok") & df.commercial_ok.fillna(False)).sum())
        print(f"strict/commercial_ok: {strict_ok} из {int((df.status == 'ok').sum())}")


if __name__ == "__main__":
    main()
