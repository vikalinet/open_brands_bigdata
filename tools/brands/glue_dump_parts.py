"""Потоковая склейка part_* в основной файл дампа Commons.

Почему отдельный скрипт
-----------------------
Склейка внутри fetch_dump_parallel.py делала `part.read_bytes()` — читала
4 ГБ в память целиком, из-за чего процесс вставал. Здесь копирование идёт
блоками по 8 МБ.

Запуск:
    python tools/brands/glue_dump_parts.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DUMP_DIR = ROOT / "data" / "raw" / "commons_dump"
DUMP = DUMP_DIR / "commonswiki-latest-image.sql.gz"
TOTAL = 18_921_390_341

CHUNK = 8 * 1024 * 1024


def main() -> int:
    parts = sorted(DUMP_DIR.glob("part_*"))

    if not parts:
        print("нет файлов part_* — склеивать нечего")
        return 0

    have = DUMP.stat().st_size if DUMP.exists() else 0
    expected_parts = sum(p.stat().st_size for p in parts)
    print(f"основной файл: {have / 1e9:.2f} ГБ, части: {expected_parts / 1e9:.2f} ГБ")

    if have + expected_parts != TOTAL:
        print(f"ВНИМАНИЕ: {have} + {expected_parts} != {TOTAL}")

    with DUMP.open("ab") as out:
        for part in parts:
            size = part.stat().st_size
            copied = 0

            with part.open("rb") as src:
                while True:
                    block = src.read(CHUNK)

                    if not block:
                        break

                    out.write(block)
                    copied += len(block)

            if copied != size:
                print(f"ОШИБКА: {part.name} скопировано {copied} из {size}")
                return 1

            out.flush()
            part.unlink()
            print(f"склеено {part.name}: {size / 1e9:.2f} ГБ")

    final = DUMP.stat().st_size
    print(f"итог: {final} байт (ожидалось {TOTAL})")

    if final != TOTAL:
        print("ВНИМАНИЕ: размер не совпал — дамп может быть повреждён")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
