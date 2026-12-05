"""CLIP zero-shot baseline для long-tail брендов.

Промпт-инжиниринг без обучения: дешёвый базлайн для брендов с 1-3 фото,
для сравнения с дообученным классификатором (таблица в отчёте).

Выход: data/metrics/clip_baseline.json
"""
from __future__ import annotations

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
    settings = load_settings()["models"]["clip"]
    device = "cuda" if torch.cuda.is_available() else "cpu"

    import open_clip
    model, _, preprocess = open_clip.create_model_and_transforms(
        settings["arch"], pretrained="openai")
    tokenizer = open_clip.get_tokenizer(settings["arch"])
    model = model.to(device).eval()

    test = pd.read_parquet("data/curated/splits.parquet")
    test = test[test.split == "test"]
    brands = sorted(test.brand.unique())

    prompts = [PROMPT.format(b) for b in brands]
    ptext = tokenizer(prompts).to(device)
    pfeat = model.encode_text(ptext)
    pfeat = pfeat / pfeat.norm(dim=-1, keepdim=True)

    correct = 0
    for row in test.itertuples():
        img = preprocess(Image.open(row.file).convert("RGB")).unsqueeze(0).to(device)
        ifeat = model.encode_image(img)
        ifeat = ifeat / ifeat.norm(dim=-1, keepdim=True)
        top1 = brands[int((ifeat @ pfeat.T).argmax())]
        correct += top1 == row.brand

    acc = correct / max(1, len(test))
    out = {"arch": settings["arch"], "test_n": len(test), "top1": acc}
    Path("data/metrics").mkdir(parents=True, exist_ok=True)
    json.dump(out, open("data/metrics/clip_baseline.json", "w"), indent=2)
    print(out)


if __name__ == "__main__":
    main()
