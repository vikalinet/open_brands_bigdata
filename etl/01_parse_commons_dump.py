"""Стадия 01: SQL-дамп Wikimedia Commons -> Parquet (staged/dump_parsed).

Закрывает пункты критерия «обработка данных»:
  1. изменение типа файлов (SQL-дамп -> Parquet);
  2. определение схемы (явная pyarrow-схема, schema-on-write);
  3. сжатие (Parquet + ZSTD);
  4. партиционирование (по первой букве имени файла — против small files).

Почему не Spark на этой стадии
------------------------------
Дамп — один gzip-файл (~19 ГБ, ~110 млн строк). Gzip НЕ распараллеливается
(нельзя сплитить по байтам и читать с середины), поэтому любой Spark-ридер
всё равно прочитает его ОДНИМ таском на драйвере, а затем попытается уложить
110 млн кортежей в память Python — это гарантированный OOM на ноутбуке.
Поэтому парсинг потоковый (pyarrow-батчи), а Spark подключается дальше
(стадии 02–05), где он реально даёт выигрыш на фильтрации и join.

Схема выходной таблицы:
    img_name    string   — имя файла в Commons ("MTN shop.jpg")
    img_size    int64    — размер в байтах
    img_width   int32
    img_height  int32
    first_letter string  — первая буква img_name (ключ партиции)

Вход:  data/raw/commons_dump/commonswiki-latest-image.sql.gz
Выход: data/staged/dump_parsed/first_letter=<X>/*.parquet

Запуск:
    python etl/01_parse_commons_dump.py
    python etl/01_parse_commons_dump.py --limit-rows 2000000   # тест
"""

from __future__ import annotations

import argparse
import gzip
import re
import sys
import time
from pathlib import Path

import ahocorasick

import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DUMP = ROOT / "data" / "raw" / "commons_dump" / "commonswiki-latest-image.sql.gz"
OUT = ROOT / "data" / "staged" / "dump_parsed"

# Кортеж строки таблицы image: ('Имя_файла.jpg', size, width, height, ...)
# \\. — экранированные апострофы/слэши внутри имени файла.
TUPLE_RE = re.compile(r"\('((?:[^'\\]|\\.)*)',(\d+),(\d+),(\d+),")

# Явная схема (schema-on-write): типы фиксированы, inferSchema не нужен.
# first_letter здесь НЕ пишем: колонка хранится в имени партиции, а дубль
# в теле файла даёт "incompatible types: string vs dictionary" при чтении.
SCHEMA = pa.schema(
    [
        ("img_name", pa.string()),
        ("img_size", pa.int64()),
        ("img_width", pa.int32()),
        ("img_height", pa.int32()),
    ]
)

BATCH_ROWS = 500_000  # сколько строк держим в памяти перед сбросом на диск

# разделитель кортежей в дампе MariaDB: закрывающая скобка, запятая, перенос
SEP = ")," + chr(10) + "("

# метасимволы регекса: алиас с любым из них — «сложный», для Aho-Corasick
# (поиск литералов) не подходит, его обрабатывает стадия 02
_REGEX_META = set("[](){}*+?\\")


def _first_letter(name: str) -> str:
    """Ключ партиции: первая буква имени в нижнем регистре (a–z, иначе 'other')."""
    ch = name[:1].lower()
    return ch if ch.isalpha() and ch.isascii() else "other"


def _flush(buffers: dict[str, list], out_root: Path, part_idx: dict[str, int]) -> int:
    """Сбросить накопленные строки в Parquet-партиции. Возвращает число строк."""
    total = 0
    for letter, rows in buffers.items():
        if not rows:
            continue
        cols = list(zip(*rows))
        table = pa.table(
            {
                "img_name": pa.array(cols[0], pa.string()),
                "img_size": pa.array(cols[1], pa.int64()),
                "img_width": pa.array(cols[2], pa.int32()),
                "img_height": pa.array(cols[3], pa.int32()),
            },
            schema=SCHEMA,
        )
        part_dir = out_root / f"first_letter={letter}"
        part_dir.mkdir(parents=True, exist_ok=True)
        idx = part_idx.get(letter, 0)
        pq.write_table(table, part_dir / f"part-{idx:04d}.parquet", compression="zstd")
        part_idx[letter] = idx + 1
        total += len(rows)
        rows.clear()
    return total


def _load_brand_keywords():
    """Aho-Corasick автомат по буквальным именам брендов.

    Почему не regex-предфильтр:
      - regex из 750 альтернатив (10 КБ паттерна) на ОДНОМ имени файла
        даёт ~0.66 мс/имя, то есть ~20 часов на 110 млн строк;
      - Aho-Corasick ищет все слова за O(len(text)) — на порядок быстрее.

    В автомат попадают только буквальные подстроки: сложные регекс-алиасы
    (с [ ] ( ) * + ?) не годятся для AC, они обрабатываются на стадии 02.
    """
    from etl.common import load_brands_catalog

    words: set[str] = set()
    for row in load_brands_catalog().to_dict("records"):
        brand = str(row.get("brand") or "").strip()
        alias = str(row.get("aliases_regex") or "").strip()
        if brand:
            words.add(brand.lower())
        # метасимволы регекса — признак сложного алиаса: такой не кладём в AC
        if alias and "|" not in alias and not (_REGEX_META & set(alias)):
            words.add(alias.lower())
    if not words:
        return None
    automaton = ahocorasick.Automaton()
    for w in sorted(words, key=len, reverse=True):
        automaton.add_word(w, w)
    automaton.make_automaton()
    return automaton


def parse(
    dump_path: Path,
    out_root: Path,
    limit_rows: int = 0,
    brands_only: bool = False,
    report_every: int = 200,
) -> int:
    out_root.mkdir(parents=True, exist_ok=True)
    buffers: dict[str, list] = {}
    part_idx: dict[str, int] = {}
    total = 0  # записано в Parquet
    seen = 0  # просмотрено кортежей (для отчёта о big data)
    since_flush = 0
    segs = 0
    started = time.time()
    automaton = _load_brand_keywords() if brands_only else None

    with gzip.open(dump_path, "rt", encoding="utf-8", errors="replace") as fh:
        buf = ""
        while chunk := fh.read(1 << 22):  # 4 MiB
            buf += chunk
            # Режем по границе кортежей, чтобы не разорвать строку посередине.
            # Формат дампа MariaDB: INSERT INTO `image` VALUES, затем кортежи
            # через запятую и перенос строки. Разделитель собран из chr(10),
            # чтобы не путать экранирование в этом файле.
            cut = buf.rfind(SEP)
            if cut == -1:
                continue
            segment, buf = buf[: cut + 2], buf[cut + 2 :]
            segs += 1

            # Дешёвый предфильтр по всему сегменту: AC по 4 МБ — это O(n),
            # а TUPLE_RE.findall приходится тянуть по кортежам с metadata
            # (блоб ~1.5 КБ), что в разы дороже. Если бренда нет нигде в
            # сегменте, разбирать его незачем.
            if automaton is not None and not next(
                automaton.iter(segment.lower()), None
            ):
                seen += segment.count(SEP) + 1
                continue

            rows = TUPLE_RE.findall(segment)
            seen += len(rows)
            for name, size, width, height in rows:
                if automaton is not None and not next(
                    automaton.iter(name.lower()), None
                ):
                    continue
                buffers.setdefault(_first_letter(name), []).append(
                    (
                        name,
                        int(size),
                        int(width),
                        int(height),
                    )
                )
                total += 1
                since_flush += 1
                if limit_rows and total >= limit_rows:
                    break
            if limit_rows and total >= limit_rows:
                print(f"достигнут лимит {limit_rows:,} строк", flush=True)
                break
            if since_flush >= BATCH_ROWS:
                _flush(buffers, out_root, part_idx)
                since_flush = 0
            if segs % report_every == 0:
                elapsed = time.time() - started
                speed = seen / max(elapsed, 1e-9)
                print(
                    f"сегментов {segs:,} | кортежей {seen:,} | "
                    f"записано {total:,} | {speed:,.0f} корт./с | "
                    f"{elapsed / 60:.1f} мин",
                    flush=True,
                )
        # хвост файла
        if not limit_rows or total < limit_rows:
            for name, size, width, height in TUPLE_RE.findall(buf):
                seen += 1
                if automaton is not None and not next(
                    automaton.iter(name.lower()), None
                ):
                    continue
                buffers.setdefault(_first_letter(name), []).append(
                    (
                        name,
                        int(size),
                        int(width),
                        int(height),
                    )
                )
                total += 1
                if limit_rows and total >= limit_rows:
                    break

    _flush(buffers, out_root, part_idx)
    elapsed = time.time() - started
    print(
        f"записано строк: {total:,} за {elapsed:.0f} с "
        f"({seen / max(elapsed, 1):,.0f} корт./с просмотра)",
        flush=True,
    )
    print(f"просмотрено кортежей до фильтра: {seen:,}")
    print(f"партиций first_letter: {len(part_idx)}")
    print(f"Parquet: {out_root}")
    return total


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dump", default=str(DUMP), help="путь к *.sql.gz")
    ap.add_argument("--out", default=str(OUT), help="каталог Parquet-партиций")
    ap.add_argument(
        "--limit-rows",
        type=int,
        default=0,
        help="остановиться после N записанных строк (тест)",
    )
    ap.add_argument(
        "--report-every",
        type=int,
        default=200,
        help="печатать прогресс каждые N сегментов (0 = молчать)",
    )
    ap.add_argument(
        "--all-rows",
        action="store_true",
        help="писать КАЖДЫЙ кортеж дампа (для отчёта о big data; "
        "полный дамп ~110 млн строк занимает часы)",
    )
    args = ap.parse_args()

    dump_path = Path(args.dump)
    if not dump_path.exists():
        raise SystemExit(f"нет дампа: {dump_path}")
    parse(
        dump_path,
        Path(args.out),
        args.limit_rows,
        brands_only=not args.all_rows,
        report_every=args.report_every,
    )


if __name__ == "__main__":
    main()
