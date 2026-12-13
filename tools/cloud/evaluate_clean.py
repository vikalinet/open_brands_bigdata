"""Замер точности на подмножестве чистых брендов.

Зачем: top-1 = 0.55 на всех 64 классах занижен не слабостью модели, а
шумом в метках. Класс определялся по совпадению слова в имени файла с
названием бренда, поэтому в «Spier» попали надгробия с фамилией, в «Koo» —
станция метро в Гонконге, в «Hollard» — таблички улицы. Модель не может
выучить такой класс, и он тянет общую метрику вниз.

Скрипт считает три числа:

1. `all64` — top-1 на всех классах (для сверки с обучением, ~0.55);
2. `clean_photos_full` — точность на фото чистых классов при выборе из
   всех 64 классов: показывает, как модель путает чистые с шумными;
3. `clean_photos_restricted` — argmax только по чистым классам: честная
   постановка «бренд из известного списка», аналог задачи на 30 классов.

Запуск на VPS:

    .venv/bin/python tools/cloud/evaluate_clean.py
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd
import torch
from PIL import Image
from torch.utils.data import DataLoader, Dataset
from torchvision import transforms
import timm

ROOT = Path(__file__).resolve().parents[2]
IMAGES = ROOT / "data" / "curated" / "images"


class EvalDataset(Dataset):
    def __init__(self, frame: pd.DataFrame, classes: list[str], tf):
        self.frame = frame.reset_index(drop=True)
        self.idx = {c: i for i, c in enumerate(classes)}
        self.tf = tf

    def __len__(self) -> int:
        return len(self.frame)

    def __getitem__(self, i: int):
        row = self.frame.iloc[i]
        path = IMAGES / row.industry / row.brand / (Path(row.file).stem + ".webp")
        img = Image.open(path).convert("RGB")
        return self.tf(img), self.idx[row.brand]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", default="models/cls/checkpoint_finetune.pt")
    ap.add_argument("--classes", default="models/cls/classes.json")
    ap.add_argument("--quality", default="config/brand_quality.json")
    ap.add_argument("--arch", default="efficientnet_b0")
    ap.add_argument("--img-size", type=int, default=160)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--min-class-size", type=int, default=3)
    ap.add_argument("--out", default="data/metrics/cls_clean_subset.json")
    args = ap.parse_args()

    classes = json.loads(Path(args.classes).read_text(encoding="utf-8"))
    quality = json.loads(Path(args.quality).read_text(encoding="utf-8"))
    clean = set(quality["clean"]) & set(classes)

    df = pd.read_parquet(ROOT / "data" / "curated" / "splits.parquet")
    train_counts = df[df.split == "train"].brand.value_counts()
    keep = set(train_counts[train_counts >= args.min_class_size].index)
    df = df[df.brand.isin(keep)].reset_index(drop=True)
    test = df[df.split == "test"].reset_index(drop=True)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = timm.create_model(args.arch, pretrained=False,
                             num_classes=len(classes))
    model.load_state_dict(torch.load(ROOT / args.checkpoint,
                                     map_location=device))
    model.to(device).eval()

    tf = transforms.Compose([
        transforms.Resize(int(args.img_size * 1.14)),
        transforms.CenterCrop(args.img_size),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406],
                             [0.229, 0.224, 0.225]),
    ])
    dl = DataLoader(EvalDataset(test, classes, tf), batch_size=args.batch,
                    num_workers=2)

    clean_idx = torch.tensor([i for i, c in enumerate(classes) if c in clean])
    y_true, pred_all, top5_all = [], [], []
    with torch.no_grad():
        for x, y in dl:
            logits = model(x.to(device)).cpu()
            y_true.extend(y.tolist())
            pred_all.extend(logits.argmax(1).tolist())
            top5_all.extend(logits.topk(5, dim=1).indices.tolist())

    y_true = torch.tensor(y_true)
    pred_all = torch.tensor(pred_all)
    top5_all = torch.tensor(top5_all)

    # маска: фото, чей истинный класс признан чистым
    mask = torch.tensor([classes[i] in clean for i in y_true.tolist()])
    n_clean = int(mask.sum())

    all_top1 = (pred_all == y_true).float().mean().item()
    all_top5 = (top5_all == y_true.unsqueeze(1)).any(1).float().mean().item()

    clean_full_top1 = ((pred_all == y_true) & mask).sum().item() / max(n_clean, 1)
    clean_full_top5 = (((top5_all == y_true.unsqueeze(1)).any(1)) & mask
                       ).sum().item() / max(n_clean, 1)

    # restricted: выбираем только среди чистых классов. Нужен второй проход,
    # потому что top-k по всем 64 классам не даёт argmax по подмножеству.
    correct_restricted = 0
    correct_restricted_top5 = 0
    with torch.no_grad():
        for x, y in dl:
            logits = model(x.to(device)).cpu()[:, clean_idx]
            pred = logits.argmax(1)
            pred5 = logits.topk(min(5, len(clean_idx)), dim=1).indices
            for k in range(len(y)):
                if not classes[int(y[k])] in clean:
                    continue
                true_pos = int((clean_idx == y[k]).nonzero()[0])
                if int(pred[k]) == true_pos:
                    correct_restricted += 1
                if true_pos in pred5[k].tolist():
                    correct_restricted_top5 += 1

    result = {
        "checkpoint": args.checkpoint,
        "n_classes_total": len(classes),
        "n_classes_clean": len(clean),
        "n_test_total": len(test),
        "n_test_clean": n_clean,
        "all64": {"top1": round(all_top1, 4), "top5": round(all_top5, 4)},
        "clean_photos_full": {
            "top1": round(clean_full_top1, 4),
            "top5": round(clean_full_top5, 4),
        },
        "clean_photos_restricted": {
            "top1": round(correct_restricted / max(n_clean, 1), 4),
            "top5": round(correct_restricted_top5 / max(n_clean, 1), 4),
            "chance_top1": round(1 / max(len(clean), 1), 4),
        },
        "clean_brands": sorted(clean),
    }

    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1),
                   encoding="utf-8")

    print(f"всего классов: {len(classes)}, чистых: {len(clean)}")
    print(f"test: {len(test)} фото, из них чистых {n_clean}")
    print()
    print(f"all64 top1={all_top1:.4f} top5={all_top5:.4f}")
    print(f"чистые фото, выбор из 64: top1={clean_full_top1:.4f} "
          f"top5={clean_full_top5:.4f}")
    print(f"чистые фото, выбор из {len(clean)}: "
          f"top1={correct_restricted / max(n_clean, 1):.4f} "
          f"top5={correct_restricted_top5 / max(n_clean, 1):.4f} "
          f"(случайно {1 / max(len(clean), 1):.4f})")
    print(f"\nзаписано {out}")


if __name__ == "__main__":
    main()
