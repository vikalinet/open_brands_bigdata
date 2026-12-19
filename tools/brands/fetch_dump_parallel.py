"""Параллельная докачка дампа Commons по Range-запросам.

Зачем
-----
Одиночный curl с dumps.wikimedia.org выдаёт ~1 МБ/с, из-за чего 17,6 ГиБ
качаются несколько часов. Разбиваем остаток на диапазоны и тянем их
параллельно, затем склеиваем.

Ограничение сервера
-------------------
dumps.wikimedia.org отдаёт **429 Too Many Requests** при >3 одновременных
соединениях с одного IP. Поэтому по умолчанию 3 потока, а каждая часть
докачивается через `curl -C -` при обрыве/429 с паузой.

Запуск:
    python tools/brands/fetch_dump_parallel.py
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DUMP = ROOT / "data" / "raw" / "commons_dump" / "commonswiki-latest-image.sql.gz"
# Основной dumps.wikimedia.org после серии запросов отвечает 429 и рвёт
# TLS-соединение (curl exit 35); зеркало your.org отдаёт тот же файл
# (Content-Length 18 921 390 341) и поддерживает Range (206).
URL = (
    "https://dumps.wikimedia.your.org/commonswiki/latest/"
    "commonswiki-latest-image.sql.gz"
)
TOTAL = 18_921_390_341  # Content-Length дампа
MAX_PARALLEL = 3


def fetch_part(part: Path, start: int, end: int) -> bool:
    """Качает диапазон [start, end] в part.

    --retry-all-errors нужен, потому что сервер отвечает 429 при >3
    соединениях и обрывает часть запросов; curl сам повторит.
    """
    expected = end - start + 1
    cmd = [
        "curl",
        "-s",
        "--retry",
        "10",
        "--retry-delay",
        "10",
        "--retry-all-errors",
        "--max-time",
        "7200",
        "-r",
        f"{start}-{end}",
        "-o",
        str(part),
        URL,
    ]
    subprocess.call(cmd)
    got = part.stat().st_size if part.exists() else 0
    print(f"  {part.name}: {got / 1e6:.0f} / {expected / 1e6:.0f} МБ", flush=True)

    return got >= expected


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--parts", type=int, default=MAX_PARALLEL)
    args = ap.parse_args()
    parts = max(1, min(args.parts, MAX_PARALLEL))

    have = DUMP.stat().st_size if DUMP.exists() else 0

    if have >= TOTAL:
        print(f"дамп уже скачан: {have} байт")
        return 0

    rem = TOTAL - have
    step = rem // parts
    print(
        f"есть {have / 1e9:.2f} ГБ из {TOTAL / 1e9:.2f} ГБ, "
        f"остаток {rem / 1e9:.2f} ГБ -> {parts} частей",
        flush=True,
    )

    ranges = []

    for i in range(parts):
        start = have + i * step
        end = TOTAL - 1 if i == parts - 1 else start + step - 1
        ranges.append((DUMP.parent / f"part_{i:02d}", start, end))

    # части качаются параллельно (не более MAX_PARALLEL — иначе 429)
    results: dict[str, bool] = {}

    def worker(item):
        part, start, end = item
        results[part.name] = fetch_part(part, start, end)

    threads = [threading.Thread(target=worker, args=(r,)) for r in ranges]

    for th in threads:
        th.start()

    for th in threads:
        th.join()

    if not all(results.values()):
        print(
            "есть недокачанные части:",
            [k for k, v in results.items() if not v],
            flush=True,
        )
        return 1

    with DUMP.open("ab") as out:
        for part, start, end in ranges:
            out.write(part.read_bytes())
            part.unlink()
            print(f"склеено {part.name}", flush=True)

    final = DUMP.stat().st_size
    print(f"готово: {final} байт (ожидалось {TOTAL})", flush=True)

    return 0 if final == TOTAL else 1


if __name__ == "__main__":
    sys.exit(main())
