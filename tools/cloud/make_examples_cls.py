"""Наглядные примеры датасета и предсказаний модели.

Создаёт contact_sheet_brands.png, predictions_correct.png и
predictions_wrong.png в reports/figures/. По умолчанию — финальная модель
119 классов (224px, data/curated/splits_v2_rel.parquet).

Запуск:
    python tools/cloud/make_examples_cls.py
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import pandas as pd
import torch
from PIL import Image, ImageDraw, ImageFont
from torch.utils.data import DataLoader, Dataset
from torchvision import transforms
import timm

ROOT = Path(__file__).resolve().parents[2]
FIG = ROOT / "reports" / "figures"
IMAGES = ROOT / "data" / "curated" / "images"

TILE = 190
PAD = 8
COLS = 6
FONT_SIZE = 15


def load_font(size: int = FONT_SIZE):
    """Шрифт с кириллицей: дефолтный PIL её не умеет."""
    for name in (
        "DejaVuSans.ttf",
        "arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            continue

    return ImageFont.load_default()


def photo_path(row) -> Path:
    """Путь к фото: относительный из splits_v2_rel или старый манифест."""
    raw = Path(str(row.file))

    if raw.is_absolute() and raw.exists():
        return raw

    rel = ROOT / "data" / "curated" / raw

    if rel.exists():
        return rel

    return IMAGES / row.industry / row.brand / (raw.stem + ".webp")


class EvalDataset(Dataset):
    def __init__(self, frame: pd.DataFrame, classes: list[str], tf):
        self.frame = frame.reset_index(drop=True)
        self.idx = {c: i for i, c in enumerate(classes)}
        self.tf = tf

    def __len__(self) -> int:
        return len(self.frame)

    def __getitem__(self, i: int):
        row = self.frame.iloc[i]
        img = Image.open(photo_path(row)).convert("RGB")

        return self.tf(img), self.idx[row.brand], i


def contact_sheet(
    df: pd.DataFrame,
    per_brand: int,
    out: Path,
    seed: int = 0,
    brands: list[str] | None = None,
    title: str | None = None,
) -> None:
    """Сетка фото: строки — бренды, столбцы — примеры."""
    rng = random.Random(seed)
    counts = df.brand.value_counts()

    if brands is None:
        # Берём бренды с максимумом фото: по ним видно разнообразие съёмки
        brands = list(counts.head(12).index)

    font = load_font(FONT_SIZE)
    font_small = load_font(12)

    label_h = 26
    top = 34 if title else 0
    rows = len(brands)
    W = COLS * (TILE + PAD) + PAD
    H = top + rows * (TILE + PAD + label_h) + PAD
    sheet = Image.new("RGB", (W, H), "white")
    draw = ImageDraw.Draw(sheet)

    if title:
        draw.text((PAD, PAD), title, fill="black", font=load_font(19))

    for r, brand in enumerate(brands):
        draw.text(
            (PAD, top + PAD + r * (TILE + PAD + label_h) + 4),
            f"{brand} ({counts.get(brand, 0)} фото)",
            fill="black",
            font=font,
        )
        sub = df[df.brand == brand]
        picks = rng.sample(range(len(sub)), min(per_brand, len(sub)))

        for c, pi in enumerate(picks):
            row = sub.iloc[pi]

            try:
                img = Image.open(photo_path(row)).convert("RGB")
            except Exception:
                continue

            img.thumbnail((TILE, TILE), Image.LANCZOS)
            x = PAD + c * (TILE + PAD)
            y = top + PAD + r * (TILE + PAD + label_h) + label_h
            sheet.paste(img, (x, y))
            draw.rectangle([x, y, x + TILE, y + TILE], outline="#cccccc")

            if c == 0:
                draw.text(
                    (x + 2, y + TILE - 14),
                    row.license or "",
                    fill="#444444",
                    font=font_small,
                )

    sheet.save(out, "PNG")
    print(f"записан {out.name}: {rows} брендов × {per_brand} фото")


def predictions_grid(rows: list[dict], out: Path, title: str) -> None:
    """Сетка предсказаний: под каждым фото «истина → предсказание»."""
    font = load_font(14)
    font_bold = load_font(17)
    label_h = 42
    n = len(rows)
    cols = min(COLS, n)
    grid_rows = (n + cols - 1) // cols
    W = cols * (TILE + PAD) + PAD
    H = grid_rows * (TILE + PAD + label_h) + PAD + 40
    sheet = Image.new("RGB", (W, H), "white")
    draw = ImageDraw.Draw(sheet)
    draw.text((PAD, PAD), title, fill="black", font=font_bold)

    for i, item in enumerate(rows):
        r, c = divmod(i, cols)
        x = PAD + c * (TILE + PAD)
        y = 40 + PAD + r * (TILE + PAD + label_h)

        try:
            img = Image.open(item["path"]).convert("RGB")
        except Exception:
            continue

        img.thumbnail((TILE, TILE), Image.LANCZOS)
        sheet.paste(img, (x, y))
        draw.rectangle([x, y, x + TILE, y + TILE], outline="#cccccc")
        color = "#1a7f37" if item["ok"] else "#b42318"
        draw.text((x + 2, y + TILE + 2), item["true"], fill="#333333", font=font)
        draw.text((x + 2, y + TILE + 19), f"→ {item['pred']}", fill=color, font=font)

    sheet.save(out, "PNG")
    print(f"записан {out.name}: {n} примеров")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--checkpoint",
        default="models/final/checkpoint_efficientnet_b0_119cls.pt",
    )
    ap.add_argument("--classes", default="models/final/classes_119.json")
    ap.add_argument("--arch", default="efficientnet_b0")
    ap.add_argument("--manifest", default="data/curated/splits_v2_rel.parquet")
    ap.add_argument("--img-size", type=int, default=224)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--per-brand", type=int, default=5)
    ap.add_argument("--min-class-size", type=int, default=1)
    ap.add_argument(
        "--all-brands",
        action="store_true",
        help="листы по всем классам: нужно, чтобы глазами "
        "отличить настоящие бренды от шума в метках",
    )
    ap.add_argument("--per-sheet", type=int, default=16)
    args = ap.parse_args()

    FIG.mkdir(parents=True, exist_ok=True)
    classes = json.loads((ROOT / args.classes).read_text(encoding="utf-8"))
    df = pd.read_parquet(ROOT / args.manifest)

    # тот же отбор классов, что в обучении, иначе индексы не совпадут
    train_counts = df[df.split == "train"].brand.value_counts()
    keep = set(train_counts[train_counts >= args.min_class_size].index) & set(classes)
    df = df[df.brand.isin(keep)].reset_index(drop=True)

    # 1. Контактный лист по всем собранным фото
    contact_sheet(df, args.per_brand, FIG / "contact_sheet_brands.png")

    if args.all_brands:
        # Листы по всем классам: единственный способ не гадать, где на фото
        # реальная вывеска, а где совпадение фамилии с названием бренда.
        ordered = list(df.brand.value_counts().index)

        for start in range(0, len(ordered), args.per_sheet):
            chunk = ordered[start : start + args.per_sheet]
            n = start // args.per_sheet + 1
            contact_sheet(
                df,
                4,
                FIG / f"brands_sheet_{n}.png",
                brands=chunk,
                title=f"Классы {start + 1}-{start + len(chunk)} "
                f"из {len(ordered)} (по 4 фото)",
            )

    # 2. Предсказания на test
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = timm.create_model(args.arch, pretrained=False, num_classes=len(classes))
    state = torch.load(ROOT / args.checkpoint, map_location=device)
    model.load_state_dict(state)
    model.to(device).eval()

    tf = transforms.Compose(
        [
            transforms.Resize(int(args.img_size * 1.14)),
            transforms.CenterCrop(args.img_size),
            transforms.ToTensor(),
            transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
        ]
    )

    test = df[df.split == "test"].reset_index(drop=True)
    dl = DataLoader(
        EvalDataset(test, classes, tf), batch_size=args.batch, num_workers=2
    )

    good: list[dict] = []
    bad: list[dict] = []
    correct = total = 0

    with torch.no_grad():
        for x, y, idx in dl:
            logits = model(x.to(device)).cpu()
            pred = logits.argmax(1)
            prob = logits.softmax(1).max(1).values

            for k in range(len(y)):
                i = int(idx[k])
                row = test.iloc[i]
                true_name = classes[int(y[k])]
                pred_name = classes[int(pred[k])]
                ok = true_name == pred_name
                correct += int(ok)
                total += 1
                item = {
                    "path": photo_path(row),
                    "true": true_name,
                    "pred": pred_name,
                    "ok": ok,
                    "conf": float(prob[k]),
                }
                (good if ok else bad).append(item)

    acc = correct / max(total, 1)
    print(f"test: {correct}/{total} верно, top-1 = {acc:.3f}")

    # Показываем только верифицированные clean-бренды (без шумных меток
    # вроде фамилии на памятнике/рукописей) и по одному примеру на бренд
    quality_path = ROOT / "config" / "brand_quality.json"
    clean_brands: set[str] = set()

    if quality_path.exists():
        quality = json.loads(quality_path.read_text(encoding="utf-8"))
        clean_brands = set(quality.get("clean", []))

    def select_examples(pool: list[dict], limit: int = 12) -> list[dict]:
        if clean_brands:
            clean_pool = [item for item in pool if item["true"] in clean_brands]

            if clean_pool:
                pool = clean_pool

        pool = sorted(pool, key=lambda d: -d["conf"])
        selected: list[dict] = []
        seen: set[str] = set()

        for item in pool:
            if item["true"] in seen:
                continue

            selected.append(item)
            seen.add(item["true"])

            if len(selected) == limit:
                break

        if len(selected) < limit:
            for item in pool:
                if item not in selected:
                    selected.append(item)

                    if len(selected) == limit:
                        break

        return selected

    predictions_grid(
        select_examples(good),
        FIG / "predictions_correct.png",
        f"Верные предсказания (top-1 = {acc:.1%} на test)",
    )
    predictions_grid(
        select_examples(bad),
        FIG / "predictions_wrong.png",
        "Ошибки: модель уверена, но не права — что путается",
    )


if __name__ == "__main__":
    main()
