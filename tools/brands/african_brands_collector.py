#!/usr/bin/env python3
"""Сбор фото африканских брендов с коммерчески допустимыми лицензиями.

Источники: Wikimedia Commons API и Openverse API.
Запуск:
    python tools/brands/african_brands_collector.py --brands MTN --limit 3
    python tools/brands/african_brands_collector.py            # все бренды
"""

import argparse
import csv
import hashlib
import os
import re
import time
from io import BytesIO
from urllib.parse import urlparse, urlunparse

import requests
from PIL import Image

BRANDS = [
    "MTN",
    "Safaricom",
    "M-Pesa",
    "Vodacom",
    "Shoprite",
    "Pick n Pay",
    "Checkers",
    "Naivas",
    "Dangote",
    "Nando's",
    "Equity Bank",
    "GTBank",
    "Access Bank",
    "Absa",
    "FNB",
    "Standard Bank",
    "Engen",
    "Sasol",
]

# Правильные эндпоинты API (в исходном скрипте были домены без /w/api.php и /v1/)
WIKI_API = "https://commons.wikimedia.org/w/api.php"
OPENVERSE_API = "https://api.openverse.org/v1/images/"

OUTPUT_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data",
    "african_brands",
)
METADATA_NAME = "metadata_licenses.csv"
MIN_RESOLUTION = 300
# upload.wikimedia.org отдаёт 403 на прямые запросы (robot policy),
# а thumb.wikimedia.org с этим же User-Agent — 200. Поэтому качаем превью.
THUMB_WIDTH = 1280

# Разрешённые для коммерции лицензии в нормализованном виде.
# NC (non-commercial) и ND (no derivatives) сознательно исключены.
ALLOWED_LICENSES = {"public-domain", "by", "by-sa"}

HEADERS = {
    "User-Agent": "AfricanBrandDatasetCollector/1.0 (commercial-research; logo.ai@yandex.ru)"
}

# Хеши уже сохранённых файлов: отсекает дубли между источниками.
SEEN_HASHES = set()
# id уже сохранённых объектов Openverse: одно фото не должно попасть под 2 бренда.
# Хеша недостаточно — оригинал и fallback-превью одного объекта различаются байтами.
SEEN_OPENVERSE_IDS = set()


def normalize_license(raw):
    """Приводит 'CC BY-SA 4.0', 'cc-by-sa-4.0', 'cc0', 'pd' к единому виду."""
    v = (raw or "").strip().lower().replace("_", "-").replace(" ", "-")
    if not v:
        return ""
    if v in {"pd", "pdm", "public-domain", "publicdomain", "cc0", "cc-zero", "cc0-1.0"}:
        return "public-domain"
    if v.startswith("cc-"):
        v = v[3:]
    elif v.startswith("cc"):
        v = v[2:].lstrip("-")
    parts = [p for p in v.split("-") if p and not p.replace(".", "").isdigit()]
    return "-".join(parts)


def license_is_commercial(*raw_values):
    """True, если хотя бы одно из полей лицензии сводится к разрешённой."""
    for raw in raw_values:
        key = normalize_license(raw)
        if not key:
            continue
        if "nc" in key.split("-"):  # non-commercial запрещён
            return False
        if key in ALLOWED_LICENSES:
            return True
    return False


def clean_url(url):
    """Убирает utm-параметры, которые Commons добавляет к ссылке на файл."""
    if not url:
        return ""
    p = urlparse(url)
    return urlunparse((p.scheme, p.netloc, p.path, "", "", ""))


def strip_html(value, limit=200):
    text = re.sub(r"<[^>]+>", "", value or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit] or "Unknown"


def inspect_image(content, min_size=None):
    """Проверяет целостность и разрешение. Возвращает (ext, w, h) или None."""
    min_size = MIN_RESOLUTION if min_size is None else min_size
    try:
        with Image.open(BytesIO(content)) as img:
            img.verify()
        with Image.open(BytesIO(content)) as img:
            w, h = img.size
            fmt = (img.format or "").lower()
    except Exception:
        return None
    if w < min_size or h < min_size:
        return None
    ext = {"jpeg": ".jpg", "png": ".png", "webp": ".webp", "gif": ".gif"}.get(
        fmt, ".jpg"
    )
    return ext, w, h


def get(session, url, params=None, attempts=3):
    """GET с повтором при 429 (Openverse лимитирует анонимные запросы)."""
    resp = None
    for _ in range(attempts):
        resp = session.get(url, params=params, timeout=20)
        if resp.status_code == 429:
            time.sleep(int(resp.headers.get("Retry-After", "5")))
            continue
        return resp
    return resp


def save_image(session, url, folder, stem, stats):
    """Скачивает и сохраняет изображение. Возвращает (filename, w, h) или None."""
    if not url:
        return None
    try:
        resp = get(session, url)
        if resp.status_code != 200:
            stats["http_failed"] += 1
            return None
        info = inspect_image(resp.content)
        if not info:
            stats["bad_or_small"] += 1
            return None
        # Одно и то же фото приходит из Commons и Openverse (Flickr).
        # Для research-датасета дубликаты = утечка между train/test.
        digest = hashlib.sha256(resp.content).hexdigest()
        if digest in SEEN_HASHES:
            stats["duplicate"] += 1
            return None
        ext, w, h = info
        filename = f"{stem}{ext}"
        filepath = os.path.join(folder, filename)
        if os.path.exists(filepath):
            return None
        with open(filepath, "wb") as f:
            f.write(resp.content)
        SEEN_HASHES.add(digest)
        return filename, w, h
    except Exception:
        stats["http_failed"] += 1
        return None


def fetch_wikimedia(session, brand, brand_folder, writer, limit, stats):
    """Ищет фото на Wikimedia Commons с проверкой коммерческой лицензии."""
    queries = [
        f"{brand} shop",
        f"{brand} store",
        f"{brand} building",
        f"{brand} Africa",
    ]
    saved = 0
    seen = set()
    for query in queries:
        if saved >= limit:
            break
        params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": f"filetype:bitmap {query}",
            "gsrnamespace": 6,  # File namespace
            "gsrlimit": 20,
            "prop": "imageinfo",
            "iiprop": "url|extmetadata",
            "iiurlwidth": THUMB_WIDTH,
        }
        try:
            resp = get(session, WIKI_API, params)
            if resp.status_code != 200:
                print(f"  Wikimedia: HTTP {resp.status_code} для '{query}'")
                continue
            pages = resp.json().get("query", {}).get("pages", {})
        except Exception as e:
            print(f"  Ошибка Wikimedia для '{query}': {e}")
            continue

        for page_id, page_data in pages.items():
            if saved >= limit:
                break
            if page_id in seen:
                continue
            seen.add(page_id)

            info_list = page_data.get("imageinfo") or []
            if not info_list:
                continue
            info = info_list[0]
            meta = info.get("extmetadata", {})
            # License — машиночитаемый id ("cc-by-sa-4.0", "pd"), надёжнее текста
            lic_id = meta.get("License", {}).get("value", "")
            lic_short = meta.get("LicenseShortName", {}).get("value", "")
            if not license_is_commercial(lic_id, lic_short):
                stats["license_rejected"] += 1
                continue

            # thumburl ходит на thumb.wikimedia.org и не блокируется robot policy
            img_url = clean_url(info.get("thumburl") or info.get("url", ""))
            page_url = info.get("descriptionurl") or img_url
            result = save_image(
                session, img_url, brand_folder, f"wiki_{page_id}", stats
            )
            if not result:
                continue
            filename, w, h = result
            author = strip_html(meta.get("Artist", {}).get("value", "Unknown"))
            writer.writerow(
                [
                    brand,
                    filename,
                    "Wikimedia Commons",
                    lic_short or lic_id,
                    author,
                    page_url,
                    w,
                    h,
                ]
            )
            saved += 1
            time.sleep(0.3)
    return saved


def fetch_openverse(session, brand, brand_folder, writer, limit, stats):
    """Ищет фото в Openverse с фильтром license_type=commercial."""
    queries = [f"{brand} store", f"{brand} shop", f"{brand} Africa"]
    saved = 0
    seen = set()
    for query in queries:
        if saved >= limit:
            break
        params = {
            "q": query,
            "license_type": "commercial",  # только разрешённые для коммерции
            "page_size": 20,
        }
        try:
            resp = get(session, OPENVERSE_API, params)
            if resp.status_code != 200:
                print(f"  Openverse: HTTP {resp.status_code} для '{query}'")
                continue
            results = resp.json().get("results", [])
        except Exception as e:
            print(f"  Ошибка Openverse для '{query}': {e}")
            continue

        for item in results:
            if saved >= limit:
                break
            item_id = item.get("id")
            if not item_id or item_id in seen:
                continue
            seen.add(item_id)
            if item_id in SEEN_OPENVERSE_IDS:
                stats["duplicate"] += 1
                continue

            lic = item.get("license", "")
            if not license_is_commercial(lic):
                stats["license_rejected"] += 1
                continue

            # Не тратим трафик на заведомо мелкие оригиналы
            w0, h0 = item.get("width") or 0, item.get("height") or 0
            if w0 and h0 and (w0 < MIN_RESOLUTION or h0 < MIN_RESOLUTION):
                stats["bad_or_small"] += 1
                continue

            img_url = clean_url(item.get("url", ""))
            result = save_image(
                session, img_url, brand_folder, f"openverse_{item_id}", stats
            )
            if not result and item.get("thumbnail"):
                # Оригинал мог отдать 403 — пробуем прокси-превью Openverse
                result = save_image(
                    session,
                    item["thumbnail"],
                    brand_folder,
                    f"openverse_{item_id}",
                    stats,
                )
            if not result:
                continue

            SEEN_OPENVERSE_IDS.add(item_id)
            filename, w, h = result
            author = strip_html(item.get("creator", "Unknown"))
            source_url = item.get("foreign_landing_url") or img_url
            writer.writerow(
                [
                    brand,
                    filename,
                    "Openverse",
                    f"{lic} {item.get('license_version', '')}".strip(),
                    author,
                    source_url,
                    w,
                    h,
                ]
            )
            saved += 1
            time.sleep(0.4)
    return saved


def main():
    global MIN_RESOLUTION
    ap = argparse.ArgumentParser(
        description="Сбор фото брендов с коммерческими лицензиями"
    )
    ap.add_argument("--out", default=OUTPUT_DIR, help="папка датасета")
    ap.add_argument(
        "--limit", type=int, default=30, help="максимум фото на бренд с источника"
    )
    ap.add_argument(
        "--min-res", type=int, default=MIN_RESOLUTION, help="минимальная сторона, px"
    )
    ap.add_argument("--brands", nargs="*", help="только указанные бренды")
    args = ap.parse_args()

    MIN_RESOLUTION = args.min_res
    os.makedirs(args.out, exist_ok=True)
    metadata_file = os.path.join(args.out, METADATA_NAME)
    file_exists = os.path.exists(metadata_file)

    brands = BRANDS
    if args.brands:
        wanted = [b.lower() for b in args.brands]
        brands = [b for b in BRANDS if any(w in b.lower() for w in wanted)]
        if not brands:
            print(f"Ни один бренд не совпал: {args.brands}")
            return

    session = requests.Session()
    session.headers.update(HEADERS)

    with open(metadata_file, mode="a", newline="", encoding="utf-8") as csv_file:
        writer = csv.writer(csv_file)
        if not file_exists:
            writer.writerow(
                [
                    "Brand",
                    "Filename",
                    "Source",
                    "License",
                    "Author",
                    "Source_URL",
                    "Width",
                    "Height",
                ]
            )
        for brand in brands:
            clean_name = re.sub(r"[^A-Za-z0-9._-]+", "_", brand).strip("_")
            brand_folder = os.path.join(args.out, clean_name)
            os.makedirs(brand_folder, exist_ok=True)

            stats = {
                "license_rejected": 0,
                "bad_or_small": 0,
                "http_failed": 0,
                "duplicate": 0,
            }
            print(f"Сбор легальных фото для: {brand}...", flush=True)
            w_count = fetch_wikimedia(
                session, brand, brand_folder, writer, args.limit, stats
            )
            o_count = fetch_openverse(
                session, brand, brand_folder, writer, args.limit, stats
            )
            csv_file.flush()
            print(
                f" -> {brand}: Wikimedia = {w_count}, Openverse = {o_count}"
                f" | отброшено: лицензия = {stats['license_rejected']},"
                f" мелкие/битые = {stats['bad_or_small']},"
                f" http = {stats['http_failed']},"
                f" дубли = {stats['duplicate']}",
                flush=True,
            )


if __name__ == "__main__":
    main()
