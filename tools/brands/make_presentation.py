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
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR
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
    path = (ROOT / name) if "/" in name else (FIG / name)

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


def add_cards(slide, cards, left=0.7, top=2.1, width=11.9, height=4.55):
    """Сетка 3×2 цветных карточек: (заголовок, текст, цвет заливки)."""
    cols, rows = 3, 2
    gap_x, gap_y = 0.28, 0.28
    cw = (width - gap_x * (cols - 1)) / cols
    ch = (height - gap_y * (rows - 1)) / rows

    for i, (title, body, color) in enumerate(cards):
        r, c = divmod(i, cols)
        x = left + c * (cw + gap_x)
        y = top + r * (ch + gap_y)
        shape = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE,
            Inches(x),
            Inches(y),
            Inches(cw),
            Inches(ch),
        )
        shape.fill.solid()
        shape.fill.fore_color.rgb = color
        shape.line.color.rgb = GREY
        shape.line.width = Pt(1)
        tf = shape.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf.margin_left = Inches(0.18)
        tf.margin_right = Inches(0.14)
        tf.margin_top = Inches(0.08)
        tf.margin_bottom = Inches(0.08)
        p0 = tf.paragraphs[0]
        _add_runs(p0, title, size=15, color=DARK, bold_default=True)
        p0.space_after = Pt(6)
        p1 = tf.add_paragraph()
        _add_runs(p1, body, size=12.5, color=DARK)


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
        "Spark 4.0.1 local[*] · Parquet + ZSTD · RapidOCR · "
        "Object Storage · DataSphere",
    )
    add_bullets(
        s,
        [
            "**ETL:** 01→02→03→04→05 и 06→05 — DAG справа; "
            "**Spark 4.0.1** в 05–06 и ноутбуке 02",
            "**ML:** **EfficientNet-B0** (pretrain → finetune **119** классов) "
            "+ **CLIP** zero-shot",
            "**Сервисы:** Object Storage, DataSphere, GitHub, Commons API, OFF, "
            "**RapidOCR**",
            "**Один узел** VPS 4 vCPU, Spark local[*]; масштабирование — смена "
            "`master` в конфиге",
        ],
        width=5.4,
        size=14,
    )
    add_image(s, "dag/pipeline_dag.png", 6.2, 1.85, 6.8)

    # 4 — processing criteria
    s = add_slide(
        prs,
        "Обработка данных",
        "6 пунктов критерия: от форматов файлов до DAG",
    )
    add_cards(
        s,
        [
            (
                "1 · Типы файлов",
                "SQL → Parquet\nJPEG → WebP q85\nOFF JSONL → Parquet",
                RGBColor(0xFD, 0xE9, 0xE9),
            ),
            (
                "2 · Схема",
                "явные StructType / pa.schema\nHive-партиции (05)",
                RGBColor(0xE8, 0xF0, 0xFE),
            ),
            (
                "3 · Сжатие",
                "ZSTD: 17,6 ГиБ → 41 МБ\nWebP: 1,2 ГБ → 479 МБ",
                RGBColor(0xE6, 0xF4, 0xEA),
            ),
            (
                "4 · Партиционирование",
                "first_letter (27)\n→ industry/brand (17 / 124)",
                RGBColor(0xFF, 0xF4, 0xE5),
            ),
            (
                "5 · Кеширование",
                ".cache() в Spark 05/06\nCatalyst без UDF",
                RGBColor(0xF3, 0xE8, 0xFF),
            ),
            (
                "6 · DAG",
                "Mermaid + PNG-схема (слайд 3)\nrunner 01→02",
                RGBColor(0xE8, 0xF7, 0xFA),
            ),
        ],
    )

    # 5 — storage
    s = add_slide(
        prs, "Хранение данных", "Object Storage, а не СУБД: 2,376 ₽/ГБ/мес против 12,9"
    )
    add_bullets(
        s,
        [
            "**Бакет bm-kalinina-artifacts:** **3 750 файлов / 640,05 МБ** · "
            "**0 ₽/мес**",
            "**Медальон:** raw → staged → curated; сырьё (~30 ГБ) в облако "
            "не грузится",
            "**Форматы и партиции:** Parquet+ZSTD, **WebP q85**; "
            "**first_letter (27)** → **industry/brand (17 / 124)**",
        ],
        width=5.8,
        size=15,
    )
    add_image(s, "reports/screenshots/bucket_structure.png", 6.1, 2.05, 6.7)
    cap = s.shapes.add_textbox(Inches(6.1), Inches(4.75), Inches(6.7), Inches(0.4))
    _add_runs(
        cap.text_frame.paragraphs[0],
        "Бакет bm-kalinina-artifacts: curated / staged / models / metrics / reports",
        size=11,
        color=GREY,
    )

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
            "**Тест:** 512 из 516 записей, **88** классов из 119 · "
            "чекпойнт **16,9 МБ** (CPU)",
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
            "**Бизнес:** автобренд-мониторинг улицы и полки на открытых данных "
            "вместо ручного аудита; **850** фото коммерчески пригодны "
            "(CC0/PD/CC BY)",
            "**Исследование:** второй домен Open Food Facts: "
            "**+9,8 п.п. macro-F1** на редких брендах",
            "**Ограничения:** шумные метки и long-tail; для production — больше "
            "данных на класс, чистка меток и детекция логотипа",
            "**Вне объёма:** YOLO и синтетика",
        ],
        width=11.9,
        size=15,
    )
    footer = s.shapes.add_textbox(
        Inches(0.7), Inches(6.45), W - Inches(1.4), Inches(0.55)
    )
    _add_runs(
        footer.text_frame.paragraphs[0],
        "**Облако:** ≈11 ₽ за сеанс (CPU c1.4), ресурсы остановлены · "
        "бакет 640 МБ — **0 ₽/мес**",
        size=13,
        color=GREY,
    )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(OUT))
    print(f"saved {OUT} ({len(prs.slides.__iter__.__self__._sldIdLst)} slides)")


if __name__ == "__main__":
    main()
