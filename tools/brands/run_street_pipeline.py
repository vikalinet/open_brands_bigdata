"""Фоновый пайплайн уличного слоя: ждёт дамп Commons, затем 01 -> 02.

Зачем нужен
-----------
Дамп commonswiki-latest-image.sql.gz весит ~18.9 ГБ и качается ~1.5 часа.
Запускать разбор «на живом» файле бессмысленно: gzip-ридер упирается в текущий
конец файла и останавливается, а потом всё равно приходится перезапускать.
Скрипт ждёт полного дампа и сам гоняет стадии, чтобы не сидеть у терминала.

Запуск (в фоне):
    nohup python tools/brands/run_street_pipeline.py > data/street_pipeline.log 2>&1 &
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DUMP = ROOT / "data" / "raw" / "commons_dump" / "commonswiki-latest-image.sql.gz"
EXPECTED = 18_921_390_341  # Content-Length с dumps.wikimedia.org (12.2026)
PARSE_OUT = ROOT / "data" / "staged" / "dump_parsed"
CAND_OUT = ROOT / "data" / "staged" / "candidates_meta"


def wait_for_dump(timeout_min: int = 300) -> bool:
    """Ждём, пока дамп дорастёт до полного размера.

    Раньше проверялась «стабильность» размера, но параллельная докачка
    пишет в отдельные part_* и склеивает их в конце: основной файл в это
    время не растёт, и проверка стабильности ошибочно решала, что дамп
    готов. Поэтому ждём именно EXPECTED байт.
    """
    deadline = time.time() + timeout_min * 60
    while time.time() < deadline:
        if DUMP.exists():
            size = DUMP.stat().st_size
            print(
                f"дамп: {size / 1e9:.2f} / {EXPECTED / 1e9:.2f} ГБ "
                f"({size / EXPECTED * 100:.1f}%)",
                flush=True,
            )
            if size >= EXPECTED:
                print("дамп скачан полностью", flush=True)
                return True
        time.sleep(30)
    print("таймаут ожидания дампа", flush=True)
    return DUMP.exists() and DUMP.stat().st_size >= EXPECTED


def run(cmd: list[str], log_name: str) -> int:
    print(f"\n=== {log_name} ===", flush=True)
    print(" ".join(cmd), flush=True)
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    # HADOOP_HOME подхватывается spark_session.py автоматически
    with (ROOT / "data" / f"{log_name}.log").open("w", encoding="utf-8") as fh:
        code = subprocess.call(
            cmd, cwd=str(ROOT), env=env, stdout=fh, stderr=subprocess.STDOUT
        )
    print(f"{log_name}: exit={code}", flush=True)
    return code


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--skip-wait", action="store_true", help="не ждать загрузки (дамп уже скачан)"
    )
    ap.add_argument(
        "--no-spark", action="store_true", help="только стадия 01 (разбор), без 02"
    )
    args = ap.parse_args()

    if not args.skip_wait:
        if not wait_for_dump():
            print("дамп не скачан — прервано", flush=True)
            return 1

    py = sys.executable
    code = run(
        [py, "etl/01_parse_commons_dump.py", "--out", str(PARSE_OUT)],
        "etl01_parse_full",
    )
    if code != 0:
        return code

    if not args.no_spark:
        code = run(
            [
                py,
                "etl/02_filter_candidates.py",
                "--dump",
                str(PARSE_OUT),
                "--out",
                str(CAND_OUT),
            ],
            "etl02_filter",
        )
        if code != 0:
            return code

    print("\nуличный слой: стадии 01-02 завершены", flush=True)
    print("далее вручную: 03 (лицензии+скачивание) и 04 (OCR-гейт)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
