"""Генерация ноутбуков DataSphere из одного источника.

Запуск:
    python tools/cloud/make_notebooks.py
"""

from __future__ import annotations

import json
from pathlib import Path

try:
    import black
except ImportError:  # pragma: no cover
    black = None

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "notebooks"

BUCKET = "bm-kalinina-artifacts"


def md(text: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": text.splitlines(True)}


def code(text: str) -> dict:
    if black is not None:
        try:
            text = black.format_str(text, mode=black.Mode())
        except Exception:
            pass  # ячейки с magics (!pip) black не парсит

    return {
        "cell_type": "code",
        "execution_count": None,
        "metadata": {},
        "outputs": [],
        "source": text.splitlines(True),
    }


def nb(cells: list[dict]) -> dict:
    return {
        "cells": cells,
        "metadata": {
            "kernelspec": {
                "display_name": "Python 3.12",
                "language": "python",
                "name": "python3",
            },
            "language_info": {"name": "python", "version": "3.12"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }


CONNECT = f"""import os
import boto3
from botocore.config import Config

# В DataSphere ключи сервисного аккаунта кладутся в секреты проекта
# (DataSphere UI → Secrets), а не в код: ноутбук попадает в git.
BUCKET = os.environ.get("BM_BUCKET", "{BUCKET}")

s3 = boto3.client(
    "s3",
    endpoint_url="https://storage.yandexcloud.net",
    aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
    aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
    region_name="ru-central1",
    config=Config(signature_version="s3v4"),
)

resp = s3.list_objects_v2(Bucket=BUCKET, Prefix="curated/", Delimiter="/")
print("префиксы в curated/:")
for p in resp.get("CommonPrefixes", [])[:20]:
    print("  ", p["Prefix"])
print("объектов в бакете:", resp.get("KeyCount", "?"))
"""


def notebook_storage() -> dict:
    return nb(
        [
            md(
                "# 01. Хранение: Object Storage и Parquet\n"
                "\n"
                "Проверяем, что данные проекта лежат в S3 в виде партиционированного\n"
                "Parquet в объектном хранилище.\n"
                "\n"
                "Структура бакета:\n"
                "\n"
                "```\n"
                "curated/            — финальный датасет: 3415 фото "
                "(2122 street + 1293 OFF), splits_v2_rel.parquet\n"
                "staged/             — промежуточные артефакты стадий ETL\n"
                "metrics/            — метрики обучения (JSON)\n"
                "models/             — чекпоинты и classes.json\n"
                "reports/figures/    — графики\n"
                "```\n"
            ),
            code(CONNECT),
            md(
                "## Чтение партиционированного Parquet\n"
                "\n"
                'Стадия 05 пишет данные через `partition_cols=["industry", "brand"]`,\n'
                "поэтому префикс бренда и отрасли уходит в путь, а не в тело файла.\n"
                "Читаем весь набор одним `read_parquet` — схема объединяется\n"
                "автоматически, партиции становятся колонками."
            ),
            code("""import io
import pandas as pd

obj = s3.get_object(Bucket=BUCKET, Key="curated/splits_v2_rel.parquet")
df = pd.read_parquet(io.BytesIO(obj["Body"].read()))

print("строк:", len(df), "колонок:", len(df.columns))
print("колонки:", list(df.columns))
print("commercial_ok=True:", int(df["commercial_ok"].sum()))
df.head()"""),
            md("## Распределение по сплитам и лицензиям"),
            code("""print(df.split.value_counts().to_string())
print()
print("брендов:", df.brand.nunique())
print("лицензий:", df.license.nunique())
print()
print(df.license.value_counts().to_string())"""),
            md(
                "## Проверка партиций в бакете\n"
                "\n"
                "Партиционирование по `industry/brand` даёт читаемый каталог и\n"
                "позволяет читать только нужную отрасль (partition pruning).\n"
                "Партиции живут в `curated/metadata.parquet/`, а сами фото — в\n"
                "`curated/images/<industry>/<brand>/`."
            ),
            code("""resp = s3.list_objects_v2(
    Bucket=BUCKET, Prefix="curated/metadata.parquet/", Delimiter="/", MaxKeys=30
)
prefixes = [p["Prefix"] for p in resp.get("CommonPrefixes", [])]
print(f"партиций industry/: {len(prefixes)}")
for p in prefixes[:10]:
    print("  ", p)"""),
        ]
    )


def notebook_spark() -> dict:
    return nb(
        [
            md(
                "# 02. Обработка: Spark над датасетом\n"
                "\n"
                "Агрегация данных в Spark: чтение Parquet из S3 и группировки.\n"
                ""
                "\n"
                "Код работает в DataSphere и локально в `local[*]`.\n"
                ""
            ),
            code(CONNECT),
            md(
                "## Подготовка окружения: PySpark и Java\n"
                "\n"
                "В образе DataSphere `DS Default` нет PySpark и JVM. Ячейка ниже "
                "ставит\n"
                "`pyspark==4.0.1` в пользовательский `site-packages` и при "
                "необходимости\n"
                "скачивает портативный Temurin JRE 17 в `~/jre17`; локально эти "
                "шаги\n"
                "пропускаются, если окружение уже готово."
            ),
            code("""import importlib.util
import os
import platform
import shutil
import site
import subprocess
import sys
from pathlib import Path

os.environ["SPARK_LOCAL_IP"] = "127.0.0.1"
os.environ["SPARK_LOCAL_HOSTNAME"] = "127.0.0.1"

if importlib.util.find_spec("pyspark") is None:
    print("устанавливаю pyspark==4.0.1 в user-site...")
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "--user", "pyspark==4.0.1"],
        check=True,
    )
    user_site = subprocess.check_output(
        [sys.executable, "-m", "site", "--user-site"], text=True
    ).strip()
    if user_site:
        site.addsitedir(user_site)

import pyspark

print("pyspark:", pyspark.__version__, "|", pyspark.__file__)

jre_dir = Path.home() / "jre17"
java_bin = jre_dir / "bin" / "java"

if not java_bin.exists() and shutil.which("java") is None:
    if platform.system() == "Linux":
        import urllib.request

        print("скачиваю Temurin JRE 17...")
        archive = Path("/tmp/jre17.tar.gz")
        url = (
            "https://api.adoptium.net/v3/binary/latest/17/ga/linux/x64/"
            "jre/hotspot/normal/eclipse"
        )
        urllib.request.urlretrieve(url, archive)
        jre_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["tar", "-xzf", str(archive), "-C", str(jre_dir), "--strip-components=1"],
            check=True,
        )
    else:
        print("Java не найдена — установите JDK 17 и задайте JAVA_HOME")

if java_bin.exists():
    os.environ["JAVA_HOME"] = str(jre_dir)
    os.environ["PATH"] = f"{jre_dir / 'bin'}:{os.environ.get('PATH', '')}"
elif shutil.which("java") and not os.environ.get("JAVA_HOME"):
    java_path = Path(shutil.which("java")).resolve()
    os.environ["JAVA_HOME"] = str(java_path.parent.parent)

print("JAVA_HOME:", os.environ.get("JAVA_HOME"))
java_cmd = str(java_bin) if java_bin.exists() else "java"
subprocess.run([java_cmd, "-version"], check=False)"""),
            md(
                "## Spark-сессия\n"
                "\n"
                "Для S3 нужны два пакета Hadoop-AWS: `hadoop-aws` и "
                "`aws-java-sdk-bundle`.\n"
                "Версия подбирается под установленный Spark: 4.x работает с "
                "Hadoop 3.4.1,\n"
                "3.5 — с Hadoop 3.3.4."
            ),
            code("""from pyspark.sql import SparkSession
import pyspark

if pyspark.__version__.startswith("4."):
    pkgs = ("org.apache.hadoop:hadoop-aws:3.4.1,"
            "com.amazonaws:aws-java-sdk-bundle:1.12.367")
else:
    pkgs = ("org.apache.hadoop:hadoop-aws:3.3.4,"
            "com.amazonaws:aws-java-sdk-bundle:1.12.262")

spark = (
    SparkSession.builder
    .appName("brand-monitoring")
    .master("local[*]")
    .config("spark.driver.host", "127.0.0.1")
    .config("spark.driver.bindAddress", "127.0.0.1")
    .config("spark.ui.enabled", "false")
    .config("spark.jars.packages", pkgs)
    .config("spark.hadoop.fs.s3a.endpoint", "https://storage.yandexcloud.net")
    .config("spark.hadoop.fs.s3a.access.key", os.environ["AWS_ACCESS_KEY_ID"])
    .config("spark.hadoop.fs.s3a.secret.key", os.environ["AWS_SECRET_ACCESS_KEY"])
    .config("spark.hadoop.fs.s3a.path.style.access", "true")
    .config("spark.hadoop.fs.s3a.impl",
            "org.apache.hadoop.fs.s3a.S3AFileSystem")
    .getOrCreate()
)
print("Spark", spark.version, "| jar-ы:", pkgs)
spark.version"""),
            md(
                "## Чтение партиционированного Parquet из S3\n"
                "\n"
                "Стадия 05 пишет метаданные через "
                '`partition_cols=["industry", "brand"]`\n'
                "в `curated/metadata.parquet/`, поэтому префикс бренда и отрасли\n"
                "уходит в путь, а не в тело файла. Spark сам объединяет схему\n"
                "партиций в колонки — отдельно их разбирать не нужно."
            ),
            code("""path = f"s3a://{BUCKET}/curated/metadata.parquet"
df = spark.read.parquet(path)
df.printSchema()
print("строк:", df.count())"""),
            md(
                "## Агрегация: бренды, отрасли, лицензии\n"
                "\n"
                "Агрегация по отраслям и брендам.\n"
                ""
            ),
            code("""from pyspark.sql import functions as F

by_industry = (
    df.groupBy("industry")
      .agg(
          F.count("*").alias("photos"),
          F.countDistinct("brand").alias("brands"),
          F.round(F.avg(F.col("commercial_ok").cast("double")), 3)
           .alias("commercial_ok_share"),
      )
      .orderBy(F.desc("photos"))
)
by_industry.show(truncate=False)"""),
            md(
                "## Топ-бренды и long-tail\n"
                "\n"
                "Long-tail: часть брендов представлена 1–2 кадрами; финальная "
                "модель\n"
                "обучалась на всех 119 классах (`min-class-size 1`) с "
                "`WeightedRandomSampler`."
            ),
            code("""import numpy as np

by_brand = (
    df.groupBy("brand").agg(F.count("*").alias("photos"))
      .orderBy(F.desc("photos"))
)
by_brand.show(10, truncate=False)

counts = [r["photos"] for r in by_brand.collect()]
print(f"брендов: {len(counts)}")
print(f"медиана фото на бренд: {np.median(counts):.0f}")
print(f"брендов с 1-2 фото: {sum(1 for c in counts if c <= 2)}")"""),
            md(
                "## Запись результата обратно в S3\n"
                "\n"
                "Результат агрегации пишется в `metrics/`.\n"
                ""
            ),
            code("""(
    by_industry.write
    .mode("overwrite")
    .parquet(f"s3a://{BUCKET}/metrics/industry_stats")
)
print("записано metrics/industry_stats")"""),
        ]
    )


def notebook_train() -> dict:
    return nb(
        [
            md(
                "# 03. Обучение: EfficientNet-B0 на GPU\n"
                "\n"
                "Демонстрация обучения EfficientNet-B0 на GPU в DataSphere.\n"
                "Пайплайн повторяет `training/train_cls.py`.\n"
                ""
                "\n"
                "Демонстрационный прогон на уличном слое "
                "(`splits.parquet`, 64 класса,\n"
                "224px): ориентир **top-1 ≈ 0.54**.\n"
                "Финальная модель — 119 классов (улица + OFF), 224px:\n"
                "**top-1 0.5156, top-5 0.6680, macro-F1 0.4041**; на 38 "
                "верифицированных брендах (30 чистых уличных классов + 8 "
                "продуктовых)\n"
                "top-1 0.5973."
            ),
            code(CONNECT),
            md("## Зависимости"),
            code("""!pip install -q timm torch torchvision 2>&1 | tail -2
import torch
import timm

print("torch", torch.__version__, "| cuda:", torch.cuda.is_available())
print("timm", timm.__version__)

if torch.cuda.is_available():
    print("GPU:", torch.cuda.get_device_name(0))"""),
            md(
                "## Данные: splits.parquet из S3\n"
                "\n"
                "Фото не копируем локально: `boto3` читает WebP прямо из бакета.\n"
                "При 479 МБ и 2118 файлах это быстрее, чем ждать копирования."
            ),
            code("""import io, json
import pandas as pd

obj = s3.get_object(Bucket=BUCKET, Key="curated/splits.parquet")
df = pd.read_parquet(io.BytesIO(obj["Body"].read()))
print(df.split.value_counts().to_string())
print("брендов:", df.brand.nunique())"""),
            md(
                "## Отбор классов\n"
                "\n"
                "`min_class_size=3` — тот же порог, что в финальном прогоне: бренды\n"
                "с 1–2 фото физически нельзя выучить, они только размывают softmax."
            ),
            code("""MIN_CLASS = 3
train_counts = df[df.split == "train"].brand.value_counts()
keep = set(train_counts[train_counts >= MIN_CLASS].index)
sub = df[df.brand.isin(keep)].reset_index(drop=True)

print(f"классов: {len(keep)} из {df.brand.nunique()}")
print(f"фото: {len(sub)} из {len(df)}")
sub.split.value_counts()"""),
            md(
                "## Трансформации\n"
                "\n"
                "Важное правило: аугментации только для train. val/test должны быть\n"
                "детерминированными, иначе метрика зависит от случайного кропа."
            ),
            code("""from torchvision import transforms

IMG = 224

train_tf = transforms.Compose([
    transforms.RandomResizedCrop(IMG, scale=(0.7, 1.0)),
    transforms.ColorJitter(0.2, 0.2, 0.2),
    transforms.RandomRotation(10),
    transforms.RandomHorizontalFlip(),
    transforms.ToTensor(),
    transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
])

eval_tf = transforms.Compose([
    transforms.Resize(int(IMG * 1.14)),
    transforms.CenterCrop(IMG),
    transforms.ToTensor(),
    transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
])

print("трансформации готовы")"""),
            md("## Датасет и загрузчики"),
            code('''from PIL import Image
from pathlib import PurePosixPath
from torch.utils.data import Dataset, DataLoader

class BrandDataset(Dataset):
    """Фото берутся из бакета по тому же правилу, что и при сборке датасета.

    В splits.parquet колонка `file` хранит путь к сырому jpg на машине ETL,
    а в бакет выложены сжатые WebP по схеме
    curated/images/<industry>/<brand>/<stem>.webp. Маппинг по stem, а не по
    полному пути: путь к сырью в облаке не существует.
    """

    def __init__(self, frame, classes, tf):
        self.frame = frame.reset_index(drop=True)
        self.classes = classes
        self.tf = tf
        self.idx = {c: i for i, c in enumerate(classes)}

    def __len__(self):
        return len(self.frame)

    def __getitem__(self, i):
        row = self.frame.iloc[i]
        stem = PurePosixPath(row.file).stem
        key = f"curated/images/{row.industry}/{row.brand}/{stem}.webp"
        obj = s3.get_object(Bucket=BUCKET, Key=key)
        img = Image.open(io.BytesIO(obj["Body"].read())).convert("RGB")
        return self.tf(img), self.idx[row.brand]

classes = sorted(keep)
train_ds = BrandDataset(sub[sub.split == "train"], classes, train_tf)
val_ds = BrandDataset(sub[sub.split == "val"], classes, eval_tf)
test_ds = BrandDataset(sub[sub.split == "test"], classes, eval_tf)

train_dl = DataLoader(train_ds, batch_size=32, shuffle=True, num_workers=4)
val_dl = DataLoader(val_ds, batch_size=64, num_workers=4)
test_dl = DataLoader(test_ds, batch_size=64, num_workers=4)
print(f"train {len(train_ds)}, val {len(val_ds)}, test {len(test_ds)}")'''),
            md(
                "## Модель\n"
                "\n"
                "`efficientnet_b0` вместо `convnext_tiny`: в проверке на шумовых\n"
                "тензорах ConvNeXt давал одинаковый выход для всех входов\n"
                "(`std = 0.000`), EfficientNet — `acc = 1.000`."
            ),
            code("""import torch.nn as nn
import timm

device = "cuda" if torch.cuda.is_available() else "cpu"
model = timm.create_model(
    "efficientnet_b0", pretrained=True, num_classes=len(classes)
).to(device)
opt = torch.optim.AdamW(model.parameters(), lr=5e-4, weight_decay=1e-4)
loss_fn = nn.CrossEntropyLoss(label_smoothing=0.05)

print("параметров:", sum(p.numel() for p in model.parameters()) // 1000, "K")"""),
            md("## Обучение и валидация"),
            code("""import time

def evaluate(model, dl):
    model.eval()
    correct = total = 0
    with torch.no_grad():
        for x, y in dl:
            x, y = x.to(device), y.to(device)
            correct += (model(x).argmax(1) == y).sum().item()
            total += y.numel()
    return correct / total

history = []
for epoch in range(1, 16):
    model.train()
    t0 = time.time()
    run_loss = n = 0
    for x, y in train_dl:
        x, y = x.to(device), y.to(device)
        opt.zero_grad()
        out = model(x)
        loss = loss_fn(out, y)
        loss.backward()
        opt.step()
        run_loss += loss.item(); n += 1
    val_acc = evaluate(model, val_dl)
    history.append({"epoch": epoch, "loss": round(run_loss / n, 4),
                    "val_top1": round(val_acc, 4),
                    "sec": round(time.time() - t0, 1)})
    print(history[-1])"""),
            md("## Финальная оценка на test"),
            code("""test_acc = evaluate(model, test_dl)
print(f"test top-1: {test_acc:.4f}")

# сохраняем чекпоинт обратно в бакет
buf = io.BytesIO()
torch.save(model.state_dict(), buf)
buf.seek(0)
s3.put_object(Bucket=BUCKET, Key="models/datasphere_efficientnet_b0.pt",
              Body=buf.read())
print("чекпоинт загружен в models/datasphere_efficientnet_b0.pt")"""),
        ]
    )


def notebook_eval() -> dict:
    return nb(
        [
            md(
                "# 04. Оценка и сравнение с baseline\n"
                "\n"
                "Метрики из `metrics/`, confusion matrix и сравнение с CLIP.\n"
                "Все значения читаются из S3."
            ),
            code(CONNECT),
            md("## Метрики обучения"),
            code("""import json

def load(key):
    obj = s3.get_object(Bucket=BUCKET, Key=key)
    return json.loads(obj["Body"].read())

ft = load("metrics/cls_finetune_v2_off.json")
clip = load("metrics/clip_baseline.json")
pre = load("metrics/cls_pretrain.json")
clean = load("metrics/cls_v2_clean30.json")

print("pretrain (2 класса):", {k: pre["test"][k] for k in ("top1", "top5", "macro_f1")})
print("finetune (119 классов, n=%d):" % ft["n"],
      {k: ft[k] for k in ("top1", "top5", "macro_f1")})
print("CLIP zero-shot (%d классов):" % clip["n_classes"],
      clip["top1"], clip["top5"])
print(
    "38 верифицированных брендов (30 чистых уличных + 8 продуктовых):",
    {k: clean[k] for k in ("top1", "top5", "macro_f1")},
)"""),
            md("## Сравнительная таблица"),
            code("""import pandas as pd

rows = [
    {"model": "случайное угадывание (119 классов)", "classes": 119,
     "top1": 1 / 119, "top5": 5 / 119, "macro_f1": None},
    {"model": "CLIP zero-shot", "classes": clip["n_classes"],
     "top1": clip["top1"], "top5": clip["top5"], "macro_f1": None},
    {"model": "EfficientNet-B0 (улица + OFF)", "classes": 119,
     "top1": ft["top1"], "top5": ft["top5"], "macro_f1": ft["macro_f1"]},
    {"model": "то же, 38 верифицированных брендов", "classes": clean["n_classes_eval"],
     "top1": clean["top1"], "top5": clean["top5"], "macro_f1": clean["macro_f1"]},
]
pd.DataFrame(rows).round(4)"""),
            md("## Confusion matrix"),
            code("""import matplotlib.pyplot as plt
import seaborn as sns

cm = pd.DataFrame(ft["confusion_matrix"],
                  index=ft["labels"],
                  columns=ft["labels"])
top = cm.sum(axis=1).sort_values(ascending=False).head(20).index
cm = cm.loc[top, top]

plt.figure(figsize=(12, 10))
sns.heatmap(cm, annot=True, fmt="d", cmap="Blues", cbar=False,
            annot_kws={"size": 7})
plt.title("Confusion matrix, 20 самых населённых брендов")
plt.xticks(rotation=45, ha="right", fontsize=8)
plt.yticks(fontsize=8)
plt.tight_layout()
plt.show()"""),
            md("## Кривые обучения"),
            code("""hist = pd.DataFrame(load("metrics/histories.json")["finetune_off"])
hist[["epoch", "loss", "train_top1", "val_top1", "val_macro_f1"]].round(3)"""),
            md(
                "## Вывод\n"
                "\n"
                "- Модель обходит zero-shot CLIP на **+4,5 п.п. top-1** "
                "(0,5156 против\n"
                "  0,4707), при этом классов больше: 119 против 85.\n"
                "- Второй домен (Open Food Facts) дал **+0,8 п.п. top-1 и +9,8 п.п.\n"
                "  macro-F1** относительно 113 классов только уличного слоя.\n"
                "- На 38 верифицированных брендах top-1 **0,5973**, top-5 **0,7651**.\n"
                "- Ограничение меток: ручной аудит 64 уличных классов — 30 clean /\n"
                "  17 mixed / 17 noise (`config/brand_quality.json`)."
            ),
        ]
    )


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    notebooks = {
        "01_storage_s3.ipynb": notebook_storage(),
        "02_processing_spark.ipynb": notebook_spark(),
        "03_train_gpu.ipynb": notebook_train(),
        "04_eval_report.ipynb": notebook_eval(),
    }

    for name, data in notebooks.items():
        path = OUT / name
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        print(f"записан {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
