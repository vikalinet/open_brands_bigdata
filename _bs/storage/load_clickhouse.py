"""
Загрузка Parquet-файлов из output/ в ClickHouse через clickhouse-client.

Использование:
    python storage/load_clickhouse.py [--host localhost] [--port 9000] [--ddl]

Данные передаются через stdin (INSERT ... FORMAT Parquet), поэтому серверу
не нужен доступ к локальным файлам.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "output"

# (таблица, glob для файлов, есть ли в данных колонка партиционирования)
TABLES = [
    ("picvario.annotations", "annotations/snappy/**/*.parquet"),
    ("picvario.predictions", "predictions/snappy/**/*.parquet"),
    ("picvario.metrics",     "metrics/parquet/**/*.parquet"),
    ("picvario.facts",       "facts/*.parquet"),
]


def clickhouse_cmd(host: str, port: int, query: str) -> list[str]:
    return [
        "clickhouse-client",
        "--host", host,
        "--port", str(port),
        "--query", query,
    ]


def insert_parquet(host: str, port: int, table: str, path: Path) -> bool:
    """INSERT ... FORMAT Parquet с передачей файла через stdin."""
    query = f"INSERT INTO {table} FORMAT Parquet"
    with open(path, "rb") as fh:
        result = subprocess.run(
            clickhouse_cmd(host, port, query),
            stdin=fh, capture_output=True, text=True,
        )
    if result.returncode != 0:
        print(f"  ERROR {path.name}: {result.stderr.strip()[:200]}", file=sys.stderr)
        return False
    return True


def query(host: str, port: int, sql: str) -> None:
    result = subprocess.run(
        clickhouse_cmd(host, port, sql), capture_output=True, text=True
    )
    if result.returncode != 0:
        print(f"  ERROR: {result.stderr.strip()[:200]}", file=sys.stderr)
    else:
        out = result.stdout.strip()
        if out:
            print(f"  {out}")


def main():
    parser = argparse.ArgumentParser(description="Загрузка Parquet → ClickHouse")
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=9000)
    parser.add_argument("--ddl", action="store_true",
                        help="Применить DDL из storage/clickhouse_ddl.sql")
    args = parser.parse_args()

    if args.ddl:
        ddl_file = ROOT / "storage" / "clickhouse_ddl.sql"
        if not ddl_file.exists():
            sys.exit(f"DDL не найден: {ddl_file}")
        print("[DDL] применяю clickhouse_ddl.sql ...")
        # clickhouse-client --multiquery выполняет несколько операторов из stdin
        with open(ddl_file, encoding="utf-8") as fh:
            result = subprocess.run(
                ["clickhouse-client", "--host", args.host,
                 "--port", str(args.port), "--multiquery"],
                stdin=fh, capture_output=True, text=True,
            )
        if result.returncode != 0:
            sys.exit(f"DDL error: {result.stderr.strip()[:400]}")
        print("[DDL] ок")

    loaded = 0
    for table, pattern in TABLES:
        files = sorted(OUTPUT.glob(pattern))
        if not files:
            print(f"[skip] {table}: нет файлов по '{pattern}'")
            continue
        print(f"\n[{table}] {len(files)} Parquet-файлов")
        for f in files:
            size_kb = f.stat().st_size / 1024
            if insert_parquet(args.host, args.port, table, f):
                print(f"  ok {f.name} ({size_kb:.0f} КБ)")
                loaded += 1

    print(f"\n=== Проверка ({loaded} файлов загружено) ===")
    for table, _ in TABLES:
        print(f"  {table}:", end=" ")
        query(args.host, args.port, f"SELECT count() FROM {table}")

    print("\n  brand_summary (top-5):")
    query(args.host, args.port,
          "SELECT domain, uniqExact(image_file) AS imgs, count() AS objs "
          "FROM picvario.annotations GROUP BY domain ORDER BY objs DESC LIMIT 5")


if __name__ == "__main__":
    main()
