"""Стадия 03: проверка лицензий через Commons API + скачивание кандидатов.

Вход:  staged/candidates_meta/ + config/settings.yaml (license.mode!)
Выход: raw/candidates/<brand>/*.jpg + staged/candidates_meta_enriched.parquet

Политика лицензий (критично для коммерческого использования):
  strict   — только CC0/PD/PDM/PD BY-лицензии, commercial_ok=True;
  research — дополнительно CC BY-SA, помечается commercial_ok=False.
NC/ND отсекаются всегда. Атрибуция (author/source_url) сохраняется.

Почему батч-запросы к API
-------------------------
Запрос по одному файлу даёт ~2 запроса/с и Wikimedia начинает рвать
соединения (curl exit 000, `ConnectionReset 10054`) уже на 8 потоках.
Медиавики позволяет передать до 50 названий в одном `titles=`, поэтому
метаданные тянутся пачками: в 50 раз меньше обращений, и сервер не
воспринимает это как флуд.

Две фазы:
  A. метаданные (лицензия, автор, thumburl) — батчами, с кэшем в JSON,
     чтобы перезапуск не повторял запросы;
  B. скачивание по thumburl — пулом потоков, уже без обращений к API.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from etl.common import license_allowed, load_settings, normalize_license

ROOT = Path(__file__).resolve().parents[1]
API = "https://commons.wikimedia.org/w/api.php"
CANDS = ROOT / "data" / "staged" / "candidates_meta"
RAW = ROOT / "data" / "raw" / "candidates"
ENRICHED = ROOT / "data" / "staged" / "candidates_meta_enriched.parquet"
CACHE = ROOT / "data" / "staged" / "commons_imageinfo.json"

BATCH = 25  # предел MediaWiki 50, но имена на Commons длинные:
# 50 titles дают URL под 9 КБ, который режет прокси
IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff")


def _safe_name(name: str) -> str:
    """Имя бренда -> безопасное имя папки (Windows: без : / \\ ' и пробелов)."""
    return re.sub(r"[^\w.\-]+", "_", str(name).strip()).strip("_") or "unknown"


def _curl(
    url: str, ua: str, extra: list[str] | None = None, timeout: int = 60
) -> tuple[int, bytes]:
    """HTTP через curl: python-requests на этой машине получает
    ConnectionReset (WinError 10054) от Commons после серии соединений,
    а curl с ретраями отрабатывает стабильно."""
    cmd = [
        "curl",
        "-s",
        "-L",
        "--retry",
        "5",
        "--retry-delay",
        "5",
        "--retry-all-errors",
        "--max-time",
        str(timeout),
        "-A",
        ua,
    ]
    if extra:
        cmd += extra
    cmd.append(url)
    proc = subprocess.run(cmd, capture_output=True)
    return proc.returncode, proc.stdout


def _api_url(titles: list[str]) -> str:
    """URL батч-запроса imageinfo для пачки названий файлов."""
    joined = "|".join(titles)
    return (
        f"{API}?action=query&format=json&prop=imageinfo"
        f"&iiprop=extmetadata%7Curl%7Cuser&iiurlwidth=1024"
        f"&titles={quote(joined, safe='')}"
    )


def _fetch_chunk(
    ua: str, chunk: list[str], cache: dict[str, dict], depth: int = 0
) -> None:
    """Метаданные для пачки имён; при битом ответе делит пачку пополам.

    Имена файлов на Commons бывают по 150+ символов, и запрос на 50 titles
    даёт URL под 9 КБ. Прокси на стороне хостинга такой URL обрезает, JSON
    приходит неполным. Поэтому батч, не разобравшийся как JSON, рекурсивно
    делится — вместо того чтобы терять все 50 файлов разом.
    """
    titles = [f"File:{n}" for n in chunk]
    code, body = _curl(_api_url(titles), ua, timeout=45)
    if code != 0 or not body:
        print(f"  батч {len(chunk)}: ошибка сети")
        return
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        if len(chunk) > 4 and depth < 5:
            mid = len(chunk) // 2
            _fetch_chunk(ua, chunk[:mid], cache, depth + 1)
            _fetch_chunk(ua, chunk[mid:], cache, depth + 1)
        else:
            print(f"  батч {len(chunk)}: некорректный JSON (не делится)")
        return
    # MediaWiki нормализует имена: File:A_b.jpg -> File:A b.jpg,
    # поэтому ключом служит нормализованный title, а обратно
    # сопоставляем через блок "normalized"
    normalized = {
        p["to"]: p["from"] for p in data.get("query", {}).get("normalized", [])
    }
    for page in data.get("query", {}).get("pages", {}).values():
        title = page.get("title", "")
        orig = normalized.get(title, title)
        img_name = orig.replace("File:", "", 1)
        info = (page.get("imageinfo") or [None])[0]
        if info is not None:
            cache[img_name] = info


def fetch_metadata(
    ua: str, names: list[str], cache: dict[str, dict]
) -> dict[str, dict]:
    """Метаданные imageinfo для списка имён файлов (без префикса File:).

    Возвращает {img_name: info}. Уже известные из кэша не запрашиваются.
    """
    todo = [n for n in names if n not in cache]
    print(f"метаданные: нужно {len(todo)}, в кэше {len(names) - len(todo)}")
    for start in range(0, len(todo), BATCH):
        _fetch_chunk(ua, todo[start : start + BATCH], cache)
        if (start // BATCH) % 10 == 0:
            print(
                f"  батчей обработано: {start // BATCH + 1}, " f"в кэше {len(cache)}",
                flush=True,
            )
    return cache


def _download(url: str, out: Path, ua: str) -> bool:
    """Скачать файл; True если на диске непустой файл."""
    if out.exists() and out.stat().st_size > 0:
        return True  # уже скачано в прошлом прогоне
    code, _ = _curl(url, ua, extra=["-o", str(out)], timeout=90)
    if code != 0 or not out.exists() or out.stat().st_size == 0:
        if out.exists():
            out.unlink()
        return False
    return True


def process_one(args) -> dict:
    """Лицензия уже проверена; здесь только скачивание."""
    settings, img_name, brand, info = args
    ua = settings["collect"]["user_agent"]
    ext = info.get("extmetadata") or {}
    lic_raw = (ext.get("LicenseShortName", {}) or {}).get("value")
    lic = normalize_license(lic_raw)
    allowed, commercial_ok = license_allowed(lic, settings)
    if not allowed:
        return {
            "file": img_name,
            "brand": brand,
            "license": lic,
            "commercial_ok": False,
            "author": "",
            "source_url": "",
            "width": 0,
            "height": 0,
            "status": "rejected_license",
        }

    url = info.get("thumburl") or info.get("url")
    if not url:
        return {
            "file": img_name,
            "brand": brand,
            "license": lic,
            "commercial_ok": commercial_ok,
            "author": "",
            "source_url": "",
            "width": 0,
            "height": 0,
            "status": "no_url",
        }

    out_dir = RAW / _safe_name(brand)
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_stem = re.sub(r"[^\w.\-]+", "_", img_name)
    out = out_dir / safe_stem
    if not _download(url, out, ua):
        return {
            "file": img_name,
            "brand": brand,
            "license": lic,
            "commercial_ok": commercial_ok,
            "author": "",
            "source_url": "",
            "width": 0,
            "height": 0,
            "status": "download_failed",
        }

    author = re.sub(r"<[^>]+>", "", str(ext.get("Artist", {}).get("value", "")))[:200]
    # iiprop=extmetadata|url|user не отдаёт исходные width/height, поэтому
    # раньше в манифест писались нули. Берём размеры миниатюры (iiurlwidth),
    # по которой и качается файл: это фактический размер скачанного фото.
    return {
        "file": str(out),
        "brand": brand,
        "license": lic,
        "commercial_ok": commercial_ok,
        "author": author.strip(),
        "source_url": f"https://commons.wikimedia.org/wiki/File:{img_name}",
        "width": int(info.get("width") or info.get("thumbwidth") or 0),
        "height": int(info.get("height") or info.get("thumbheight") or 0),
        "status": "ok",
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit-per-brand", type=int, default=None)
    ap.add_argument("--workers", type=int, default=6)
    # адаптивный добор: по фактическому проходу OCR считаем, сколько файлов
    # качать с бренда, чтобы получить target_per_brand верифицированных фото
    ap.add_argument(
        "--rate-file",
        default=None,
        help="JSONL с результатами OCR-гейта (ocr_gate_results)",
    )
    ap.add_argument(
        "--target-per-brand",
        type=int,
        default=0,
        help="сколько верифицированных фото нужно на бренд",
    )
    ap.add_argument(
        "--min-rate",
        type=float,
        default=0.02,
        help="минимальный проход OCR, ниже которого бренд не добираем",
    )
    ap.add_argument(
        "--cap-max",
        type=int,
        default=600,
        help="потолок файлов на бренд в адаптивном режиме",
    )
    ap.add_argument(
        "--out-enriched",
        default=None,
        help="отдельный parquet, чтобы не затирать текущий прогон",
    )
    args = ap.parse_args()

    settings = load_settings()
    import pandas as pd

    cands = pd.read_parquet(CANDS)

    # только растровые изображения: в дампе есть PDF/DjVu-сканы книг,
    # чьи имена случайно содержат название бренда
    before = len(cands)
    cands = cands[cands["img_name"].str.lower().str.endswith(IMG_EXT)]
    print(f"после фильтра расширений: {len(cands):,} из {before:,}".replace(",", " "))

    # ВАЖНО: head(cap) без перемешивания берёт первые строки, а порядок
    # чтения соответствует партициям first_letter, т.е. алфавиту.
    cands = cands.sample(frac=1.0, random_state=42).reset_index(drop=True)

    cap = int(settings["collect"].get("max_per_brand", 60))

    # Частотный фильтр: имена вроде Game (87 тыс. имён файлов), Albany (33 тыс.,
    # город), Liberty, Discovery — это общие слова, а не бренд на вывеске.
    freq_cap = int(settings["collect"].get("max_name_matches", 5000))
    counts = cands["brand"].value_counts()
    noisy = set(counts[counts > freq_cap].index)
    if noisy:
        print(
            f"исключены общие слова (>{freq_cap} совпадений): "
            f"{sorted(noisy)[:12]}{'...' if len(noisy) > 12 else ''}"
        )
        cands = cands[~cands["brand"].isin(noisy)]

    if args.rate_file and args.target_per_brand:
        # Адаптивный добор. Проход OCR сильно различается по брендам:
        # Woolworths ~48%, Glo ~0%. Фиксированный cap тратит одинаково на
        # всех, поэтому для сильных брендов файлов не хватает, а для слабых
        # скачивается мусор. Здесь cap_i = target / rate_i.
        import json as _json
        import math
        from collections import Counter as _Counter

        rate: dict[str, float] = {}
        tot: _Counter = _Counter()
        good: _Counter = _Counter()
        with open(args.rate_file, encoding="utf-8") as fh:
            for line in fh:
                try:
                    rec = _json.loads(line)
                except _json.JSONDecodeError:
                    continue
                tot[rec["brand"]] += 1
                if rec.get("ocr_ok"):
                    good[rec["brand"]] += 1
        for b, n in tot.items():
            if n >= 10:
                rate[b] = good.get(b, 0) / n
        print(
            f"проход известен для {len(rate)} брендов; "
            f"медиана {sorted(rate.values())[len(rate) // 2] * 100:.1f}%"
        )

        # уже лежит на диске — повторно не качаем и не считаем в cap
        have: dict[str, int] = {}
        on_disk: set[str] = set()
        if RAW.exists():
            for d in RAW.iterdir():
                if d.is_dir():
                    files = [f.name for f in d.iterdir() if f.is_file()]
                    have[d.name] = len(files)
                    on_disk.update(files)
        # бренды без статистики или с нулевым проходом не добираем:
        # OCR уже показал, что имя файла там означает не бренд
        keep_rows = []
        skipped = 0
        for brand, grp in cands.groupby("brand", sort=False):
            r = rate.get(brand)
            if not r or r < args.min_rate:
                skipped += 1
                continue
            cap_i = min(args.cap_max, int(math.ceil(args.target_per_brand / r)))
            already = have.get(_safe_name(brand), 0)
            need = max(0, cap_i - already)
            if need:
                # из первых cap_i отбрасываем уже скачанные, чтобы в списке
                # не было пустых задач (скачивание их всё равно пропустит)
                fresh = grp.head(cap_i)
                fresh = fresh[
                    ~fresh["img_name"]
                    .map(lambda n: re.sub(r"[^\w.\-]+", "_", n))
                    .isin(on_disk)
                ]
                if len(fresh):
                    keep_rows.append(fresh)
        cands = (
            pd.concat(keep_rows, ignore_index=True) if keep_rows else cands.iloc[0:0]
        )
        print(
            f"адаптивный режим: цель {args.target_per_brand} фото/бренд, "
            f"брендов без добора {skipped}"
        )
    else:
        cands = cands.groupby("brand", group_keys=False).head(cap)

    max_total = int(settings["collect"].get("max_total_files", 0))
    if max_total and len(cands) > max_total:
        cands = cands.sample(n=max_total, random_state=42)
    print(f"к скачиванию: {len(cands)} файлов, " f"брендов: {cands['brand'].nunique()}")

    # --- фаза A: метаданные батчами ---
    cache: dict[str, dict] = {}
    if CACHE.exists():
        try:
            cache = json.loads(CACHE.read_text(encoding="utf-8"))
            print(f"кэш метаданных: {len(cache)} записей")
        except json.JSONDecodeError:
            cache = {}
    ua = settings["collect"]["user_agent"]
    cache = fetch_metadata(ua, cands["img_name"].tolist(), cache)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")

    known = cands[cands["img_name"].isin(cache)]
    print(f"метаданные получены для {len(known)} из {len(cands)}")

    # --- фаза B: скачивание ---
    jobs = [
        (settings, r.img_name, r.brand, cache[r.img_name]) for r in known.itertuples()
    ]
    results: list[dict] = []
    with ThreadPoolExecutor(args.workers) as pool:
        for i, res in enumerate(pool.map(process_one, jobs), 1):
            results.append(res)
            if i % 500 == 0:
                ok = sum(r["status"] == "ok" for r in results)
                print(f"  скачано {i}/{len(jobs)}, ok {ok}", flush=True)

    out_path = Path(args.out_enriched) if args.out_enriched else ENRICHED
    pd.DataFrame(results).to_parquet(out_path, index=False)
    ok = sum(r["status"] == "ok" for r in results)
    print(f"скачано: {ok} / {len(jobs)}")
    print(f"метаданные: {out_path}")


if __name__ == "__main__":
    main()
