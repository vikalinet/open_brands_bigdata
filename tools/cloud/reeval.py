"""Полная переоценка чекпоинта: метрики + матрица + предсказания.

Зачем отдельный скрипт: в `train_cls.py` confusion matrix строилась только
по классам из y_true, поэтому предсказания в отсутствующие классы терялись
(сумма матрицы 297 при n = 300). Переобучать из-за этого бессмысленно —
достаточно один раз прогнать модель и пересчитать.

Результат:
  data/metrics/cls_finetune.json — метрики с полной матрицей
  data/metrics/predictions.csv   — file, y_true, y_pred, prob, correct

Запуск:
    .venv/bin/python tools/cloud/reeval.py --img-size 224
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
        return self.tf(img), self.idx[row.brand], i


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--checkpoint", default="models/cls/checkpoint_finetune.pt")
    ap.add_argument("--classes", default="models/cls/classes.json")
    ap.add_argument("--metrics", default="data/metrics/cls_finetune.json")
    ap.add_argument("--arch", default="efficientnet_b0")
    ap.add_argument("--img-size", type=int, default=224)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--min-class-size", type=int, default=3)
    ap.add_argument("--split", default="test")
    args = ap.parse_args()

    classes = json.loads(Path(args.classes).read_text(encoding="utf-8"))
    df = pd.read_parquet(ROOT / "data" / "curated" / "splits.parquet")
    train_counts = df[df.split == "train"].brand.value_counts()
    keep = set(train_counts[train_counts >= args.min_class_size].index)
    frame = df[(df.split == args.split) & (df.brand.isin(keep))].reset_index(drop=True)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = timm.create_model(args.arch, pretrained=False, num_classes=len(classes))
    model.load_state_dict(torch.load(ROOT / args.checkpoint, map_location=device))
    model.to(device).eval()

    tf = transforms.Compose(
        [
            transforms.Resize(int(args.img_size * 1.14)),
            transforms.CenterCrop(args.img_size),
            transforms.ToTensor(),
            transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
        ]
    )
    dl = DataLoader(
        EvalDataset(frame, classes, tf), batch_size=args.batch, num_workers=2
    )

    y_true: list[int] = []
    y_pred: list[int] = []
    probs: list[float] = []
    top5_hits: list[bool] = []
    order: list[int] = []
    with torch.no_grad():
        for x, y, idx in dl:
            logits = model(x.to(device)).cpu()
            prob = logits.softmax(1)
            pred = logits.argmax(1)
            top5 = logits.topk(min(5, logits.size(1)), dim=1).indices
            y_true.extend(y.tolist())
            y_pred.extend(pred.tolist())
            probs.extend(prob.max(1).values.tolist())
            top5_hits.extend((top5 == y.unsqueeze(1)).any(1).tolist())
            order.extend(idx.tolist())

    n = len(y_true)
    top1 = sum(int(a == b) for a, b in zip(y_true, y_pred)) / max(n, 1)
    top5_acc = sum(top5_hits) / max(n, 1)

    # Полная матрица: объединение истинных и предсказанных классов.
    # Именно здесь раньше терялись ошибки в классы, отсутствующие в y_true.
    present = sorted(set(y_true) | set(y_pred))
    pos = {c: i for i, c in enumerate(present)}
    cm = [[0] * len(present) for _ in present]
    for t, p in zip(y_true, y_pred):
        cm[pos[t]][pos[p]] += 1
    assert sum(sum(r) for r in cm) == n, "матрица потеряла объекты"

    # macro-F1 по классам, которые реально есть в подвыборке
    f1s = []
    for c in sorted(set(y_true)):
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == c and p == c)
        fp = sum(1 for t, p in zip(y_true, y_pred) if t != c and p == c)
        fn = sum(1 for t, p in zip(y_true, y_pred) if t == c and p != c)
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1s.append(2 * prec * rec / (prec + rec) if prec + rec else 0.0)
    macro_f1 = sum(f1s) / len(f1s) if f1s else 0.0

    metrics_path = ROOT / args.metrics
    data = (
        json.loads(metrics_path.read_text(encoding="utf-8"))
        if metrics_path.exists()
        else {}
    )
    data.update(
        {
            "img_size": args.img_size,
            "batch": args.batch,
            "test": {
                "n": n,
                "n_classes_eval": len(present),
                "top1": round(top1, 4),
                "top5": round(top5_acc, 4),
                "macro_f1": round(macro_f1, 4),
                "labels": [classes[c] for c in present],
                "confusion_matrix": cm,
            },
        }
    )
    metrics_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    rows = []
    for k, i in enumerate(order):
        row = frame.iloc[i]
        rows.append(
            {
                "file": row.file,
                "brand": row.brand,
                "industry": row.industry,
                "y_true": classes[y_true[k]],
                "y_pred": classes[y_pred[k]],
                "prob": round(probs[k], 4),
                "correct": int(y_true[k] == y_pred[k]),
            }
        )
    pd.DataFrame(rows).to_csv(
        ROOT / "data" / "metrics" / "predictions.csv", index=False, encoding="utf-8"
    )

    print(f"{args.split}: n={n}, классов {len(present)}")
    print(f"top1={top1:.4f} top5={top5_acc:.4f} macroF1={macro_f1:.4f}")
    print(f"сумма матрицы {sum(sum(r) for r in cm)} == {n}: OK")
    print(f"записано {metrics_path.name} и predictions.csv")


if __name__ == "__main__":
    main()
