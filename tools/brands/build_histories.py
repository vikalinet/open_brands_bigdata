"""Извлекает кривые обучения из логов train_cls.py в один JSON.

train_cls печатает по строке на эпоху в формате словаря Python; здесь они
собираются в data/metrics/histories.json для графиков отчёта.
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOGS = {
    "pretrain": ROOT / "data" / "train_pre_v2.log",
    "finetune_off": ROOT / "data" / "train_ft_v2.log",
    "finetune_street": ROOT / "data" / "train_ft_street_only.log",
    "finetune_64": ROOT / "data" / "train_ft_mcs3.log",
}
OUT = ROOT / "data" / "metrics" / "histories.json"
PATTERN = re.compile(r"\{'epoch'.*\}")


def main() -> None:
    result: dict[str, list[dict]] = {}
    for name, path in LOGS.items():
        rows: list[dict] = []
        if path.exists():
            text = path.read_text(encoding="utf-8", errors="replace")
            for line in text.splitlines():
                match = PATTERN.search(line)
                if not match:
                    continue
                try:
                    rows.append(ast.literal_eval(match.group(0)))
                except (ValueError, SyntaxError):
                    continue
        result[name] = rows
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    print({k: len(v) for k, v in result.items()})


if __name__ == "__main__":
    main()
