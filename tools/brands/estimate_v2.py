#!/usr/bin/env python3
"""Оценка объёма датасета при строгом поиске (intitle + правила), без скачивания."""

import os
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from african_brands_collector import license_is_commercial  # noqa: E402
from brand_filters import is_relevant  # noqa: E402

h = {
    "User-Agent": "AfricanBrandDatasetCollector/1.0 (commercial-research; logo.ai@yandex.ru)"
}
s = requests.Session()
s.headers.update(h)

# Подсказки по стране/региону — чтобы отсечь одноимённые неафриканские сети.
HINTS = {
    "MTN": "Africa",
    "Safaricom": "Kenya",
    "M-Pesa": "Kenya",
    "Vodacom": "Africa",
    "Shoprite": "South Africa",
    "Pick n Pay": "South Africa",
    "Checkers": "South Africa",
    "Naivas": "Kenya",
    "Dangote": "Nigeria",
    "Nando's": "South Africa",
    "Equity Bank": "Kenya",
    "GTBank": "Nigeria",
    "Access Bank": "Nigeria",
    "Absa": "South Africa",
    "FNB": "South Africa",
    "Standard Bank": "South Africa",
    "Engen": "South Africa",
    "Sasol": "South Africa",
}

BRANDS = list(HINTS)


def search(q, limit=50):
    r = s.get(
        "https://commons.wikimedia.org/w/api.php",
        params={
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": q,
            "gsrnamespace": 6,
            "gsrlimit": limit,
            "prop": "imageinfo",
            "iiprop": "url|extmetadata|size",
            "iiurlwidth": 1280,
        },
        timeout=25,
    )
    if r.status_code != 200:
        return {}
    return r.json().get("query", {}).get("pages", {})


def allowed(meta):
    return license_is_commercial(
        meta.get("License", {}).get("value", ""),
        meta.get("LicenseShortName", {}).get("value", ""),
    )


total = 0
for brand in BRANDS:
    seen = set()
    passed = 0
    found = 0
    queries = [f'intitle:"{brand}"']
    if HINTS[brand]:
        queries.append(f'"{brand}" {HINTS[brand]}')
    for q in queries:
        for pid, page in search(q).items():
            if pid in seen:
                continue
            seen.add(pid)
            found += 1
            ii = (page.get("imageinfo") or [{}])[0]
            meta = ii.get("extmetadata", {})
            title = page.get("title", "").lower()
            text = (
                title + " " + meta.get("ImageDescription", {}).get("value", "").lower()
            )
            if not is_relevant(brand, text):
                continue
            if not allowed(meta):
                continue
            if not ii.get("thumburl"):
                continue
            w, h = ii.get("width") or 0, ii.get("height") or 0
            if w < 300 or h < 300:
                continue
            passed += 1
        time.sleep(0.2)
    total += passed
    print(f"{brand:<15} {passed:>3} / {found:>3}", flush=True)

print(f"\nИТОГО Wikimedia: {total}")
