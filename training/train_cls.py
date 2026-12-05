"""Обучение классификатора брендов (timm + PyTorch), 2 стадии.

Стадия pretrain  : public_logos + Open Food Facts + синтетика, БЕЗ африканских
                   брендов — чтобы прирост от transfer learning был виден.
Стадия finetune  : curated африканские бренды, class weights для long-tail.

Запуск (GPU-конфигурация DataSphere):
    python training/train_cls.py --stage pretrain
    python training/train_cls.py --stage finetune

Выход: models/cls/checkpoint.pt + classes.json + metrics/cls/<stage>.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import pandas as pd
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler
from torchvision import transforms

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from etl.common import load_settings


class BrandDataset(Dataset):
    def __init__(self, meta: pd.DataFrame, img_size: int, train: bool):
        self.meta = meta.reset_index(drop=True)
        self.classes = sorted(meta.brand.unique())
        self.label_map = {b: i for i, b in enumerate(self.classes)}
        aug = [transforms.RandomResizedCrop(img_size, scale=(0.7, 1.0)),
               transforms.ColorJitter(0.2, 0.2, 0.2),
               transforms.RandomRotation(10)]
        self.tf = transforms.Compose(
            aug + ([transforms.RandomHorizontalFlip()] if train else []) +
            [transforms.ToTensor(),
             transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])])

    def __len__(self):
        return len(self.meta)

    def __getitem__(self, i):
        row = self.meta.iloc[i]
        img = Image.open(row.file).convert("RGB")
        return self.tf(img), self.label_map[row.brand]


def load_manifest(stage: str) -> pd.DataFrame:
    """Источник примеров по стадии. TODO: подставить свои зоны S3."""
    if stage == "pretrain":
        frames = [pd.read_parquet("data/staged/off_meta.parquet"),
                  pd.read_parquet("data/synthetic/meta.parquet")]
        return pd.concat(frames, ignore_index=True)
    return pd.read_parquet("data/curated/splits.parquet")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["pretrain", "finetune"], required=True)
    args = ap.parse_args()

    settings = load_settings()["models"]["cls"]
    device = "cuda" if torch.cuda.is_available() else "cpu"

    train_df = load_manifest(args.stage)
    train_df = train_df[train_df.split == "train"] if "split" in train_df else train_df

    ds = BrandDataset(train_df, settings["img_size"], train=True)
    epochs = settings["epochs_pretrain" if args.stage == "pretrain" else "epochs_finetune"]

    # class weights: long-tail бренды с 1-3 фото
    counts = train_df.brand.value_counts()
    weights = train_df.brand.map(lambda b: 1.0 / counts[b]).values
    sampler = WeightedRandomSampler(weights, len(train_df))

    dl = DataLoader(ds, batch_size=settings["batch"], sampler=sampler,
                    num_workers=4, pin_memory=True)

    import timm
    model = timm.create_model(settings["arch"], pretrained=True,
                              num_classes=len(ds.classes)).to(device)

    criterion = nn.CrossEntropyLoss(label_smoothing=0.1)
    opt = torch.optim.AdamW(model.parameters(), lr=settings["lr"])
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs)
    scaler = torch.amp.GradScaler("cuda" if device == "cuda" else "cpu")

    history, t0 = [], time.time()
    for epoch in range(epochs):
        model.train()
        tot, correct, loss_sum = 0, 0, 0.0
        for x, y in dl:
            x, y = x.to(device), y.to(device)
            opt.zero_grad()
            with torch.amp.autocast("cuda" if device == "cuda" else "cpu"):
                out = model(x)
                loss = criterion(out, y)
            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
            loss_sum += loss.item() * len(y)
            correct += (out.argmax(1) == y).sum().item()
            tot += len(y)
        sched.step()
        history.append({"epoch": epoch + 1, "loss": loss_sum / tot,
                        "train_top1": correct / tot})
        print(history[-1])

    Path("models/cls").mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), f"models/cls/checkpoint_{args.stage}.pt")
    json.dump(ds.classes, open("models/cls/classes.json", "w"))
    json.dump({"stage": args.stage, "arch": settings["arch"], "history": history,
               "train_seconds": time.time() - t0},
              open(f"data/metrics/cls_{args.stage}.json", "w"), indent=2)


if __name__ == "__main__":
    main()
