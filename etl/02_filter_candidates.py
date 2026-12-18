"""Стадия 02: фильтрация кандидатов по каталогу брендов.

Вход:  data/staged/dump_parsed/ + config/brands_catalog.csv
Выход: data/staged/candidates_meta/ (Parquet, партиции по first_letter) +
       data/metrics/candidates_per_brand.csv (первая визуализация отчёта)

Почему не Spark с каскадом when()
--------------------------------
На 1.93 млн строк и ~900 правил Spark не справляется:
  - Janino не компилирует каскад такой длины
    ("InternalCompilerException: Compiling processNext()");
  - в interpreted mode (`spark.sql.codegen.wholeStage=false`) прогон
    не укладывался в 10+ минут и не показывал прогресса.
Pandas здесь уместен: 1.93 млн имён — это ~200 МБ, а канонизация через
Aho-Corasick (pyahocorasick) выполняется за один проход по строке.

Почему НЕ crossJoin
-------------------
Наивный `dump.crossJoin(catalog)` на 151 млн строк × 459 брендов даёт
~7·10¹⁰ промежуточных строк — гарантированный OOM.

Алгоритм
--------
1. Aho-Corasick по БУКВАЛЬНЫМ именам и алиасам: находит все совпадения
   за O(len(name)), проверяет границы слов (иначе «chi» ловится в «chicken»).
2. Из совпадений берётся самое длинное: «First National Bank» важнее «FNB».
3. Сложные регекс-алиасы (со скобками/кванторами) проверяются отдельно
   только для строк, где AC ничего не нашёл.
4. deny_regex бренда отсекает ложные срабатывания («Albany» — город).
5. Запись партициями по первой букве (против small files на чтении).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import ahocorasick
import pandas as pd
import pyarrow as pa

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from etl.common import load_brands_catalog, load_settings

ROOT = Path(__file__).resolve().parents[1]
PARSED = ROOT / "data" / "staged" / "dump_parsed"
OUT = ROOT / "data" / "staged" / "candidates_meta"
METRICS = ROOT / "data" / "metrics"

# метасимволы регекса: алиас с любым из них в AC не кладём
_REGEX_META = set("[](){}*+?\\|")

SCHEMA = pa.schema(
    [
        ("img_name", pa.string()),
        ("img_size", pa.int64()),
        ("img_width", pa.int32()),
        ("img_height", pa.int32()),
        ("brand", pa.string()),
    ]
)


def _s(value) -> str:
    """Ячейка каталога -> строка (pandas читает пустые как NaN)."""
    if value is None:
        return ""
    if isinstance(value, float) and value != value:
        return ""
    return str(value).strip()


def _safe_name(name: str) -> str:
    """Имя бренда -> безопасное имя папки/класса (Windows-совместимо)."""
    return re.sub(r"[^\w.\-]+", "_", name.strip()).strip("_") or "unknown"


class Matcher:
    """Канонизация имени файла в бренд: AC по литералам + regex для сложных."""

    def __init__(self, catalog_rows: list[dict]):
        self.auto = ahocorasick.Automaton()
        self.complex: list[tuple[re.Pattern, str, re.Pattern | None]] = []
        self._complex_raw: list[str] = []
        self.deny_cache: dict[str, re.Pattern | None] = {}

        for row in catalog_rows:
            name = _s(row.get("brand"))
            if not name:
                continue
            canon = _safe_name(name)
            deny = _s(row.get("deny_regex"))
            if deny and deny not in self.deny_cache:
                self.deny_cache[deny] = re.compile(f"(?i)(?:{deny})")

            # буквальные алиасы -> автомат
            literals = {name.lower()}
            alias = _s(row.get("aliases_regex"))
            if alias and alias.lower() != name.lower():
                if _REGEX_META & set(alias):
                    self.complex.append(
                        (
                            re.compile(f"(?:{alias})", re.IGNORECASE),
                            canon,
                            self.deny_cache.get(deny) if deny else None,
                        )
                    )
                    self._complex_raw.append(alias)
                else:
                    literals.add(alias.lower())
            for lit in literals:
                if lit:
                    # value: (длина литерала, canon, deny-regex|None)
                    self.auto.add_word(
                        lit,
                        (len(lit), canon, self.deny_cache.get(deny) if deny else None),
                    )
        self.auto.make_automaton()
        # 366 сложных алиасов, проверяемых по одному, давали ~2.7 тыс. строк/с
        # (12 мин на 1.93 млн). Один объединённый паттерн отсекает почти все
        # строки за проход, а перебор нужен только для совпавших.
        # (?i) ставим ОДИН раз в начале: если каждый алиас уже содержит
        # (?i), объединение падает с "global flags not at the start"
        self.complex_any = (
            re.compile("(?:" + "|".join(self._complex_raw) + ")", re.IGNORECASE)
            if self._complex_raw
            else None
        )

    @staticmethod
    def _word_boundaries(name: str, start: int, end: int) -> bool:
        """Совпадение стоит на границах слов (не внутри другого слова)."""
        before_ok = start == 0 or not name[start - 1].isalnum()
        after_ok = end + 1 >= len(name) or not name[end + 1].isalnum()
        return before_ok and after_ok

    def __call__(self, name: str) -> str | None:
        low = name.lower()
        best: tuple[int, str] | None = None
        for end_idx, (length, canon, deny_re) in self.auto.iter(low):
            start = end_idx - length + 1
            if not self._word_boundaries(low, start, end_idx):
                continue
            if deny_re is not None and deny_re.search(low):
                continue
            if best is None or length > best[0]:
                best = (length, canon)
        if best is not None:
            return best[1]
        # сложные алиасы: только если AC ничего не дал и есть хоть одно
        # совпадение объединённого паттерна
        if self.complex_any is not None and self.complex_any.search(low):
            for pattern, canon, deny_re in self.complex:
                if deny_re is not None and deny_re.search(low):
                    continue
                if pattern.search(low):
                    return canon
        return None


def _first_letter(name: str) -> str:
    ch = name[:1].lower()
    return ch if ch.isalpha() and ch.isascii() else "other"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dump", default=str(PARSED), help="каталог Parquet со стадии 01")
    ap.add_argument("--out", default=str(OUT), help="каталог Parquet-кандидатов")
    ap.add_argument(
        "--chunk", type=int, default=500_000, help="строк на батч при записи"
    )
    args = ap.parse_args()

    settings = load_settings()
    min_w = int(settings["collect"]["min_width_px"])

    catalog_rows = load_brands_catalog().to_dict("records")
    matcher = Matcher(catalog_rows)
    print(f"правил: {len(matcher.auto)} литералов, {len(matcher.complex)} regex")

    df = pd.read_parquet(args.dump)
    print(f"входных строк: {len(df):,}".replace(",", " "))

    # канонизация с прогрессом: 1.93 млн строк идут несколько минут
    import time

    names = df["img_name"].tolist()
    brands: list[str | None] = []
    t0 = time.time()
    step = 200_000
    for i, name in enumerate(names):
        brands.append(matcher(name))
        if (i + 1) % step == 0:
            print(
                f"  канонизировано {i + 1:,} / {len(names):,} "
                f"({(i + 1) / max(time.time() - t0, 1e-9):,.0f} строк/с)",
                flush=True,
            )
    df["brand"] = brands
    df = df[df["brand"].notna()]
    print(f"с брендом: {len(df):,}".replace(",", " "))

    # качество: достаточно крупные картинки
    df = df[df["img_width"] >= min_w]
    print(f"после фильтра по ширине >= {min_w}: {len(df):,}".replace(",", " "))

    # запись партициями по первой букве (против small files)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    df["first_letter"] = df["img_name"].map(_first_letter)
    df = df[
        ["img_name", "img_size", "img_width", "img_height", "brand", "first_letter"]
    ]
    df.to_parquet(out, partition_cols=["first_letter"], index=False, compression="zstd")
    print(f"записано партиций: {df['first_letter'].nunique()}")

    # метрика: кандидатов на бренд
    METRICS.mkdir(parents=True, exist_ok=True)
    stats = (
        df.groupby("brand")
        .size()
        .reset_index(name="count")
        .sort_values("count", ascending=False)
    )
    stats.to_csv(METRICS / "candidates_per_brand.csv", index=False)
    print(f"брендов: {len(stats)}")
    print(stats.head(20).to_string(index=False))
    print(f"метрика: {METRICS / 'candidates_per_brand.csv'}")


if __name__ == "__main__":
    main()
