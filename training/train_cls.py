"""Обучение классификатора брендов (timm + PyTorch), 2 стадии.

Стадия pretrain  : Open Food Facts (product) + логотипы Wikidata P154 (logo),
                   БЕЗ целевых брендов — чтобы прирост от transfer learning был виден.
Стадия finetune  : curated африканские бренды, class weights для long-tail.

Запуск (GPU-конфигурация DataSphere):
    python training/train_cls.py --stage pretrain
    python training/train_cls.py --stage finetune

Выход: models/cls/checkpoint.pt + classes.json + metrics/cls/<stage>.json

Метрики считаются на val и test: top-1, top-5, macro-F1 и confusion matrix.
Без них критерий «обучение» не закрыть — одного train loss недостаточно.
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
from PIL import Image
from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler
from torchvision import transforms

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from etl.common import load_settings


class BrandDataset(Dataset):
    def __init__(
        self,
        meta: pd.DataFrame,
        img_size: int,
        train: bool,
        label_map: dict[str, int] | None = None,
    ):
        self.meta = meta.reset_index(drop=True)
        if label_map is None:
            self.classes = sorted(meta.brand.unique())
            self.label_map = {b: i for i, b in enumerate(self.classes)}
        else:
            # val/test обязаны использовать label_map трейна, иначе индексы
            # классов разъедутся и метрики будут бессмысленными
            self.label_map = label_map
            self.classes = sorted(label_map, key=label_map.get)
        if train:
            aug = [
                transforms.RandomResizedCrop(img_size, scale=(0.7, 1.0)),
                transforms.ColorJitter(0.2, 0.2, 0.2),
                transforms.RandomRotation(10),
                transforms.RandomHorizontalFlip(),
            ]
        else:
            # val/test обязаны быть детерминированными. Раньше аугментации
            # применялись и здесь (только без flip), из-за чего метрики
            # занижались: модель оценивалась на случайных кропах и поворотах.
            aug = [
                transforms.Resize(int(img_size * 1.14)),
                transforms.CenterCrop(img_size),
            ]
        self.tf = transforms.Compose(
            aug
            + [
                transforms.ToTensor(),
                transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
            ]
        )

    def __len__(self):
        return len(self.meta)

    def __getitem__(self, i):
        row = self.meta.iloc[i]
        img = Image.open(row.file).convert("RGB")
        return self.tf(img), self.label_map[row.brand]


def _read_manifest(path: Path) -> pd.DataFrame | None:
    """Читает манифест из Parquet-каталога или файла; None если нет.

    Стадия 05/06 пишут Parquet как КАТАЛОГ партиций, а не как один файл,
    поэтому glob нужен для обоих вариантов.
    """
    if not path.exists():
        print(f"манифест отсутствует: {path}")
        return None
    try:
        return pd.read_parquet(path)
    except Exception as exc:
        print(f"не читается {path}: {type(exc).__name__}: {exc}")
        return None


def load_manifest(stage: str, manifest: str | None = None) -> pd.DataFrame:
    """Источник примеров по стадии.

    pretrain решает КРУПНУЮ задачу, а не классификацию брендов. Причина:
    пул OFF + логотипы — это 237 фото на 144 бренда (медиана 1 фото на
    класс), и различать бренды по одному примеру невозможно: прогон на
    89 классах давал train_top1 = 0.03. Крупная задача (продукт / логотип /
    вывеска) на том же объёме осмысленна и даёт полезные признаки для
    finetune — модель учится «что это за объект», а не «какой бренд».
    """
    if stage == "pretrain":
        # off_downloaded содержит реальные пути к файлам (file),
        # а off_meta — только image_url, поэтому нужен именно off_downloaded
        parts = [
            ("product", _read_manifest(Path("data/staged/off_downloaded.parquet"))),
            ("logo", _read_manifest(Path("data/raw/logo_assets/meta.parquet"))),
            ("synthetic", _read_manifest(Path("data/synthetic/meta.parquet"))),
        ]
        frames = []
        for coarse, df in parts:
            if df is None or df.empty:
                continue
            df = df.copy()
            if "status" in df.columns:
                df = df[df.status == "ok"]
            df["coarse"] = coarse
            frames.append(df)
        if not frames:
            raise SystemExit("нет манифестов для pretrain: прогнать etl/06 и synthesis")
        df = pd.concat(frames, ignore_index=True)
        if "file" not in df.columns:
            raise SystemExit("в pretrain-манифесте нет колонки file")
        exists = df["file"].map(lambda p: Path(str(p)).exists())
        if not exists.all():
            print(f"pretrain: пропущено {int((~exists).sum())} строк без файла")
            df = df[exists]
        # крупная задача: бренд заменяется источником, утечки целевых
        # брендов в этом случае быть не может
        df["brand"] = df["coarse"]
        return df
    return _read_manifest(Path(manifest or "data/curated/splits.parquet"))


@torch.no_grad()
def evaluate(
    model,
    df: pd.DataFrame,
    label_map: dict[str, int],
    img_size: int,
    device: str,
    batch: int,
) -> dict:
    """top-1, top-5, macro-F1 и confusion matrix на подвыборке.

    macro-F1 считается по классам, которые реально есть в подвыборке:
    иначе редкие бренды с одним фото дают нули и метрика теряет смысл.
    """
    if df is None or df.empty:
        return {}
    known = df[df.brand.isin(label_map)]
    if known.empty:
        return {}
    ds = BrandDataset(known, img_size, train=False, label_map=label_map)
    dl = DataLoader(ds, batch_size=batch, shuffle=False, num_workers=0)

    model.eval()
    all_pred, all_true, all_top5 = [], [], []
    for x, y in dl:
        x = x.to(device)
        out = model(x)
        top5 = out.topk(min(5, out.size(1)), dim=1).indices.cpu()
        all_pred.append(out.argmax(1).cpu())
        all_true.append(y)
        all_top5.append(top5)

    pred = torch.cat(all_pred).numpy()
    true = torch.cat(all_true).numpy()
    top5 = torch.cat(all_top5).numpy()

    n = len(true)
    top1 = float((pred == true).mean())
    top5_acc = float((top5 == true.reshape(-1, 1)).any(axis=1).mean())

    # macro-F1 без sklearn: считаем по классам вручную
    # Матрица строится по объединению истинных и предсказанных классов.
    # Раньше брались только классы из y_true, и предсказание в класс,
    # которого в подвыборке нет, молча терялось: сумма матрицы была 297
    # при n = 300, то есть 3 ошибки не попадали ни в одну клетку.
    labels = sorted(set(true.tolist()) | set(pred.tolist()))
    f1s = []
    for c in labels:
        tp = int(((pred == c) & (true == c)).sum())
        fp = int(((pred == c) & (true != c)).sum())
        fn = int(((pred != c) & (true == c)).sum())
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1s.append(2 * prec * rec / (prec + rec) if prec + rec else 0.0)
    macro_f1 = float(sum(f1s) / len(f1s)) if f1s else 0.0

    # confusion matrix по всем классам, которые есть в true или в pred
    idx = {c: i for i, c in enumerate(labels)}
    cm = [[0] * len(labels) for _ in labels]
    for t, p in zip(true, pred):
        cm[idx[t]][idx[p]] += 1

    return {
        "n": n,
        "n_classes_eval": len(labels),
        "top1": round(top1, 4),
        "top5": round(top5_acc, 4),
        "macro_f1": round(macro_f1, 4),
        "labels": [ds.classes[c] for c in labels],
        "confusion_matrix": cm,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["pretrain", "finetune"], required=True)
    ap.add_argument(
        "--epochs", type=int, default=None, help="переопределить число эпох из settings"
    )
    ap.add_argument(
        "--min-class-size",
        type=int,
        default=1,
        help="оставить классы с не менее N фото в train "
        "(long-tail: при N=1 медиана 3 фото на класс)",
    )
    ap.add_argument(
        "--manifest",
        default=None,
        help="путь к манифесту сплитов " "(по умолчанию data/curated/splits.parquet)",
    )
    args = ap.parse_args()

    settings = load_settings()["models"]["cls"]
    device = "cuda" if torch.cuda.is_available() else "cpu"

    full = load_manifest(args.stage, args.manifest)
    if full is None or full.empty:
        raise SystemExit("пустой манифест — нечего обучать")

    # валидация нужна и для pretrain (там split нет — режем сами)
    if "split" in full.columns:
        train_df = full[full.split == "train"].reset_index(drop=True)
        val_df = full[full.split == "val"].reset_index(drop=True)
        test_df = full[full.split == "test"].reset_index(drop=True)
    else:
        shuffled = full.sample(frac=1.0, random_state=42).reset_index(drop=True)
        n = len(shuffled)
        n_val = max(1, int(n * 0.15))
        train_df = shuffled.iloc[: n - n_val].reset_index(drop=True)
        val_df = shuffled.iloc[n - n_val :].reset_index(drop=True)
        test_df = val_df
    if train_df.empty:
        raise SystemExit("нет строк со split=train")

    # long-tail: бренды с 1-2 фото физически нельзя выучить, они только
    # размывают softmax. Отбрасываем их из всех сплитов сразу, иначе
    # val/test содержат классы, которых модель не видела в обучении.
    if args.min_class_size > 1:
        counts_all = train_df.brand.value_counts()
        keep = set(counts_all[counts_all >= args.min_class_size].index)
        dropped = train_df.brand.nunique() - len(keep)
        train_df = train_df[train_df.brand.isin(keep)].reset_index(drop=True)
        val_df = val_df[val_df.brand.isin(keep)].reset_index(drop=True)
        test_df = test_df[test_df.brand.isin(keep)].reset_index(drop=True)
        print(
            f"min-class-size={args.min_class_size}: отброшено "
            f"{dropped} классов, осталось {len(keep)}"
        )
    if train_df.empty:
        raise SystemExit("после фильтра по min-class-size не осталось классов")

    print(
        f"{args.stage}: train {len(train_df)}, val {len(val_df)}, "
        f"test {len(test_df)}, классов {train_df.brand.nunique()}, "
        f"device {device}"
    )

    ds = BrandDataset(train_df, settings["img_size"], train=True)
    epochs = (
        args.epochs
        or settings[
            "epochs_pretrain" if args.stage == "pretrain" else "epochs_finetune"
        ]
    )

    # class weights: long-tail бренды с 1-3 фото
    counts = train_df.brand.value_counts()
    weights = train_df.brand.map(lambda b: 1.0 / counts[b]).values
    sampler = WeightedRandomSampler(weights, len(train_df))

    # num_workers=0 на малом числе ядер: воркеры DataLoader дублируют
    # процесс и на 4 ядрах VPS отнимают память у самой модели
    dl = DataLoader(
        ds,
        batch_size=settings["batch"],
        sampler=sampler,
        num_workers=0,
        pin_memory=(device == "cuda"),
    )

    import timm

    model = timm.create_model(
        settings["arch"], pretrained=True, num_classes=len(ds.classes)
    ).to(device)

    # Двухстадийность должна быть настоящей: finetune стартует с весов
    # pretrain, а не с ImageNet. Голова не совпадёт по размеру (крупные
    # классы против N брендов), и strict=False тут не помогает — при
    # size mismatch load_state_dict падает. Поэтому ключи головы
    # выбрасываются, остальные веса грузятся строго.
    #
    # Имя головы зависит от архитектуры: timm зовёт её head.fc у ConvNeXt
    # и classifier у EfficientNet/ResNet. Фильтр по обоим префиксам, иначе
    # смена архитектуры ломает загрузку.
    HEAD_PREFIXES = ("head.", "classifier.")
    if args.stage == "finetune":
        prev = Path("models/cls/checkpoint_pretrain.pt")
        if prev.exists():
            state = torch.load(prev, map_location=device)
            state = {k: v for k, v in state.items() if not k.startswith(HEAD_PREFIXES)}
            missing, unexpected = model.load_state_dict(state, strict=False)
            print(
                f"finetune: инициализация из {prev.name}, "
                f"пропущено {len(missing)} тензоров (голова), "
                f"неожиданных {len(unexpected)}"
            )
        else:
            print("finetune: checkpoint_pretrain.pt не найден — " "стартую с ImageNet")

    # label_smoothing 0.1 при 64 классах и 3 фото на класс слишком сильно
    # сглаживает цель: loss стоял на ln(64)=4.16 (равномерное распределение)
    criterion = nn.CrossEntropyLoss(label_smoothing=0.05)
    opt = torch.optim.AdamW(model.parameters(), lr=settings["lr"])
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs)
    use_amp = device == "cuda"
    scaler = torch.amp.GradScaler("cuda" if use_amp else "cpu", enabled=use_amp)

    history, t0 = [], time.time()
    for epoch in range(epochs):
        model.train()
        tot, correct, loss_sum = 0, 0, 0.0
        for x, y in dl:
            x, y = x.to(device), y.to(device)
            opt.zero_grad()
            with torch.amp.autocast("cuda" if use_amp else "cpu", enabled=use_amp):
                out = model(x)
                loss = criterion(out, y)
            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
            loss_sum += loss.item() * len(y)
            correct += (out.argmax(1) == y).sum().item()
            tot += len(y)
        sched.step()
        rec = {
            "epoch": epoch + 1,
            "loss": round(loss_sum / tot, 4),
            "train_top1": round(correct / tot, 4),
            "elapsed_s": round(time.time() - t0, 1),
        }
        # валидация каждую эпоху: без неё не видно переобучения на long-tail
        if val_df is not None and not val_df.empty:
            v = evaluate(
                model,
                val_df,
                ds.label_map,
                settings["img_size"],
                device,
                settings["batch"],
            )
            rec["val_top1"] = v.get("top1")
            rec["val_top5"] = v.get("top5")
            rec["val_macro_f1"] = v.get("macro_f1")
        history.append(rec)
        print(rec, flush=True)

    Path("models/cls").mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), f"models/cls/checkpoint_{args.stage}.pt")
    # encoding="utf-8" обязателен: имена брендов латиницей, но в метаданных
    # бывают не-ascii, а на Windows open() по умолчанию берёт cp1251
    with open("models/cls/classes.json", "w", encoding="utf-8") as fh:
        json.dump(ds.classes, fh, ensure_ascii=False)

    val_metrics = evaluate(
        model, val_df, ds.label_map, settings["img_size"], device, settings["batch"]
    )
    test_metrics = evaluate(
        model, test_df, ds.label_map, settings["img_size"], device, settings["batch"]
    )

    Path("data/metrics").mkdir(parents=True, exist_ok=True)
    out = {
        "stage": args.stage,
        "arch": settings["arch"],
        # img_size и batch попадают в метрики намеренно: без них нельзя
        # воспроизвести замер, а чекпоинт, обученный на 224, при оценке
        # на 160 даёт другую цифру (проверено: 0.587 против 0.573).
        "img_size": settings["img_size"],
        "batch": settings["batch"],
        "min_class_size": args.min_class_size,
        "n_classes": len(ds.classes),
        "n_train": len(train_df),
        "n_val": len(val_df),
        "n_test": len(test_df),
        "device": device,
        "epochs": epochs,
        "history": history,
        "val": val_metrics,
        "test": test_metrics,
        "train_seconds": round(time.time() - t0, 1),
    }
    with open(f"data/metrics/cls_{args.stage}.json", "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2, ensure_ascii=False)
    print(
        f"\nИТОГ {args.stage}: test top1={test_metrics.get('top1')}, "
        f"top5={test_metrics.get('top5')}, "
        f"macroF1={test_metrics.get('macro_f1')}, "
        f"{out['train_seconds']} с"
    )


if __name__ == "__main__":
    main()
