"""Стадия 03: проверка лицензий через Commons API + скачивание кандидатов.

Вход:  staged/candidates_meta/ + config/settings.yaml (license.mode!)
Выход: raw/candidates/<brand>/*.jpg + staged/candidates_meta_enriched/

Политика лицензий (критично для коммерческого использования):
  strict   — только CC0/PD/PDM/PD BY-лицензии, commercial_ok=True;
  research — дополнительно CC BY-SA, помечается commercial_ok=False.
NC/ND отсекаются всегда. Атрибуция (author/source_url) сохраняется.

TODO: переиспользовать логику collect_v2.py (tools/brands) — нормализация
лицензий, thumburl-скачивание, ретраи на 429, User-Agent.
"""
from __future__ import annotations

import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from etl.common import license_allowed, load_settings, normalize_license

API = "https://commons.wikimedia.org/w/api.php"


def fetch_imageinfo(session: requests.Session, file_title: str) -> dict | None:
    """imageinfo + extmetadata: лицензия, автор, размеры, thumburl."""
    params = {
        "action": "query", "format": "json", "prop": "imageinfo",
        "iiprop": "extmetadata|url|user", "iiurlwidth": "1024",
        "titles": file_title,
    }
    for attempt in range(3):
        try:
            r = session.get(API, params=params, timeout=20)
            if r.status_code == 429:
                time.sleep(int(r.headers.get("retry-after", 5)))
                continue
            pages = r.json()["query"]["pages"]
            return next(iter(pages.values())).get("imageinfo", [None])[0]
        except requests.RequestException:
            time.sleep(2**attempt)
    return None


def process_candidate(args) -> dict | None:
    settings, file_title, brand = args
    session = requests.Session()
    session.headers["User-Agent"] = settings["collect"]["user_agent"]

    info = fetch_imageinfo(session, f"File:{file_title}")
    if not info:
        return None

    ext = (info.get("extmetadata") or {})
    lic_raw = (ext.get("LicenseShortName", {}) or {}).get("value")
    lic = normalize_license(lic_raw)
    allowed, commercial_ok = license_allowed(lic, settings)
    if not allowed:
        return {"file": file_title, "brand": brand, "license": lic,
                "status": "rejected_license"}

    # скачивание через thumburl (обход 403 upload.wikimedia.org, как в collect_v2)
    url = info.get("thumburl") or info.get("url")
    out_dir = Path("data/raw/candidates") / brand
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{file_title}"
    try:
        img = session.get(url, timeout=60)
        img.raise_for_status()
        out.write_bytes(img.content)
    except requests.RequestException:
        return {"file": file_title, "brand": brand, "license": lic,
                "status": "download_failed"}

    return {
        "file": str(out), "brand": brand, "license": lic,
        "commercial_ok": commercial_ok,
        "author": (ext.get("Artist", {}) or {}).get("value", ""),
        "source_url": info.get("descriptionurl", ""),
        "width": info.get("width"), "height": info.get("height"),
        "status": "ok",
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit-per-brand", type=int, default=None)
    ap.add_argument("--workers", type=int, default=4)  # вежливый троттлинг к API
    args = ap.parse_args()

    settings = load_settings()

    import pandas as pd
    cands = pd.read_parquet("data/staged/candidates_meta")
    if args.limit_per_brand:
        cands = cands.groupby("brand", group_keys=False).head(args.limit_per_brand)

    jobs = [(settings, row.img_name, row.brand) for row in cands.itertuples()]
    results = []
    with ThreadPoolExecutor(args.workers) as pool:
        for res in pool.map(process_candidate, jobs):
            if res:
                results.append(res)

    pd.DataFrame(results).to_parquet(
        "data/staged/candidates_meta_enriched.parquet", index=False
    )
    ok = sum(r["status"] == "ok" for r in results)
    print(f"скачано: {ok} / {len(jobs)}")


if __name__ == "__main__":
    main()
