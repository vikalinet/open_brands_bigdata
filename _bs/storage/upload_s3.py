"""
Загрузка результатов ETL в Yandex Object Storage (S3-совместимый).

Использование:
    python storage/upload_s3.py --bucket <имя_бакета> --prefix picvario/

Требуется:
    pip install boto3
    Переменные окружения (или ~/.aws/credentials):
        YAWS3_ACCESS_KEY / AWS_ACCESS_KEY_ID
        YAWS3_SECRET_KEY  / AWS_SECRET_ACCESS_KEY
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import boto3
from botocore.config import Config

# ── параметры Yandex Object Storage ──────────────────────────────────────────
S3_ENDPOINT = "https://storage.yandexcloud.net"
S3_REGION = "ru-central1"

# ── что загружаем ─────────────────────────────────────────────────────────────
UPLOAD_DIRS = [
    "output/annotations/snappy",
    "output/predictions/snappy",
    "output/metrics/parquet",
    "output/facts",
]
UPLOAD_FILES = [
    "output/dag.png",
    "output/report.json",
]


def make_client() -> boto3.client:
    """Создаёт S3-клиент для Yandex Object Storage."""
    ak = os.getenv("YAWS3_ACCESS_KEY") or os.getenv("AWS_ACCESS_KEY_ID")
    sk = os.getenv("YAWS3_SECRET_KEY") or os.getenv("AWS_SECRET_ACCESS_KEY")
    if not ak or not sk:
        sys.exit("ERROR: set YAWS3_ACCESS_KEY / YAWS3_SECRET_KEY env vars")
    return boto3.client(
        "s3",
        endpoint_url=S3_ENDPOINT,
        region_name=S3_REGION,
        aws_access_key_id=ak,
        aws_secret_access_key=sk,
        config=Config(signature_version="s3v4"),
    )


def ensure_bucket(client, bucket: str) -> None:
    """Создаёт бакет, если его нет."""
    try:
        client.head_bucket(Bucket=bucket)
        print(f"[bucket] '{bucket}' уже существует")
    except Exception:
        client.create_bucket(Bucket=bucket)
        print(f"[bucket] '{bucket}' создан")


def upload_dir(client, local_dir: Path, bucket: str, s3_prefix: str) -> int:
    """Рекурсивно загружает каталог в S3. Возвращает число файлов."""
    if not local_dir.exists():
        print(f"  [skip] {local_dir} не найден")
        return 0
    count = 0
    total_bytes = 0
    for f in sorted(local_dir.rglob("*")):
        if f.is_dir():
            continue
        rel = f.relative_to(local_dir.parent)
        key = f"{s3_prefix}{rel.as_posix()}"
        size = f.stat().st_size
        total_bytes += size
        client.upload_file(str(f), bucket, key)
        count += 1
        if size > 1_000_000:
            print(f"  ↑ {key}  ({size / 1_000_000:.1f} МБ)")
    print(f"  → {count} файлов, {total_bytes / 1_000:.1f} КБ всего")
    return count


def main():
    parser = argparse.ArgumentParser(description="Загрузка в Yandex Object Storage")
    parser.add_argument("--bucket", required=True, help="Имя бакета")
    parser.add_argument("--prefix", default="picvario/", help="Префикс ключей")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent.parent
    prefix = args.prefix.rstrip("/") + "/"

    client = make_client()
    ensure_bucket(client, args.bucket)

    t0 = time.time()
    total = 0

    print("\n=== Загрузка Parquet-таблиц ===")
    for d in UPLOAD_DIRS:
        local = root / d
        print(f"\n[{d}]")
        total += upload_dir(client, local, args.bucket, prefix)

    print("\n=== Загрузка отдельных файлов ===")
    for f in UPLOAD_FILES:
        local = root / f
        if local.exists():
            key = f"{prefix}{f}"
            client.upload_file(str(local), args.bucket, key)
            print(f"  ↑ {key}")
            total += 1

    elapsed = time.time() - t0
    print(f"\nГотово: {total} объектов за {elapsed:.1f}с")
    print(f"Проверить: aws s3 ls s3://{args.bucket}/{prefix} --endpoint-url {S3_ENDPOINT}")


if __name__ == "__main__":
    main()
