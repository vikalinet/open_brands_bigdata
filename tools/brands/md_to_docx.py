#!/usr/bin/env python3
"""Конвертер Markdown-отчёта в .docx.

Поддержка: заголовки #..####, таблицы GitHub-формата, маркированные и
нумерованные списки, блоки кода ```, **жирный**, `код в строке`.

Запуск: python tools/brands/md_to_docx.py [вход.md] [выход.docx]
"""

import os
import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml.shared import OxmlElement
from docx.shared import Inches, Pt, RGBColor

DEFAULT_IN = r"reports\report.md"
DEFAULT_OUT = r"reports\report.docx"

MONO_FONT = "Consolas"
BODY_FONT = "Calibri"


def set_cell_bg(cell, hex_color):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), hex_color)
    tc_pr.append(shd)


def add_runs(paragraph, text, base_size=None):
    """Разбирает **bold** и `code` внутри одной строки."""
    for chunk in re.split(r"(\*\*.+?\*\*|`[^`]+`)", text):
        if not chunk:
            continue

        if chunk.startswith("**") and chunk.endswith("**"):
            run = paragraph.add_run(chunk[2:-2])
            run.bold = True
        elif chunk.startswith("`") and chunk.endswith("`"):
            run = paragraph.add_run(chunk[1:-1])
            run.font.name = MONO_FONT
            run.font.color.rgb = RGBColor(0xA3, 0x1D, 0x1D)
        else:
            run = paragraph.add_run(chunk)

        if base_size:
            run.font.size = Pt(base_size)

    return paragraph


def parse_table(block):
    rows = []

    for line in block:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]

        if all(re.fullmatch(r":?-{2,}:?", c or "-") for c in cells):
            continue

        rows.append(cells)

    return rows


def add_table(doc, rows):
    if not rows:
        return

    ncols = max(len(r) for r in rows)
    table = doc.add_table(rows=0, cols=ncols)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.LEFT

    for i, cells in enumerate(rows):
        row = table.add_row().cells

        for j in range(ncols):
            text = cells[j] if j < len(cells) else ""
            para = row[j].paragraphs[0]
            add_runs(para, text, base_size=10)

            for run in para.runs:
                run.font.name = BODY_FONT

                if i == 0:
                    run.bold = True

            if i == 0:
                set_cell_bg(row[j], "D9E2F3")

    doc.add_paragraph()


def add_code_block(doc, lines):
    for line in lines:
        para = doc.add_paragraph()
        para.paragraph_format.left_indent = Pt(12)
        para.paragraph_format.space_after = Pt(0)
        run = para.add_run(line if line else " ")
        run.font.name = MONO_FONT
        run.font.size = Pt(9)

    doc.add_paragraph()


def add_image(doc, alt, rel_path, base_dir):
    """Вставляет картинку по центру (ширина 6,2") и подпись из alt."""
    img_path = (
        (base_dir / rel_path).resolve() if not os.path.isabs(rel_path) else rel_path
    )

    if not os.path.exists(img_path):
        para = doc.add_paragraph()
        add_runs(para, f"[нет файла: {rel_path}]")

        return

    para = doc.add_paragraph()
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    para.add_run().add_picture(str(img_path), width=Inches(6.2))

    if alt:
        cap = doc.add_paragraph()
        cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = cap.add_run(alt)
        run.italic = True
        run.font.size = Pt(9)
        run.font.color.rgb = RGBColor(0x55, 0x55, 0x55)


def convert(src, dst):
    with open(src, encoding="utf-8") as f:
        raw = f.read().splitlines()

    base_dir = Path(src).resolve().parent

    doc = Document()
    doc.styles["Normal"].font.name = BODY_FONT
    doc.styles["Normal"].font.size = Pt(11)

    i = 0

    while i < len(raw):
        line = raw[i]
        stripped = line.strip()

        m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", stripped)

        if m:
            add_image(doc, m.group(1), m.group(2), base_dir)
            i += 1
            continue

        if stripped.startswith(">"):
            text = re.sub(r"^>\s?", "", stripped)

            if text:
                para = doc.add_paragraph()
                para.paragraph_format.left_indent = Pt(12)
                run = para.add_run(text)
                run.italic = True
                run.font.color.rgb = RGBColor(0x44, 0x44, 0x44)

            i += 1
            continue

        if stripped.startswith("```"):
            block = []
            i += 1

            while i < len(raw) and not raw[i].strip().startswith("```"):
                block.append(raw[i])
                i += 1

            add_code_block(doc, block)
            i += 1
            continue

        if stripped.startswith("|"):
            block = []

            while i < len(raw) and raw[i].strip().startswith("|"):
                block.append(raw[i])
                i += 1

            add_table(doc, parse_table(block))
            continue

        m = re.match(r"^(#{1,4})\s+(.*)$", stripped)

        if m:
            level = len(m.group(1))
            text = m.group(2)

            if level == 1:
                doc.add_heading(text, level=0)
            else:
                doc.add_heading(re.sub(r"\*\*|`", "", text), level=level - 1)

            i += 1
            continue

        if stripped == "---":
            i += 1
            continue

        m = re.match(r"^(\s*)[-*]\s+(.*)$", line)

        if m:
            indent = len(m.group(1))
            para = doc.add_paragraph(
                style="List Bullet" if indent < 2 else "List Bullet 2"
            )
            add_runs(para, m.group(2))
            i += 1
            continue

        m = re.match(r"^(\s*)(\d+)\.\s+(.*)$", line)

        if m:
            para = doc.add_paragraph(style="List Number")
            add_runs(para, m.group(3))
            i += 1
            continue

        if stripped:
            para = doc.add_paragraph()
            add_runs(para, stripped)

        i += 1

    doc.save(dst)

    return dst


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_IN
    dst = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_OUT
    convert(src, dst)
    size = os.path.getsize(dst) / 1024
    print(f"готово: {dst} ({size:.0f} KB)")


if __name__ == "__main__":
    main()
