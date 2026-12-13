"""Стадия 04: OCR-гейт + фильтр лиц + pHash-кластеры + сплиты.

Вход:  raw/candidates/ + staged/candidates_meta_enriched.parquet
Выход: curated/images/<industry>/<brand>/ + curated/splits.parquet

Закрывает блокеры из STATUS:
  - №2 утечка сплитов: train/val/test режутся по pHash-кластерам
    («один объект — разные ракурсы» попадают в один сплит);
  - №3 мелкий текст: bbox текста бренда должен быть >= min_text_height_px.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import imagehash
import numpy as np
import pandas as pd
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from etl.common import load_brands_catalog, load_settings

ROOT = Path(__file__).resolve().parents[1]
ENRICHED = ROOT / "data" / "staged" / "candidates_meta_enriched.parquet"
CURATED = ROOT / "data" / "curated"
OCR_CACHE = ROOT / "data" / "staged" / "ocr_gate_results.jsonl"

def _safe_name(name: str) -> str:
    return re.sub(r"[^\w.\-]+", "_", str(name).strip()).strip("_") or "unknown"


def brand_seen_on_image(ocr_result, brand_patterns: list[str], min_h: int) -> bool:
    """OCR-гейт: текст бренда читается и не мелкий.

    brand_patterns — готовые регексы (литерал бренда + aliases_regex из
    каталога). Сравнение подстрокой здесь неверно: aliases_regex вида
    "(FNB|First National Bank)" как подстрока не встречается никогда.

    RapidOCR возвращает список элементов [box, text, score] (проверено на
    rapidocr_onnxruntime: box — 4 точки [[x,y],...]); порядок именно такой,
    а не (text, box).
    """
    for item in ocr_result:
        box, text = item[0], item[1]
        if box_height(box) < min_h:
            continue
        for pat in brand_patterns:
            if re.search(pat, str(text), re.IGNORECASE):
                return True
    return False


def box_height(box) -> int:
    """Высота бокса текста. RapidOCR отдаёт 4 точки [[x,y],...] (numpy)."""
    try:
        ys = [float(p[1]) for p in box]
        return int(max(ys) - min(ys)) if ys else 0
    except (TypeError, IndexError):
        return 0


def has_large_face(img) -> bool:
    """TODO: вызвать tools/brands/faces.py (YuNet) — отсев фото с лицами."""
    return False


def _hash_int(h) -> int:
    """ImageHash -> 64-битное число для бакетирования.

    В imagehash 4.3.2 у ImageHash нет __int__ (в старых версиях был
    .hash -> int); в этой версии .hash — bool-массив 8x8, упаковываем его
    вручную. Расстояние (Hamming) считается через ImageHash.__sub__.
    """
    v = 0
    for bit in h.hash.flatten():
        v = (v << 1) | int(bool(bit))
    return v


def phash_cluster(images: pd.DataFrame, threshold: int) -> pd.Series:
    """Кластеризация по перцептивному хешу (Hamming <= threshold).

    Прототип: попарное сравнение ок; для 10⁴+ фото — LSH/сортировка по хешу.
    """
    # обрезанное/битое изображение не должно ронять весь прогон
    hashes = {}
    for row in images.itertuples():
        try:
            hashes[row.file] = imagehash.phash(Image.open(row.file))
        except Exception:
            continue
    # Бакетирование по старшим 16 битам: сравниваем только внутри бакета и
    # с соседними, иначе при 10⁴+ фото попарное O(n²) не считается.
    buckets: dict[int, list[str]] = {}
    for f, h in hashes.items():
        buckets.setdefault(_hash_int(h) >> 48, []).append(f)
    cluster: dict[str, int] = {}
    cid = 0
    for key in sorted(buckets):
        cands = buckets[key] + buckets.get(key - 1, []) + buckets.get(key + 1, [])
        for f in buckets[key]:
            placed = next((cluster[c] for c in cands
                           if c in cluster and c != f
                           and hashes[f] - hashes[c] <= threshold), None)
            if placed is None:
                cid += 1
                placed = cid
            cluster[f] = placed
    return pd.Series(cluster, name="phash_cluster")


_OCR = None
_PATTERNS: dict[str, list[str]] = {}
_MIN_H = 24
_MAX_SIDE = 960


def _worker_init(patterns: dict[str, list[str]], min_h: int,
                 max_side: int) -> None:
    """Инициализация OCR в дочернем процессе.

    RapidOCR держит onnxruntime-сессию и не потокобезопасен, поэтому
    параллелим процессами: каждый воркер создаёт свой экземпляр один раз.

    `intra_op_num_threads=1` критично: по умолчанию onnxruntime поднимает
    пул потоков на все ядра, и 4 процесса дерутся за 6 физических ядер.
    Один поток на процесс + 6 процессов дают почти линейное ускорение.

    Замер на этой машине (12 логических / 6 физических ядер):
      native 1280px, intra_op=-1: 4.77 с/файл
      960px,        intra_op=1:   2.30 с/файл   (тот же текст распознан)
      640px,        intra_op=1:   1.73 с/файл   (теряет мелкий текст)
    """
    global _OCR, _PATTERNS, _MIN_H, _MAX_SIDE
    from rapidocr_onnxruntime import RapidOCR
    _OCR = RapidOCR(intra_op_num_threads=1)
    _PATTERNS = patterns
    _MIN_H = min_h
    _MAX_SIDE = max_side


def _ocr_image(file: str):
    """OCR с предварительным уменьшением до _MAX_SIDE по длинной стороне.

    Изображения с Commons — 1280px и крупнее, при этом исходный текст
    вывесок остаётся читаемым и в 960px. Уменьшение даёт ×2 по скорости
    без потери совпадений (проверено на выборке).
    """
    im = Image.open(file).convert("RGB")
    im.thumbnail((_MAX_SIDE, _MAX_SIDE), Image.LANCZOS)
    result, _ = _OCR(np.array(im))
    return result


def _check_one(item) -> dict | None:
    """OCR одного файла; None если бренд не найден или фото отброшено."""
    file, brand = item
    try:
        if has_large_face(Image.open(file)):
            return {"file": file, "brand": brand, "ocr_ok": False,
                    "reason": "face"}
        result = _ocr_image(file)
        if not brand_seen_on_image(result or [], _PATTERNS.get(brand, [brand]),
                                   _MIN_H):
            reason = "no_text" if not result else "no_match"
            return {"file": file, "brand": brand, "ocr_ok": False,
                    "reason": reason}
    except Exception as exc:
        return {"file": file, "brand": brand, "ocr_ok": False,
                "reason": f"error:{type(exc).__name__}"}
    return {"file": file, "brand": brand, "ocr_ok": True, "reason": "ok"}


def main() -> None:
    settings = load_settings()
    min_h = int(settings["ocr"]["min_text_height_px"])

    meta = pd.read_parquet(ENRICHED)
    meta = meta[meta.status == "ok"].reset_index(drop=True)
    catalog = load_brands_catalog().set_index("brand")

    # алиасы в каталоге — готовый регекс, резать по "|" нельзя
    patterns: dict[str, list[str]] = {}
    for brand in meta["brand"].unique():
        pats = [re.escape(brand)]
        raw_alias = catalog.loc[brand, "aliases_regex"] if brand in catalog.index else ""
        if isinstance(raw_alias, str) and raw_alias.strip():
            pats.append(raw_alias)
        patterns[brand] = pats

    items = list(zip(meta["file"], meta["brand"]))
    print(f"OCR-гейт: {len(items)} файлов", flush=True)

    # Чекпоинт: OCR — самая долгая стадия (часы), и обрыв на 90% не должен
    # означать пересчёт с нуля. Каждый результат дописывается в JSONL,
    # при перезапуске готовые файлы пропускаются.
    done: dict[str, dict] = {}
    if OCR_CACHE.exists():
        with OCR_CACHE.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                    done[rec["file"]] = rec
                except json.JSONDecodeError:
                    continue
        print(f"чекпоинт: {len(done)} файлов уже обработано")

    todo = [it for it in items if it[0] not in done]
    print(f"к обработке: {len(todo)}", flush=True)

    max_side = int(settings["ocr"].get("max_side_px", 960))
    # на 6 физических ядрах 6 процессов по 1 потоку быстрее, чем 4 процесса
    # с пулом потоков внутри: потоки дерутся за ядра и дают лишь ×1.5
    workers = int(settings["ocr"].get("workers", 0)) or max(
        1, min(6, (os.cpu_count() or 2) // 2))
    from concurrent.futures import ProcessPoolExecutor

    def _flush(batch: list[dict]) -> None:
        with OCR_CACHE.open("a", encoding="utf-8") as fh:
            for rec in batch:
                fh.write(json.dumps(rec, ensure_ascii=False) + chr(10))

    with ProcessPoolExecutor(max_workers=workers,
                             initializer=_worker_init,
                             initargs=(patterns, min_h, max_side)) as pool:
        buf: list[dict] = []
        for i, res in enumerate(pool.map(_check_one, todo, chunksize=8), 1):
            if res:
                done[res["file"]] = res
                buf.append(res)
            if len(buf) >= 200:
                _flush(buf)
                buf.clear()
            if i % 200 == 0:
                n_ok = sum(1 for r in done.values() if r["ocr_ok"])
                print(f"  обработано {len(done)}/{len(items)}, прошло {n_ok}",
                      flush=True)
        _flush(buf)

    kept = [r for r in done.values() if r["ocr_ok"]]
    if not kept:
        print("OCR-гейт: ни одно фото не прошло — проверьте ENRICHED и порог OCR")
        return
    # причины отсева — полезная метрика для отчёта
    from collections import Counter
    reasons = Counter(r["reason"] for r in done.values() if not r["ocr_ok"])
    print(f"причины отсева: {dict(reasons.most_common())}", flush=True)

    # meta уже содержит лицензию, автора, размеры — берём отфильтрованные
    # строки по file, а не пересобираем DataFrame только из file/brand
    kept = meta.set_index("file").loc[[k["file"] for k in kept]].reset_index()
    # Файл мог не доехать до машины (недокачанный tar, case-sensitive FS на
    # Linux против Windows): OCR тогда пишет error:FileNotFoundError, а
    # phash/раскладка падают на Image.open. Отбрасываем такие строки, иначе
    # готовый результат теряется из-за одного отсутствующего файла.
    missing = [f for f in kept["file"] if not Path(f).exists()]
    if missing:
        print(f"пропущено {len(missing)} файлов, отсутствующих на диске",
              flush=True)
        kept = kept[kept["file"].map(lambda f: Path(f).exists())]
    # industry нужна стадии 05 для партиционирования metadata.parquet
    kept["industry"] = kept["brand"].map(catalog["industry"]).fillna("unknown")
    # phash_cluster возвращает Series с индексом = путь к файлу, поэтому
    # переносим в DataFrame через map, а не прямым присваиванием (иначе NaN)
    clusters_by_file = phash_cluster(kept, settings["phash"]["hamming_threshold"])
    kept["phash_cluster"] = kept["file"].map(clusters_by_file)

    # сплиты по кластерам, не по файлам!
    clusters = kept["phash_cluster"].drop_duplicates().sample(frac=1.0, random_state=42)
    n = len(clusters)
    n_tr = int(n * settings["splits"]["train"])
    n_val = int(n * settings["splits"]["val"])
    assign = {c: s for c, s in zip(
        clusters,
        ["train"] * n_tr + ["val"] * n_val + ["test"] * (n - n_tr - n_val))}
    kept["split"] = kept["phash_cluster"].map(assign)

    CURATED.mkdir(parents=True, exist_ok=True)
    kept.to_parquet(CURATED / "splits.parquet", index=False)

    # раскладка в партиции industry/brand + WebP (пункт «сжатие данных»)
    for row in kept.itertuples():
        # industry уже посчитана через map выше; catalog.loc падал с KeyError,
        # потому что канонизация в 02 делает имя безопасным (_safe_name)
        industry = row.industry
        out = CURATED / "images" / _safe_name(industry) / _safe_name(row.brand)
        out.mkdir(parents=True, exist_ok=True)
        try:
            Image.open(row.file).convert("RGB").save(
                out / (Path(row.file).stem + ".webp"), "WEBP", quality=85
            )
        except Exception as exc:
            print(f"  не сконвертирован {Path(row.file).name}: "
                  f"{type(exc).__name__}", flush=True)
    print(f"кураторный датасет: {len(kept)} фото, "
          f"{kept.brand.nunique()} брендов; сплиты: "
          f"{kept.split.value_counts().to_dict()}")


if __name__ == "__main__":
    main()
