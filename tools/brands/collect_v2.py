#!/usr/bin/env python3
"""Сбор фото африканских брендов: строгий поиск + OCR-гейт.

Ключевое отличие от предыдущей версии: изображение сохраняется, только если
название бренда РЕАЛЬНО ЧИТАЕТСЯ на самой картинке (OCR). Это отсекает
«левые» фото — пустые фасады, самолёты, портреты, чужие здания, — которые
проходили по названию файла.

Пайплайн одного кандидата:
  1) metadata-фильтр: название/описание/категории должны указывать на бренд;
  2) лицензия: только PD/CC0/CC BY/CC BY-SA (NC и ND отсекаются);
  3) разрешение >= MIN_RESOLUTION, файл декодируется;
  4) дедупликация по SHA-256 и по id Openverse;
  5) нет крупных лиц;
  6) OCR-гейт: текст на картинке содержит название бренда.

Запуск:
    python tools/brands/collect_v2.py --brands Shoprite --limit 10
    python tools/brands/collect_v2.py --limit 20
    python tools/brands/collect_v2.py --no-ocr          # отключить OCR-гейт
"""

import argparse
import csv
import hashlib
import os
import re
import sys
import time
from io import BytesIO
from urllib.parse import urlparse, urlunparse

import cv2
import numpy as np
import requests
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from brand_filters import BRANDS, BRAND_LANGUAGES, is_relevant, ocr_matches  # noqa: E402
from faces import has_prominent_face  # noqa: E402

WIKI_API = "https://commons.wikimedia.org/w/api.php"
OPENVERSE_API = "https://api.openverse.org/v1/images/"

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUTPUT_DIR = os.path.join(ROOT, "data", "african_brands")
METADATA_NAME = "metadata_licenses.csv"
METADATA_FIELDS = [
    "Brand", "Language_Code", "Language", "Filename", "Source", "License",
    "Author", "Source_URL", "Width", "Height",
]
MIN_RESOLUTION = 300
THUMB_WIDTH = 1280

HEADERS = {
    "User-Agent": "AfricanBrandDatasetCollector/3.0 (research; logo.ai@yandex.ru)"
}

ALLOWED_LICENSES = {"public-domain", "by", "by-sa"}
SEEN_HASHES = set()
SEEN_OPENVERSE_IDS = set()

WIKI_QUERY_SUFFIXES = ("logo", "sign", "store", "bottle")
OPENVERSE_QUERY_SUFFIXES = ("logo", "sign")

_ocr_engine = None


def get_ocr():
    global _ocr_engine
    if _ocr_engine is None:
        from rapidocr_onnxruntime import RapidOCR

        _ocr_engine = RapidOCR()
    return _ocr_engine


def ocr_text_of(content):
    """Распознаёт текст на изображении. Возвращает строку (может быть пустой)."""
    try:
        buf = np.frombuffer(content, dtype=np.uint8)
        img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        if img is None:
            return ""
        h, w = img.shape[:2]
        # OCR по длинной стороне ~1280 px: точнее и не медленнее
        scale = 1280 / max(h, w)
        if scale < 1:
            img = cv2.resize(img, (int(w * scale), int(h * scale)))
        result, _ = get_ocr()(img)
        if not result:
            return ""
        return " ".join(r[1] for r in result)
    except Exception:
        return ""


def normalize_license(raw):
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
    key = "-".join(parts)
    if key in {"pdm", "public-domain", "publicdomain", "cc0", "cc-zero"}:
        return "public-domain"
    return key


def license_is_commercial(*raw_values):
    for raw in raw_values:
        key = normalize_license(raw)
        if not key:
            continue
        if "nc" in key.split("-"):
            return False
        if key in ALLOWED_LICENSES:
            return True
    return False


def clean_url(url):
    if not url:
        return ""
    p = urlparse(url)
    return urlunparse((p.scheme, p.netloc, p.path, "", "", ""))


def strip_html(value, limit=200):
    text = re.sub(r"<[^>]+>", "", value or "")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit] or "Unknown"


def get(session, url, params=None, attempts=3):
    resp = None
    for _ in range(attempts):
        resp = session.get(url, params=params, timeout=25)
        if resp.status_code == 429:
            time.sleep(int(resp.headers.get("Retry-After", "5")))
            continue
        return resp
    return resp


def inspect_image(content):
    try:
        with Image.open(BytesIO(content)) as img:
            img.verify()
        with Image.open(BytesIO(content)) as img:
            w, h = img.size
            fmt = (img.format or "").lower()
    except Exception:
        return None
    if w < MIN_RESOLUTION or h < MIN_RESOLUTION:
        return None
    ext = {"jpeg": ".jpg", "png": ".png", "webp": ".webp"}.get(fmt, ".jpg")
    return ext, w, h


def is_probably_photograph(content):
    """Отсекает слайды, скриншоты и логотипы на однотонном фоне.

    У настоящих фотографий почти нет большой чисто-белой области и одного
    доминирующего цвета. Презентации и скриншоты, наоборот, в основном белые
    и «плоские». Это не детектор логотипа, а грубая проверка типа изображения.
    """
    try:
        buf = np.frombuffer(content, dtype=np.uint8)
        img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        if img is None:
            return False
        h, w = img.shape[:2]
        scale = 800 / max(h, w)
        if scale < 1:
            img = cv2.resize(img, (int(w * scale), int(h * scale)))
        white = float(np.mean(np.all(img > 235, axis=2)))
        quantized = (img // 32).astype(np.int32)
        codes = quantized[:, :, 0] * 64 + quantized[:, :, 1] * 8 + quantized[:, :, 2]
        counts = np.bincount(codes.ravel(), minlength=512)
        dominant = float(counts.max() / codes.size)
        if white > 0.60:
            return False
        if white > 0.35 and dominant > 0.55:
            return False
        if dominant > 0.85 and white > 0.15:
            return False
        return True
    except Exception:
        return False


def save_image(session, url, folder, stem, brand, stats, require_ocr=True):
    """Скачивает и сохраняет, если фото проходит все проверки."""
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

        if not is_probably_photograph(resp.content):
            stats["not_photo"] += 1
            return None

        digest = hashlib.sha256(resp.content).hexdigest()
        if digest in SEEN_HASHES:
            stats["duplicate"] += 1
            return None

        if has_prominent_face(resp.content):
            stats["face"] += 1
            return None

        if require_ocr:
            text = ocr_text_of(resp.content)
            if not ocr_matches(brand, text):
                stats["no_brand_on_image"] += 1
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


def migrate_metadata(path):
    """Дополняет старый CSV колонками языка, сохраняя существующие строки."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        current = reader.fieldnames or []
        rows = list(reader)
    if current == METADATA_FIELDS:
        return

    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=METADATA_FIELDS, lineterminator="\r\n"
        )
        writer.writeheader()
        for row in rows:
            brand = (row.get("Brand") or "").strip()
            code, language = BRAND_LANGUAGES.get(brand, ("", ""))
            writer.writerow({
                field: (
                    row.get(field, "")
                    if field not in ("Language_Code", "Language")
                    else (code if field == "Language_Code" else language)
                )
                for field in METADATA_FIELDS
            })


def fetch_wikimedia(session, brand, folder, writer, limit, stats, require_ocr):
    """Строгий поиск: intitle:"бренд" + подсказка по стране."""
    country = BRANDS[brand]["country"]
    queries = [f'intitle:"{brand}"', f'incategory:"{brand}"']
    if country:
        queries.append(f'"{brand}" {country}')
        queries.extend(
            f'"{brand}" {country} {suffix}' for suffix in WIKI_QUERY_SUFFIXES
        )
    else:
        queries.extend(f'"{brand}" {suffix}' for suffix in WIKI_QUERY_SUFFIXES)

    saved, seen = 0, set()
    for query in queries:
        if saved >= limit:
            break
        params = {
            "action": "query", "format": "json", "generator": "search",
            "gsrsearch": query, "gsrnamespace": 6, "gsrlimit": 50,
            "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": THUMB_WIDTH,
        }
        try:
            resp = get(session, WIKI_API, params)
            if resp.status_code != 200:
                print(f"  Wikimedia HTTP {resp.status_code}: {query}", flush=True)
                continue
            pages = resp.json().get("query", {}).get("pages", {})
        except Exception as e:
            print(f"  Ошибка Wikimedia '{query}': {e}", flush=True)
            continue

        for page_id, page in pages.items():
            if saved >= limit:
                break
            if page_id in seen:
                continue
            seen.add(page_id)

            info = (page.get("imageinfo") or [{}])[0]
            meta = info.get("extmetadata", {})
            title_raw = page.get("title", "")
            desc = strip_html(meta.get("ImageDescription", {}).get("value", ""), 400)
            cats = strip_html(meta.get("Categories", {}).get("value", ""), 300)
            text = f"{title_raw} {desc} {cats}".lower()

            if not is_relevant(brand, text, raw=title_raw):
                stats["irrelevant"] += 1
                continue
            lic_id = meta.get("License", {}).get("value", "")
            lic_short = meta.get("LicenseShortName", {}).get("value", "")
            if not license_is_commercial(lic_id, lic_short):
                stats["license_rejected"] += 1
                continue

            img_url = clean_url(info.get("thumburl") or info.get("url", ""))
            result = save_image(
                session, img_url, folder, f"wiki_{page_id}", brand, stats, require_ocr
            )
            if not result:
                continue
            filename, w, h = result
            code, language = BRAND_LANGUAGES.get(brand, ("", ""))
            writer.writerow([
                brand, code, language, filename, "Wikimedia Commons",
                lic_short or lic_id,
                strip_html(meta.get("Artist", {}).get("value", "Unknown")),
                info.get("descriptionurl") or img_url, w, h,
            ])
            saved += 1
            time.sleep(0.2)
    return saved


def fetch_openverse(session, brand, folder, writer, limit, stats, require_ocr):
    country = BRANDS[brand]["country"]
    queries = [f"{brand} store", f"{brand} shop", f"{brand} {country}"]
    queries.extend(f"{brand} {suffix}" for suffix in OPENVERSE_QUERY_SUFFIXES)
    saved, seen = 0, set()
    for query in queries:
        if saved >= limit:
            break
        params = {"q": query, "license_type": "commercial", "page_size": 20}
        try:
            resp = get(session, OPENVERSE_API, params)
            if resp.status_code != 200:
                continue
            results = resp.json().get("results", [])
        except Exception as e:
            print(f"  Ошибка Openverse '{query}': {e}", flush=True)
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

            tags = " ".join(t.get("name", "") for t in (item.get("tags") or []))
            text = f"{item.get('title', '')} {tags} {item.get('creator', '')}".lower()
            if not is_relevant(brand, text, raw=item.get("title", "")):
                stats["irrelevant"] += 1
                continue
            if not license_is_commercial(item.get("license", "")):
                stats["license_rejected"] += 1
                continue

            w0, h0 = item.get("width") or 0, item.get("height") or 0
            if w0 and h0 and (w0 < MIN_RESOLUTION or h0 < MIN_RESOLUTION):
                stats["bad_or_small"] += 1
                continue

            img_url = clean_url(item.get("url", ""))
            result = save_image(
                session, img_url, folder, f"openverse_{item_id}", brand, stats, require_ocr
            )
            if not result and item.get("thumbnail"):
                result = save_image(
                    session, item["thumbnail"], folder, f"openverse_{item_id}",
                    brand, stats, require_ocr,
                )
            if not result:
                continue

            SEEN_OPENVERSE_IDS.add(item_id)
            filename, w, h = result
            code, language = BRAND_LANGUAGES.get(brand, ("", ""))
            writer.writerow([
                brand, code, language, filename, "Openverse",
                f"{item.get('license', '')} {item.get('license_version', '')}".strip(),
                strip_html(item.get("creator", "Unknown")),
                item.get("foreign_landing_url") or img_url, w, h,
            ])
            saved += 1
            time.sleep(0.3)
    return saved


def main():
    global MIN_RESOLUTION
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUTPUT_DIR)
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--min-res", type=int, default=MIN_RESOLUTION)
    ap.add_argument("--brands", nargs="*")
    ap.add_argument("--no-openverse", action="store_true")
    ap.add_argument("--no-ocr", action="store_true", help="отключить OCR-гейт")
    args = ap.parse_args()

    MIN_RESOLUTION = args.min_res
    require_ocr = not args.no_ocr
    os.makedirs(args.out, exist_ok=True)
    metadata_file = os.path.join(args.out, METADATA_NAME)
    migrate_metadata(metadata_file)
    file_exists = os.path.exists(metadata_file)

    brands = list(BRANDS)
    if args.brands:
        wanted = [b.lower() for b in args.brands]
        selected = set()
        for name in wanted:
            matches = [b for b in brands if b.lower() == name]
            if not matches:
                matches = [b for b in brands if name in b.lower()]
            selected.update(matches)
        brands = [b for b in brands if b in selected]
        if not brands:
            print(f"Нет совпадений: {args.brands}")
            return

    session = requests.Session()
    session.headers.update(HEADERS)

    print(f"Брендов: {len(brands)} | OCR-гейт: {'вкл' if require_ocr else 'выкл'}", flush=True)

    with open(metadata_file, mode="a", newline="", encoding="utf-8") as csv_file:
        writer = csv.writer(csv_file)
        if not file_exists:
            writer.writerow(METADATA_FIELDS)
        total = 0
        for brand in brands:
            folder = os.path.join(args.out, re.sub(r"[^A-Za-z0-9._-]+", "_", brand).strip("_"))
            os.makedirs(folder, exist_ok=True)
            stats = {"irrelevant": 0, "license_rejected": 0, "bad_or_small": 0,
                     "http_failed": 0, "duplicate": 0, "face": 0,
                     "not_photo": 0, "no_brand_on_image": 0}
            print(f"Сбор для: {brand}...", flush=True)
            w = fetch_wikimedia(session, brand, folder, writer, args.limit, stats, require_ocr)
            o = 0
            if not args.no_openverse:
                o = fetch_openverse(session, brand, folder, writer, args.limit, stats, require_ocr)
            csv_file.flush()
            total += w + o
            print(f" -> {brand}: Wikimedia = {w}, Openverse = {o}"
                  f" | отброшено: не бренд = {stats['irrelevant']},"
                  f" бренда нет на фото = {stats['no_brand_on_image']},"
                  f" лицензия = {stats['license_rejected']},"
                  f" лица = {stats['face']},"
                  f" не фото = {stats['not_photo']},"
                  f" мелкие/битые = {stats['bad_or_small']},"
                  f" дубли = {stats['duplicate']},"
                  f" http = {stats['http_failed']}", flush=True)
        print(f"\nВсего сохранено: {total}", flush=True)


if __name__ == "__main__":
    main()
