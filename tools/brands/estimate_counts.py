#!/usr/bin/env python3
"""Оценка объёма датасета без скачивания: те же запросы и фильтры, что в коллекторе."""
import os
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from african_brands_collector import (  # noqa: E402
    BRANDS,
    HEADERS,
    MIN_RESOLUTION,
    OPENVERSE_API,
    THUMB_WIDTH,
    WIKI_API,
    get,
    license_is_commercial,
)

WIKI_QUERIES = ["{b} shop", "{b} store", "{b} building", "{b} Africa"]
OV_QUERIES = ["{b} store", "{b} shop", "{b} Africa"]
LIMIT = 30


def count_wikimedia(session, brand):
    seen = set()
    passed = 0
    total = 0
    for tpl in WIKI_QUERIES:
        if passed >= LIMIT:
            break
        params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": f"filetype:bitmap {tpl.format(b=brand)}",
            "gsrnamespace": 6,
            "gsrlimit": 20,
            "prop": "imageinfo",
            "iiprop": "url|extmetadata|size",
            "iiurlwidth": THUMB_WIDTH,
        }
        try:
            resp = get(session, WIKI_API, params)
            if resp.status_code != 200:
                continue
            pages = resp.json().get("query", {}).get("pages", {})
        except Exception:
            continue
        for pid, page in pages.items():
            if pid in seen:
                continue
            seen.add(pid)
            total += 1
            ii = (page.get("imageinfo") or [{}])[0]
            meta = ii.get("extmetadata", {})
            if not license_is_commercial(
                meta.get("License", {}).get("value", ""),
                meta.get("LicenseShortName", {}).get("value", ""),
            ):
                continue
            if not ii.get("thumburl"):
                continue
            w, h = ii.get("width") or 0, ii.get("height") or 0
            if w < MIN_RESOLUTION or h < MIN_RESOLUTION:
                continue
            passed += 1
        time.sleep(0.2)
    return min(passed, LIMIT), total


def count_openverse(session, brand):
    seen = set()
    passed = 0
    total = 0
    for tpl in OV_QUERIES:
        if passed >= LIMIT:
            break
        params = {"q": tpl.format(b=brand), "license_type": "commercial", "page_size": 20}
        try:
            resp = get(session, OPENVERSE_API, params)
            if resp.status_code != 200:
                continue
            results = resp.json().get("results", [])
        except Exception:
            continue
        for item in results:
            iid = item.get("id")
            if not iid or iid in seen:
                continue
            seen.add(iid)
            total += 1
            if not license_is_commercial(item.get("license", "")):
                continue
            w0, h0 = item.get("width") or 0, item.get("height") or 0
            if w0 and h0 and (w0 < MIN_RESOLUTION or h0 < MIN_RESOLUTION):
                continue
            if not (item.get("url") or item.get("thumbnail")):
                continue
            passed += 1
        time.sleep(0.5)
    return min(passed, LIMIT), total


def main():
    session = requests.Session()
    session.headers.update(HEADERS)
    total_wiki = total_ov = 0
    print(f"{'Brand':<16}{'Wiki':>6}{'/found':>9}{'Openverse':>11}{'/found':>9}")
    print("-" * 51)
    for brand in BRANDS:
        w, wf = count_wikimedia(session, brand)
        o, of = count_openverse(session, brand)
        total_wiki += w
        total_ov += o
        print(f"{brand:<16}{w:>6}{wf:>9}{o:>11}{of:>9}", flush=True)
    print("-" * 51)
    print(f"{'TOTAL':<16}{total_wiki:>6}{'':>9}{total_ov:>11}")
    print(f"Итого картинок: {total_wiki + total_ov}")


if __name__ == "__main__":
    main()
