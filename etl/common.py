"""Общие утилиты ETL: конфиг, зоны хранения, лицензии, S3.

Используется всеми стадиями etl/01..06. Окружение:
    BM_STORAGE=local   зоны лежат в ./data/<zone> (разработка);
    BM_STORAGE=s3      зоны лежат в s3://<bucket>/<zone> (прод).
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import boto3
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]


def load_settings() -> dict:
    with open(ROOT / "config" / "settings.yaml", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def load_brands_catalog() -> pd.DataFrame:
    path = ROOT / "config" / "brands_catalog.csv"

    if not path.exists():
        path = ROOT / "config" / "brands_catalog.example.csv"

    return pd.read_csv(path)


def zone(settings: dict, key: str) -> str:
    """Путь зоны данных: локально или в Object Storage."""
    name = settings["s3"]["zones"][key]

    if os.environ.get("BM_STORAGE", "local") == "s3":
        return f"s3://{settings['s3']['bucket']}/{name}"

    return str(ROOT / "data" / name)


def s3_client(settings: dict):
    return boto3.client(
        "s3",
        endpoint_url=settings["s3"]["endpoint"],
        aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
        region_name=settings["s3"]["region"],
    )


# ── Лицензии ────────────────────────────────────────────────────────────────


def normalize_license(raw: str | None) -> str:
    """Приведение строки лицензии к каноническому виду.

    Отбрасывает версию («CC BY 4.0» -> «ccby»), маппит редкие формы.
    """
    if not raw:
        return "unknown"

    s = raw.strip().lower()
    s = s.replace("creative commons", "cc").replace("public domain", "pd")
    s = s.replace(" ", "")
    # явные формы, которые нельзя вывести regex'ом
    aliases = {
        "cc-zero": "cc0",
        "cc01.0": "cc0",
        "cc0 1.0": "cc0",
        "publicdomain": "pd",
        "pd1.0": "pd",
        "pd-textlogo": "pd-textlogo",
        "pd-shape": "pd-textlogo",
        "pdm": "pdm",
        "pd-old-70": "pd",
    }

    if s in aliases:
        return aliases[s]

    # отбрасываем версию только когда она явно отделена от букв
    # (ccby4.0 -> ccby, ccby-sa4.0 -> ccby-sa), но НЕ трогаем cc0/pd:
    m = re.match(r"^(.*[a-z\-])(\d+(?:\.\d+)*)$", s)

    if m and len(m.group(1)) >= 4:
        s = m.group(1)

    return s or "unknown"


def license_allowed(license_norm: str, settings: dict) -> tuple[bool, bool]:
    """(пройден_лицензионный_фильтр, commercial_ok) по политике из конфига."""
    pol = settings["license"]
    allowed = (
        pol["allowed_research"] if pol["mode"] == "research" else pol["allowed_strict"]
    )
    ok = license_norm in {normalize_license(a) for a in allowed}
    commercial = license_norm in {normalize_license(a) for a in pol["commercial_ok"]}

    return ok, commercial
