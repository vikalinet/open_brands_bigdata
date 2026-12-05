import os
import sys

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from brand_filters import is_relevant  # noqa: E402

h = {
    "User-Agent": "AfricanBrandDatasetCollector/1.0 (commercial-research; logo.ai@yandex.ru)"
}
s = requests.Session()
s.headers.update(h)

CHECK = ["Shoprite", "Checkers", "Engen", "Sasol", "Nando's", "MTN", "FNB"]

for brand in CHECK:
    r = s.get(
        "https://commons.wikimedia.org/w/api.php",
        params={
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": f'intitle:"{brand}"',
            "gsrnamespace": 6,
            "gsrlimit": 25,
            "prop": "imageinfo",
            "iiprop": "url|extmetadata",
        },
        timeout=25,
    ).json()
    print("===" + brand)
    for p in r.get("query", {}).get("pages", {}).values():
        t = p.get("title", "")
        desc = (
            p.get("imageinfo", [{}])[0]
            .get("extmetadata", {})
            .get("ImageDescription", {})
            .get("value", "")
        ).lower()
        ok = is_relevant(brand, t.lower() + " " + desc)
        print(("  + " if ok else "  - ") + t[:76])
