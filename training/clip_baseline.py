"""CLIP zero-shot baseline для long-tail брендов.

Промпт-инжиниринг без обучения: дешёвый базлайн для брендов с 1-3 фото,
для сравнения с дообученным классификатором (таблица в отчёте).

Выход: data/metrics/clip_baseline.json

Сравнение должно быть честным: классификатор обучается на подмножестве
классов (--min-class-size 3 в train_cls), поэтому baseline по умолчанию
считается на том же подмножестве. Иначе у CLIP 124 класса, у модели 64,
и цифры несопоставимы.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd
import torch
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from etl.common import load_settings

PROMPT = "a photo featuring the {} logo or brand sign"


@torch.no_grad()
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--min-class-size",
        type=int,
        default=3,
        help="тот же порог, что у train_cls: считать на тех же "
        "классах, иначе baseline несопоставим с моделью",
    )
    ap.add_argument(
        "--max-images",
        type=int,
        default=0,
        help="ограничить число тестовых фото (0 = все)",
    )
    ap.add_argument(
        "--manifest",
        default=None,
        help="путь к манифесту сплитов " "(по умолчанию data/curated/splits.parquet)",
    )
    args = ap.parse_args()

    settings = load_settings()["models"]["clip"]
    device = "cuda" if torch.cuda.is_available() else "cpu"

    import open_clip

    model, _, preprocess = open_clip.create_model_and_transforms(
        settings["arch"], pretrained="openai"
    )
    tokenizer = open_clip.get_tokenizer(settings["arch"])
    model = model.to(device).eval()

    manifest = Path(args.manifest or "data/curated/splits.parquet")
    if not manifest.exists():
        raise SystemExit(f"нет {manifest} — сначала etl/04")
    full = pd.read_parquet(manifest)

    # те же классы, что видит классификатор
    train_counts = full[full.split == "train"].brand.value_counts()
    keep = set(train_counts[train_counts >= args.min_class_size].index)
    test = full[(full.split == "test") & (full.brand.isin(keep))]
    if args.max_images:
        test = test.head(args.max_images)
    if test.empty:
        raise SystemExit("в тестовом сплите нет строк")

    brands = sorted(test.brand.unique())
    print(
        f"CLIP zero-shot: {len(test)} фото, {len(brands)} классов, " f"device {device}"
    )

    prompts = [PROMPT.format(b) for b in brands]
    ptext = tokenizer(prompts).to(device)
    pfeat = model.encode_text(ptext)
    pfeat = pfeat / pfeat.norm(dim=-1, keepdim=True)

    correct, correct5 = 0, 0
    for row in test.itertuples():
        img = preprocess(Image.open(row.file).convert("RGB")).unsqueeze(0).to(device)
        ifeat = model.encode_image(img)
        ifeat = ifeat / ifeat.norm(dim=-1, keepdim=True)
        sims = (ifeat @ pfeat.T).squeeze(0)
        order = sims.argsort(descending=True)
        correct += brands[int(order[0])] == row.brand
        correct5 += row.brand in {brands[int(i)] for i in order[:5]}

    n = len(test)
    out = {
        "arch": settings["arch"],
        "prompt": PROMPT,
        "min_class_size": args.min_class_size,
        "test_n": n,
        "n_classes": len(brands),
        "top1": round(correct / n, 4),
        "top5": round(correct5 / n, 4),
    }
    Path("data/metrics").mkdir(parents=True, exist_ok=True)
    with open("data/metrics/clip_baseline.json", "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2, ensure_ascii=False)
    print(out)


if __name__ == "__main__":
    main()
