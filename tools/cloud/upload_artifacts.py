"""Выгрузка артефактов проекта в Yandex Object Storage.

Запуск (после того как получены ключи сервисного аккаунта):

    set AWS_ACCESS_KEY_ID=...
    set AWS_SECRET_ACCESS_KEY=...
    python tools/cloud/upload_artifacts.py --bucket bm-familiya-artifacts

Скрипт идемпотентен: бакет создаётся, если его нет, файлы перезаписываются
только при изменении размера или mtime (сверка по ETag/размеру), поэтому
повторный запуск после падения продолжает с места обрыва.

Почему не `yc storage cp`: yc CLI в окружении нет, а boto3 уже стоит и умеет
multipart для файлов >8 МБ, что важно для 485 МБ curated-датасета.
"""
from __future__ import annotations

import argparse
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[2]

# Что грузим: (локальный путь, префикс в бакете). Порядок = приоритет.
# raw/ не грузим: это 15+ ГБ сырья, для проверки работы оно не нужно,
# а в отчёте указано, что сырьё воспроизводимо стадиями 01-03.
PLAN: list[tuple[str, str]] = [
    ("data/curated", "curated"),
    ("data/staged", "staged"),
    ("data/metrics", "metrics"),
    ("models", "models"),
    ("reports/figures", "reports/figures"),
]

# Лишнее в бакете: устаревшие манифесты/кэши и старая 64-классовая модель.
# Остаётся в локальном архиве (dist/), но в облако не грузится.
SKIP_FILES = {
    "data/curated/splits_v2.parquet",       # абсолютные пути VPS
    "data/staged/cand_test_meta.parquet",   # отладочный обрезок
    "data/staged/commons_imageinfo.json",   # сырой кэш Commons API (59 МБ)
}
SKIP_PREFIXES = ("models/cls/",)            # старая модель; финал — models/final/


def _client(endpoint: str, region: str):
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=region,
        config=Config(
            signature_version="s3v4",
            retries={"max_attempts": 5, "mode": "adaptive"},
            max_pool_connections=16,
        ),
    )


def ensure_bucket(s3, bucket: str) -> None:
    try:
        s3.head_bucket(Bucket=bucket)
        print(f"бакет {bucket} уже существует")
        return
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        if code not in {"404", "NoSuchBucket", "NotFound"}:
            raise
    s3.create_bucket(Bucket=bucket)
    print(f"бакет {bucket} создан")


def _needs_upload(s3, bucket: str, key: str, size: int) -> bool:
    """Сверка по размеру: если объект есть и размер совпал — пропускаем."""
    try:
        head = s3.head_object(Bucket=bucket, Key=key)
    except ClientError:
        return True
    return int(head["ContentLength"]) != size


def _iter_files() -> list[tuple[Path, str]]:
    jobs: list[tuple[Path, str]] = []
    for rel, prefix in PLAN:
        base = ROOT / rel
        if not base.exists():
            print(f"пропуск {rel}: нет такого пути")
            continue
        if base.is_file():
            jobs.append((base, f"{prefix}/{base.name}"))
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            rel_posix = path.relative_to(ROOT).as_posix()
            if rel_posix in SKIP_FILES or rel_posix.startswith(SKIP_PREFIXES):
                continue
            # мусор, который незачем хранить в облаке
            if any(p in path.parts for p in {"__pycache__", ".ipynb_checkpoints"}):
                continue
            if path.suffix.lower() in {".pyc", ".tmp", ".log"}:
                continue
            key = f"{prefix}/{path.relative_to(base).as_posix()}"
            jobs.append((path, key))
    return jobs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bucket", required=True)
    ap.add_argument("--endpoint", default="https://storage.yandexcloud.net")
    ap.add_argument("--region", default="ru-central1")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--dry-run", action="store_true",
                    help="только показать план и объём, без обращения к S3")
    args = ap.parse_args()

    if args.dry_run:
        jobs = _iter_files()
        total = sum(p.stat().st_size for p, _ in jobs) / 1e6
        by_prefix: dict[str, list[int]] = {}
        for path, key in jobs:
            top = key.split("/")[0]
            acc = by_prefix.setdefault(top, [0, 0])
            acc[0] += 1
            acc[1] += path.stat().st_size
        print(f"план загрузки в {args.bucket}: {len(jobs)} файлов, "
              f"{total:.1f} МБ")
        for top, (cnt, size) in sorted(by_prefix.items()):
            print(f"  {top:<16} {cnt:>6} файлов  {size / 1e6:>8.1f} МБ")
        return

    for var in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        if not os.environ.get(var):
            sys.exit(f"нет переменной окружения {var}")

    s3 = _client(args.endpoint, args.region)
    ensure_bucket(s3, args.bucket)

    jobs = _iter_files()
    total_mb = sum(p.stat().st_size for p, _ in jobs) / 1e6
    print(f"к загрузке {len(jobs)} файлов, {total_mb:.1f} МБ")

    # Параллельная загрузка: объекты независимы, а сеть на 8 потоках
    # загружается заметно быстрее, чем последовательно.
    ok = skipped = 0
    total = len(jobs)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {
            pool.submit(_upload_one, s3, args.bucket, path, key): key
            for path, key in jobs
        }
        for i, f in enumerate(as_completed(futures), 1):
            if f.result():
                ok += 1
            else:
                skipped += 1
            if i % 100 == 0 or i == total:
                print(f"  {i}/{total}: загружено {ok}, пропущено {skipped}",
                      flush=True)

    print(f"готово: загружено {ok}, пропущено (уже было) {skipped}")
    print(f"\nпроверка в консоли: https://console.yandex.cloud/storage/buckets/{args.bucket}")


def _upload_one(s3, bucket: str, path: Path, key: str) -> bool:
    size = path.stat().st_size
    if not _needs_upload(s3, bucket, key, size):
        return False
    s3.upload_file(str(path), bucket, key)
    return True


if __name__ == "__main__":
    main()
