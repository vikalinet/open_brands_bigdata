import requests

h = {"User-Agent": "AfricanBrandDatasetCollector/1.0 (commercial-research; logo.ai@yandex.ru)"}
s = requests.Session()
s.headers.update(h)


def search(q, limit=5):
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
            "iiprop": "url",
        },
        timeout=25,
    ).json()
    return [p["title"] for p in r.get("query", {}).get("pages", {}).values()]


QUERIES = [
    'intitle:"Access Bank"',
    '"Access Bank" bank',
    'intitle:"Standard Bank"',
    '"Standard Bank" South Africa',
    "intitle:Shoprite",
    'intitle:"M-Pesa"',
    "intitle:Naivas",
    "intitle:GTBank",
]

for q in QUERIES:
    print("###", q)
    for t in search(q):
        print("   ", t[:78])
