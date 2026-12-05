import requests

h = {"User-Agent": "AfricanBrandDatasetCollector/1.0 (commercial-research; logo.ai@yandex.ru)"}
s = requests.Session()
s.headers.update(h)

CANDIDATES = [
    "Category:Access Bank",
    "Category:Access Bank Plc",
    "Category:Standard Bank",
    "Category:Standard Bank of South Africa",
    "Category:Shoprite",
    "Category:Shoprite (retailer)",
    "Category:MTN Group",
    "Category:Vodacom",
    "Category:Safaricom",
    "Category:M-Pesa",
    "Category:Equity Bank",
    "Category:Guaranty Trust Bank",
    "Category:Absa Group",
    "Category:First National Bank (South Africa)",
    "Category:Engen",
    "Category:Sasol",
    "Category:Dangote Group",
    "Category:Naivas",
    "Category:Nando's",
    "Category:Pick n Pay",
    "Category:Checkers (supermarket)",
]

for c in CANDIDATES:
    r = s.get(
        "https://commons.wikimedia.org/w/api.php",
        params={
            "action": "query",
            "format": "json",
            "list": "categorymembers",
            "cmtitle": c,
            "cmtype": "file",
            "cmlimit": 3,
        },
        timeout=25,
    ).json()
    members = [m["title"] for m in r.get("query", {}).get("categorymembers", [])]
    status = "OK" if members else "--"
    print(f"{status} {c:<45} {len(members)}")
    for m in members[:2]:
        print("      ", m[:70])
