"""Обучение детектора логотипов (Ultralytics YOLOv8), 2 стадии.

Стадия 1: только синтетика (bbox по построению).
Стадия 2: + псевдо-bbox реальных фото (synthesis/ocr_pseudo_bbox.py).

Честная оценка: mAP на вручную размеченных 150-200 реальных фото
(тест-сет из ручной проверки контактных листов).

Запуск: python training/train_det.py --stage {synthetic,finetune}
Выход: models/det/best.pt
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd


def build_yolo_dataset(meta: pd.DataFrame, brands: list[str], out_dir: Path):
    """Parquet (file, brand, bbox) -> структура YOLO images/labels/.

    bbox в meta: список [x0,y0,x1,y1] (абсолют) или json-строка.
    """
    for split in ("train", "val"):
        (out_dir / "images" / split).mkdir(parents=True, exist_ok=True)
        (out_dir / "labels" / split).mkdir(parents=True, exist_ok=True)

    label_map = {b: i for i, b in enumerate(brands)}
    for row in meta.itertuples():
        img = Image.open(row.file)
        w, h = img.size
        bbox = json.loads(row.bbox) if isinstance(row.bbox, str) else row.bbox
        x0, y0, x1, y1 = bbox
        # нормализация в формат YOLO: cx, cy, w, h
        cx, cy = (x0 + x1) / 2 / w, (y0 + y1) / 2 / h
        bw, bh = (x1 - x0) / w, (y1 - y0) / h
        split = getattr(row, "split", "train")
        img.save(out_dir / "images" / split / f"{Path(row.file).stem}.jpg")
        with open(out_dir / "labels" / split / f"{Path(row.file).stem}.txt", "w") as f:
            f.write(f"{label_map[row.brand]} {cx:.6f} {cy:.6f} {bw:.6f} {bh:.6f}\n")

    data = {"names": brands, "nc": len(brands),
            "train": str(out_dir / "images" / "train"),
            "val": str(out_dir / "images" / "val")}
    yaml_path = out_dir / "data.yaml"
    import yaml
    yaml.safe_dump(data, open(yaml_path, "w"))
    return yaml_path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["synthetic", "finetune"], required=True)
    args = ap.parse_args()

    from ultralytics import YOLO
    settings = None  # см. config/settings.yaml models.det при необходимости

    if args.stage == "synthetic":
        meta = pd.read_parquet("data/synthetic/meta.parquet")
    else:
        syn = pd.read_parquet("data/synthetic/meta.parquet")
        real = pd.read_parquet("data/synthetic/pseudo_bbox.parquet")
        real["bbox"] = real.bbox.apply(lambda b: b if isinstance(b, list) else json.loads(b))
        meta = pd.concat([syn, real], ignore_index=True)

    brands = sorted(meta.brand.unique())
    data_yaml = build_yolo_dataset(meta, brands, Path("data/det_dataset"))

    model = YOLO("yolov8s.pt")
    results = model.train(data=str(data_yaml), epochs=30, imgsz=640,
                          project="models/det", name=args.stage)

    # оценка на ручном тест-сете (см. PLAN.md 4): подставить размеченный yaml
    print("mAP итог: см. models/det/<stage>/results.csv; "
          "честный тест на ручной разметке — отдельный прогон val")


if __name__ == "__main__":
    main()
