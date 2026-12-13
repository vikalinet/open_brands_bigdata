"""Восстановление скачанных packshots Open Food Facts по image_url.

Зачем
-----
Каталог `data/raw/openfoodfacts/` с фото был удалён при освобождении места
на диске под дамп Commons. Метаданные (`data/staged/off_meta`) целы: в них
есть `code`, `brand` и `image_url`, поэтому фото можно перекачать.

Используется та же функция `_download_one` из `etl/06_openfoodfacts.py`,
поэтому имена файлов и структура папок совпадают с исходными.

Запуск:
    python tools/brands/restore_off_photos.py
"""
from __future__ import annotations

import importlib.util
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from etl.common import load_settings

RAW_OFF = ROOT / "data" / "raw" / "openfoodfacts"
META = ROOT / "data" / "staged" / "off_meta"
OUT = ROOT / "data" / "staged" / "off_downloaded.parquet"


def _download_one(job) -> tuple[str, str | None]:
    """Скачать одно фото с ретраями.

    images.openfoodfacts.org периодически обрывает соединение (ConnectionError)
    и отвечает медленнее таймаута, поэтому _download_one из etl/06 без
    повторов здесь не годится: из 236 фото скачалось только 47.
    """
    import re
    import time

    session, out_root, code, brand, url = job
    if not url or not brand:
        return code, None
    out_dir = Path(out_root) / str(brand)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{re.sub(r'[^\w.-]', '_', str(code))}.jpg"
    if target.exists() and target.stat().st_size > 0:
        return code, str(target)
    for attempt in range(3):
        try:
            r = session.get(url, timeout=15)
            if r.status_code == 200 and r.content:
                target.write_bytes(r.content)
                return code, str(target)
        except requests.RequestException:
            pass
        time.sleep(1.0)
    return code, None


def main() -> int:
    settings = load_settings()

    meta = pd.read_parquet(META)
    meta = meta[["code", "brand", "image_url"]].drop_duplicates("code")
    print(f"к восстановлению: {len(meta)} фото, брендов: {meta.brand.nunique()}")

    session = requests.Session()
    session.headers["User-Agent"] = settings["collect"]["user_agent"]
    jobs = [(session, RAW_OFF, r.code, r.brand, r.image_url)
            for r in meta.itertuples()]

    with ThreadPoolExecutor(12) as pool:
        results = dict(pool.map(_download_one, jobs))

    rows = [{"code": r.code, "brand": r.brand, "file": results[r.code]}
            for r in meta.itertuples() if results.get(r.code)]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_parquet(OUT, index=False)

    print(f"скачано: {len(rows)} / {len(meta)}")
    print(f"метаданные: {OUT}")
    return 0 if rows else 1


if __name__ == "__main__":
    sys.exit(main())
