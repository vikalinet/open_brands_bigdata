"""Экспорт артефактов моделей и метрик в Object Storage (требование задания).

Загружает models/ и metrics/ в бакет по зонам models/ и metrics/,
формирует manifest.json со списком и размерами файлов.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from etl.common import load_settings, s3_client


def main() -> None:
    settings = load_settings()
    client = s3_client(settings)
    bucket = settings["s3"]["bucket"]

    manifest = []
    for zone_key, local_dir in (("models", "models"), ("metrics", "data/metrics")):
        for path in Path(local_dir).rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(local_dir).as_posix()
            key = f"{settings['s3']['zones'][zone_key]}/{rel}"
            client.upload_file(str(path), bucket, key)
            manifest.append({"key": key, "size": path.stat().st_size})
            print(f"uploaded s3://{bucket}/{key}")

    client.put_object(
        Bucket=bucket,
        Key=f"{settings['s3']['zones']['models']}/manifest.json",
        Body=json.dumps(manifest, indent=2).encode(),
    )
    print(f"итого файлов: {len(manifest)}")


if __name__ == "__main__":
    main()
