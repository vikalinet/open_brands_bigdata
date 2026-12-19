#!/usr/bin/env python3
"""Generate the 7-slide project presentation as PPTX.

Usage: python tools/brands/make_presentation.py [out.pptx]
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[2]
FIG = ROOT / "reports" / "figures"
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "reports" / "presentation.pptx"

ACCENT = RGBColor(0xB0, 0x3A, 0x3A)
DARK = RGBColor(0x2B, 0x2B, 0x2B)
GREY = RGBColor(0x6E, 0x6E, 0x6E)

W, H = Inches(13.333), Inches(7.5)


def _add_runs(paragraph, text, size=15, color=DARK, bold_default=False):
    """Добавляет текст в параграф, понимая разметку **жирным**."""
    for part in re.split(r"(\*\*.+?\*\*)", str(text)):
        if not part:
            continue

        bold = bold_default or (part.startswith("**") and part.endswith("**"))
        content = part[2:-2] if part.startswith("**") and part.endswith("**") else part
        run = paragraph.add_run()
        run.text = content
        run.font.size = Pt(size)
        run.font.bold = bold
        run.font.color.rgb = color


def add_slide(prs, title: str, subtitle: str | None = None):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    box = slide.shapes.add_textbox(
        Inches(0.7), Inches(0.45), W - Inches(1.4), Inches(0.9)
    )
    p = box.text_frame.paragraphs[0]
    p.text = title
    p.font.size = Pt(30)
    p.font.bold = True
    p.font.color.rgb = DARK

    if subtitle:
        sb = slide.shapes.add_textbox(
            Inches(0.7), Inches(1.25), W - Inches(1.4), Inches(0.5)
        )
        sp = sb.text_frame.paragraphs[0]
        sp.text = subtitle
        sp.font.size = Pt(15)
        sp.font.color.rgb = GREY

    return slide


def add_bullets(slide, items, left=0.7, top=1.9, width=6.0, size=16):
    box = slide.shapes.add_textbox(
        Inches(left), Inches(top), Inches(width), H - Inches(top + 0.6)
    )
    tf = box.text_frame
    tf.word_wrap = True

    for i, item in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        _add_runs(p, item, size=size, color=DARK)
        p.space_after = Pt(10)

    return box


def add_image(slide, name, left, top, width):
    path = FIG / name

    if not path.exists():
        return False

    slide.shapes.add_picture(str(path), Inches(left), Inches(top), width=Inches(width))

    return True


def add_table(slide, header, rows, left=0.7, top=1.9, width=11.9):
    shape = slide.shapes.add_table(
        len(rows) + 1,
        len(header),
        Inches(left),
        Inches(top),
        Inches(width),
        Inches(0.42 * (len(rows) + 1)),
    )
    table = shape.table

    for j, val in enumerate(header):
        cell = table.cell(0, j)
        cell.text_frame.clear()
        p = cell.text_frame.paragraphs[0]
        _add_runs(p, val, size=13, color=RGBColor(0xFF, 0xFF, 0xFF), bold_default=True)
        cell.fill.solid()
        cell.fill.fore_color.rgb = ACCENT

    for i, row in enumerate(rows, start=1):
        for j, val in enumerate(row):
            cell = table.cell(i, j)
            cell.text_frame.clear()
            p = cell.text_frame.paragraphs[0]
            _add_runs(p, val, size=12, color=DARK)

    return shape


def main() -> None:
    prs = Presentation()
    prs.slide_width, prs.slide_height = W, H

    # 1 — title
    s = prs.slides.add_slide(prs.slide_layouts[6])
    t = s.shapes.add_textbox(Inches(0.9), Inches(2.25), W - Inches(1.8), Inches(1.6))
    p = t.text_frame.paragraphs[0]
    p.text = "Распознавание брендов\nпо фотографиям на открытых данных"
    p.font.size = Pt(40)
    p.font.bold = True
    p.font.color.rgb = DARK
    sub = s.shapes.add_textbox(Inches(0.9), Inches(4.2), W - Inches(1.8), Inches(1.2))
    sp = sub.text_frame.paragraphs[0]
    sp.text = (
        "Автоматизация машинного обучения\n"
        "Итоговый проект по автоматизации ML-пайплайна на больших данных · "
        "Калинина Виктория"
    )
    sp.font.size = Pt(18)
    sp.font.color.rgb = GREY
    stack = s.shapes.add_textbox(
        Inches(0.9), Inches(5.75), W - Inches(1.8), Inches(0.7)
    )
    stp = stack.text_frame.paragraphs[0]
    _add_runs(
        stp,
        "Commons + Open Food Facts · Object Storage · DataSphere · "
        "Spark 4.0.1 · EfficientNet-B0 · CLIP",
        size=14,
        color=GREY,
        bold_default=False,
    )

    # 2 — task + data
    s = add_slide(
        prs,
        "Задача и данные",
        "Бизнес-задача: автоматический бренд-мониторинг улицы и полки; "
        "151 млн строк сырья",
    )

    if not add_image(s, "etl_funnel.png", 6.5, 1.8, 6.2):
        add_image(s, "candidates_per_brand.png", 6.5, 1.8, 6.2)

    add_bullets(
        s,
        [
            "**Два домена:** улица (вывески, логотипы) и полка (упаковки)",
            "**Commons:** **17,6 ГиБ / 151 024 555** строк; "
            "**OFF:** **12,93 ГБ / 4,95 млн** записей",
            "**Каталог:** 459 брендов → **304 288** кандидатов → "
            "OCR-гейт **2 122 записи** (2 118 WebP)",
            "**Итог:** **3 415** записей, **124 бренда** (в train **119** "
            "классов), **850** коммерчески пригодных (CC0/PD/CC BY)",
            "**Особенности:** long-tail (**48** брендов с 1–2 фото); "
            "метки **30 clean / 17 mixed / 17 noise**",
        ],
        width=5.7,
        size=14,
    )

    # 3 — architecture
    s = add_slide(
        prs,
        "Архитектура и сервисы",
        "Spark 4.0.1 local[*] · Parquet + ZSTD · RapidOCR/ImageHash · "
        "Object Storage · DataSphere",
    )
    add_bullets(
        s,
        [
            "**01** Парсинг SQL → Parquet: **64,2 мин**, **39 183 строк/с**",
            "**02** Канонизация бренда: **pandas + Aho-Corasick**",
            "**03** Скачивание через **Commons API**, **3 волны**",
            "**04** **RapidOCR + pHash**: **2 122 записи / 124 бренда**",
            "**05** Консолидация: партиции **industry/brand**",
            "**06** **OFF:** Spark **rlike + when()**, **2 820 записей**",
            "**ML:** **EfficientNet-B0** (pretrain → finetune **119** классов) "
            "+ **CLIP** zero-shot",
            "**Сервисы:** Object Storage, DataSphere, GitHub, Commons API, OFF",
        ],
        width=5.6,
        size=13,
    )
    add_image(s, "candidates_per_brand.png", 6.6, 2.0, 6.0)

    # 4 — processing criteria
    s = add_slide(
        prs,
        "Обработка данных",
        "6 пунктов критерия: форматы, схемы, сжатие, партиционирование, "
        "кеширование, DAG",
    )
    add_table(
        s,
        ["Пункт", "Как реализовано"],
        [
            ["**Тип файлов**", "SQL→Parquet, JPEG→WebP q85 (**1,2 ГБ → 479 МБ**)"],
            ["**Схема**", "явные **StructType/pa.schema** (01/02/06), партиции 05"],
            ["**Сжатие**", "префильтр + **ZSTD**: **17,6 ГиБ → 41 МБ** (1,93 млн)"],
            [
                "**Партиционирование**",
                "**first_letter (27)** → **industry/brand (124)**",
            ],
            ["**Кеширование**", "**.cache() в 05/06**, Catalyst без UDF"],
            ["**DAG**", "**pipeline_dag.md** + Mermaid + run_street_pipeline.py"],
        ],
        top=2.05,
        width=11.9,
    )
    add_bullets(
        s,
        [
            "**Spark 4.0.1 local[*]** · Parquet+ZSTD · Hive-партиции · "
            "**DAG:** 01→02→03→04→05, 06→05, splits→pretrain→finetune / CLIP"
        ],
        left=0.7,
        top=5.35,
        width=11.9,
        size=12,
    )

    # 5 — storage
    s = add_slide(
        prs, "Хранение данных", "Object Storage, а не СУБД: 2,376 ₽/ГБ/мес против 12,9"
    )
    add_bullets(
        s,
        [
            "**Бакет bm-kalinina-artifacts:** **3 750 файлов / 640,05 МБ**, "
            "**0 ₽/мес**",
            "**Медальон:** raw → staged → curated; сырьё (~30 ГБ) в облако "
            "не грузится",
            "**Форматы:** Parquet+ZSTD (метаданные), **WebP q85** "
            "(**1,2 ГБ → 479 МБ**)",
            "**Партиции:** first_letter (**27**) → industry/brand (**17 / 124**)",
            "**Small files:** батчи по **500 тыс.** строк",
            "**Выбор:** S3 читает бинарные объекты напрямую, дешевле СУБД; "
            "20 PNG в figures/",
        ],
        width=5.9,
        size=13,
    )
    add_image(s, "license_pie.png", 6.9, 1.9, 5.6)

    # 6 — results
    s = add_slide(
        prs,
        "Результаты",
        "EfficientNet-B0 @224px, 12 эпох · pretrain 905 с "
        "+ finetune 2 384 с · CLIP zero-shot",
    )
    add_table(
        s,
        ["Эксперимент", "Классов", "top-1", "top-5", "macro-F1"],
        [
            ["CLIP zero-shot", 85, "0,4707", "0,6406", "—"],
            ["Уличные, ≥3 фото", 64, "0,5433", "0,7233", "0,3436"],
            ["Уличные, все", 113, "0,5080", "0,6656", "0,3059"],
            [
                "**+ Open Food Facts**",
                "**119**",
                "**0,5156**",
                "**0,6680**",
                "**0,4041**",
            ],
            ["38 верифиц. брендов", 38, "0,5973", "0,7651", "0,3128"],
        ],
        top=1.9,
        width=7.0,
    )
    add_bullets(
        s,
        [
            "**Работоспособность:** top-1 **0,5156** против **0,0084** "
            "случайного (≈**61×**); top-5 **0,6680** (≈**16×**)",
            "**Вклад OFF:** **+0,8** п.п. top-1 и **+9,8** п.п. macro-F1 "
            "(именно редкие классы)",
            "**Время:** pretrain **905 с** + finetune **2 384 с** на CPU (4 vCPU); "
            "чекпойнт **16,9 МБ**",
            "**Тест:** 512 из 516 записей, **88** классов из 119; "
            "**CLIP:** 0,4707 / 0,6406 (85 классов)",
        ],
        left=0.7,
        top=4.65,
        width=7.0,
        size=12,
    )
    add_image(s, "experiments_comparison.png", 7.9, 1.7, 5.0)

    # 7 — conclusions
    s = add_slide(prs, "Выводы для бизнеса и исследования")
    add_bullets(
        s,
        [
            "**Бизнес:** автобренд-мониторинг улицы и полки вместо ручного аудита",
            "**Лицензии:** **850** коммерчески пригодных фото (CC0/PD/CC BY), "
            "атрибуция сохранена",
            "**Исследование:** OFF дал **+0,8 п.п. top-1** и **+9,8 п.п. macro-F1** "
            "(редкие классы)",
            "**Модель:** EfficientNet-B0 @224px, **119** классов: top-1 **0,5156** · "
            "top-5 **0,6680** · macro-F1 **0,4041**",
            "**Чистые бренды:** **38** верифицированных (30 чистых + 8 OFF): "
            "top-1 **0,5973** · top-5 **0,7651**",
            "**Ограничения:** шумные метки (30 clean / 17 mixed / 17 noise), "
            "1 узел Spark local[*]",
            "**Вне объёма:** YOLO и синтетика; 0,5967 (64 кл.) не воспроизвёлся "
            "(0,5433)",
        ],
        width=11.9,
        size=15,
    )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(OUT))
    print(f"saved {OUT} ({len(prs.slides.__iter__.__self__._sldIdLst)} slides)")


if __name__ == "__main__":
    main()
