#!/usr/bin/env python3
"""Конвертер Markdown-отчёта в .docx с оформлением по ГОСТ.

Оформление: A4, поля 30/15/20/20 мм, Times New Roman 14 пт, полуторный
интервал, выравнивание по ширине, абзацный отступ 1,25 см, титульный лист,
нумерация страниц внизу по центру (на титуле не выводится), таблицы и
рисунки по центру без искажения пропорций.

Поддержка: заголовки #..####, таблицы GitHub-формата, маркированные и
нумерованные списки (включая переносы строк), блоки кода ```, **жирный**,
`код в строке`.

Запуск: python tools/brands/md_to_docx.py [вход.md] [выход.docx]
"""

import os
import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml.shared import OxmlElement
from docx.shared import Cm, Mm, Pt, RGBColor
from PIL import Image as PILImage

DEFAULT_IN = r"reports\report.md"
DEFAULT_OUT = r"reports\report.docx"

BODY_FONT = "Times New Roman"
MONO_FONT = "Courier New"
BLACK = RGBColor(0x00, 0x00, 0x00)
CONTENT_WIDTH_CM = 16.5  # 210 - 30 (слева) - 15 (справа)
MAX_IMAGE_HEIGHT_CM = 21.0


def set_run_font(run, name=BODY_FONT, size=None, bold=None, italic=None, color=BLACK):
    run.font.name = name
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.get_or_add_rFonts()

    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rfonts.set(qn(attr), name)

    if size is not None:
        run.font.size = Pt(size)

    if bold is not None:
        run.bold = bold

    if italic is not None:
        run.italic = italic

    if color is not None:
        run.font.color.rgb = color


def set_cell_bg(cell, hex_color):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tc_pr.append(shd)


def add_runs(paragraph, text, base_size=14, mono_size=None):
    """Разбирает **bold** и `code` внутри одной строки."""
    if mono_size is None:
        mono_size = max(8, base_size - 2)

    for chunk in re.split(r"(\*\*.+?\*\*|`[^`]+`)", text):
        if not chunk:
            continue

        if chunk.startswith("**") and chunk.endswith("**"):
            run = paragraph.add_run(chunk[2:-2])
            set_run_font(run, BODY_FONT, base_size, bold=True)
        elif chunk.startswith("`") and chunk.endswith("`"):
            run = paragraph.add_run(chunk[1:-1])
            set_run_font(run, MONO_FONT, mono_size, bold=False)
        else:
            run = paragraph.add_run(chunk)
            set_run_font(run, BODY_FONT, base_size)

    return paragraph


def add_body_paragraph(doc, text):
    para = doc.add_paragraph()
    pf = para.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    pf.first_line_indent = Cm(1.25)
    pf.left_indent = Cm(0)
    pf.line_spacing = 1.5
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    add_runs(para, text, base_size=14)

    return para


def add_note_paragraph(doc, text):
    para = doc.add_paragraph()
    pf = para.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    pf.first_line_indent = Cm(1.25)
    pf.left_indent = Cm(0)
    pf.line_spacing = 1.5
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    add_runs(para, text, base_size=12)

    return para


def add_spacer(doc, pt=6):
    para = doc.add_paragraph()
    pf = para.paragraph_format
    pf.first_line_indent = Cm(0)
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.line_spacing = 1.0
    run = para.add_run("")
    set_run_font(run, BODY_FONT, 6)

    return para


def add_heading(doc, text, level):
    if level == 2:  # ## -> структурный заголовок раздела
        para = doc.add_paragraph(style="Heading 1")
        pf = para.paragraph_format
        pf.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pf.first_line_indent = Cm(0)
        pf.left_indent = Cm(0)
        pf.space_before = Pt(12)
        pf.space_after = Pt(6)
        pf.line_spacing = 1.5
        pf.keep_with_next = True
        run = para.add_run(text.upper())
        set_run_font(run, BODY_FONT, 16, bold=True)

        return para

    if level == 3:  # ### -> подраздел
        para = doc.add_paragraph(style="Heading 2")
        pf = para.paragraph_format
        pf.alignment = WD_ALIGN_PARAGRAPH.LEFT
        pf.first_line_indent = Cm(1.25)
        pf.left_indent = Cm(0)
        pf.space_before = Pt(10)
        pf.space_after = Pt(4)
        pf.line_spacing = 1.5
        pf.keep_with_next = True
        run = para.add_run(text)
        set_run_font(run, BODY_FONT, 14, bold=True)

        return para

    # #### (и fallback) -> подпункт
    para = doc.add_paragraph(style="Heading 3")
    pf = para.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.LEFT
    pf.first_line_indent = Cm(1.25)
    pf.left_indent = Cm(0)
    pf.space_before = Pt(8)
    pf.space_after = Pt(3)
    pf.line_spacing = 1.5
    pf.keep_with_next = True
    run = para.add_run(text)
    set_run_font(run, BODY_FONT, 14, bold=True, italic=True)

    return para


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
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True

    for i, cells in enumerate(rows):
        row = table.add_row()
        tr_pr = row._tr.get_or_add_trPr()
        cant_split = OxmlElement("w:cantSplit")
        tr_pr.append(cant_split)

        if i == 0:
            tbl_header = OxmlElement("w:tblHeader")
            tr_pr.append(tbl_header)

        for j in range(ncols):
            text = cells[j] if j < len(cells) else ""
            cell = row.cells[j]
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            para = cell.paragraphs[0]
            pf = para.paragraph_format
            pf.alignment = (
                WD_ALIGN_PARAGRAPH.CENTER if i == 0 else WD_ALIGN_PARAGRAPH.LEFT
            )
            pf.first_line_indent = Cm(0)
            pf.left_indent = Cm(0)
            pf.line_spacing = 1.0
            pf.space_before = Pt(2)
            pf.space_after = Pt(2)
            add_runs(para, text, base_size=10.5, mono_size=9)

            if i == 0:
                for run in para.runs:
                    run.bold = True
                set_cell_bg(cell, "D9E2F3")

    add_spacer(doc, 6)


def add_code_block(doc, lines):
    for line in lines:
        para = doc.add_paragraph()
        pf = para.paragraph_format
        pf.alignment = WD_ALIGN_PARAGRAPH.LEFT
        pf.first_line_indent = Cm(0)
        pf.left_indent = Cm(0)
        pf.line_spacing = 1.0
        pf.space_before = Pt(0)
        pf.space_after = Pt(0)
        run = para.add_run(line if line else " ")
        set_run_font(run, MONO_FONT, 8.5)

    add_spacer(doc, 6)


def add_image(doc, alt, rel_path, base_dir):
    """Вставляет картинку по центру (ширина 16,5 см, пропорции сохранены)."""
    img_path = (
        (base_dir / rel_path).resolve() if not os.path.isabs(rel_path) else rel_path
    )

    if not os.path.exists(img_path):
        para = doc.add_paragraph()
        para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        add_runs(para, f"[нет файла: {rel_path}]")
        return

    with PILImage.open(img_path) as im:
        w_px, h_px = im.size

    ratio = h_px / max(w_px, 1)
    width_cm = min(CONTENT_WIDTH_CM, MAX_IMAGE_HEIGHT_CM / ratio)
    height_cm = width_cm * ratio

    para = doc.add_paragraph()
    pf = para.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pf.first_line_indent = Cm(0)
    pf.left_indent = Cm(0)
    pf.space_before = Pt(6)
    pf.space_after = Pt(3)
    pf.line_spacing = 1.0
    pf.keep_with_next = True
    para.add_run().add_picture(str(img_path), width=Cm(width_cm), height=Cm(height_cm))

    if alt:
        cap = doc.add_paragraph()
        cpf = cap.paragraph_format
        cpf.alignment = WD_ALIGN_PARAGRAPH.CENTER
        cpf.first_line_indent = Cm(0)
        cpf.left_indent = Cm(0)
        cpf.space_before = Pt(0)
        cpf.space_after = Pt(10)
        cpf.line_spacing = 1.0
        run = cap.add_run(alt)
        set_run_font(run, BODY_FONT, 12)


def add_list_item(doc, marker, text, level=0):
    left_cm = 1.25 + 0.5 * level
    hang_cm = 0.5
    para = doc.add_paragraph()
    pf = para.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    pf.left_indent = Cm(left_cm)
    pf.first_line_indent = Cm(-hang_cm)
    pf.line_spacing = 1.5
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    add_runs(para, f"{marker}{text}", base_size=14)


def add_title_page(doc, title, meta):
    """Титульный лист по мотивам ГОСТ (без привязки к конкретному вузу)."""

    def tp(text="", size=14, bold=False, before=0, after=0, spacing=1.15):
        para = doc.add_paragraph()
        pf = para.paragraph_format
        pf.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pf.first_line_indent = Cm(0)
        pf.left_indent = Cm(0)
        pf.line_spacing = spacing
        pf.space_before = Pt(before)
        pf.space_after = Pt(after)
        run = para.add_run(text)
        set_run_font(run, BODY_FONT, size, bold=bold)

        return para

    parts = [p.strip() for p in meta.strip("*").split("·") if p.strip()]
    discipline = parts[0] if len(parts) > 0 else "Автоматизация машинного обучения"
    task = (
        parts[1]
        if len(parts) > 1
        else "Итоговый проект по автоматизации ML-пайплайна на больших данных"
    )
    author = parts[2] if len(parts) > 2 else "Калинина Виктория"
    date = parts[3] if len(parts) > 3 else "декабрь 2026"

    tp(discipline.upper(), size=16, bold=True, before=42, after=6)
    tp(task, size=15, bold=True, after=12)
    tp("ОТЧЁТ ПО ПРОЕКТУ", size=14, before=72, after=18)
    tp(title.upper(), size=20, bold=True, before=18, after=36)
    tp(f"Выполнила: {author}", size=14, before=120, after=6)
    tp(date.capitalize(), size=14, after=0)
    doc.add_page_break()


def add_page_number_footer(section):
    footer = section.footer
    footer.is_linked_to_previous = False
    para = footer.paragraphs[0]
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    para.paragraph_format.first_line_indent = Cm(0)

    run = para.add_run()
    set_run_font(run, BODY_FONT, 12)
    r = run._r
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = "PAGE"
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    r.append(fld_begin)
    r.append(instr)
    r.append(fld_sep)
    r.append(fld_end)


def setup_document(doc):
    style = doc.styles["Normal"]
    style.font.name = BODY_FONT
    style.font.size = Pt(14)
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.get_or_add_rFonts()

    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rfonts.set(qn(attr), BODY_FONT)

    pf = style.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    pf.line_spacing = 1.5
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.first_line_indent = Cm(1.25)

    for name in ("Heading 1", "Heading 2", "Heading 3"):
        h = doc.styles[name]
        h.font.name = BODY_FONT
        h.font.size = Pt(14)
        h.font.bold = True
        h.font.color.rgb = BLACK
        hrpr = h.element.get_or_add_rPr()
        hrfonts = hrpr.get_or_add_rFonts()

        for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
            hrfonts.set(qn(attr), BODY_FONT)

        h.paragraph_format.keep_with_next = True

    section = doc.sections[0]
    section.page_width = Mm(210)
    section.page_height = Mm(297)
    section.left_margin = Mm(30)
    section.right_margin = Mm(15)
    section.top_margin = Mm(20)
    section.bottom_margin = Mm(20)
    section.header_distance = Mm(12.5)
    section.footer_distance = Mm(12.5)
    section.different_first_page_header_footer = True
    add_page_number_footer(section)


def convert(src, dst):
    with open(src, encoding="utf-8") as f:
        raw = f.read().splitlines()

    base_dir = Path(src).resolve().parent
    doc = Document()
    setup_document(doc)

    n = len(raw)
    i = 0
    title_text = ""
    meta_text = ""

    # Первый H1 и следующая строка с метаданными -> титульный лист
    while i < n and not raw[i].strip():
        i += 1

    m_title = re.match(r"^#\s+(.*)$", raw[i].strip()) if i < n else None

    if m_title:
        title_text = m_title.group(1).strip()
        j = i + 1

        while j < n and not raw[j].strip():
            j += 1

        if j < n and raw[j].strip().startswith("**") and raw[j].strip().endswith("**"):
            meta_text = raw[j].strip()
            i = j + 1

        if title_text:
            add_title_page(doc, title_text, meta_text)

    while i < n:
        line = raw[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        m = re.match(r"^!\[(.*)\]\(([^)]+)\)$", stripped)

        if m:
            add_image(doc, m.group(1), m.group(2), base_dir)
            i += 1
            continue

        if stripped.startswith("```"):
            block = []
            i += 1

            while i < n and not raw[i].strip().startswith("```"):
                block.append(raw[i])
                i += 1

            add_code_block(doc, block)
            i += 1
            continue

        if stripped.startswith("|"):
            block = []

            while i < n and raw[i].strip().startswith("|"):
                block.append(raw[i])
                i += 1

            add_table(doc, parse_table(block))
            continue

        m = re.match(r"^(#{1,4})\s+(.*)$", stripped)

        if m:
            level = len(m.group(1))
            text = re.sub(r"\*\*|`", "", m.group(2)).strip()
            add_heading(doc, text, level)
            i += 1
            continue

        if stripped == "---":
            i += 1
            continue

        if stripped.startswith(">"):
            parts = []

            while i < n and raw[i].strip().startswith(">"):
                t = re.sub(r"^>\s?", "", raw[i].strip())
                if t:
                    parts.append(t)
                i += 1

            if parts:
                add_note_paragraph(doc, " ".join(parts))
            continue

        m_bullet = re.match(r"^(\s*)[-*]\s+(.*)$", raw[i])
        m_number = re.match(r"^(\s*)(\d+)\.\s+(.*)$", raw[i])

        if m_bullet or m_number:
            items = []

            while i < n:
                cur = raw[i]

                if not cur.strip():
                    break

                mb = re.match(r"^(\s*)[-*]\s+(.*)$", cur)
                mn = re.match(r"^(\s*)(\d+)\.\s+(.*)$", cur)

                if mb:
                    indent = len(mb.group(1).replace("\t", "    "))
                    items.append([indent // 2, "-", mb.group(2).strip()])
                    i += 1
                    continue

                if mn:
                    indent = len(mn.group(1).replace("\t", "    "))
                    items.append([indent // 2, f"{mn.group(2)}.", mn.group(3).strip()])
                    i += 1
                    continue

                if items and cur.startswith((" ", "\t")):
                    items[-1][2] += " " + cur.strip()
                    i += 1
                    continue

                break

            for level, marker, text in items:
                if marker == "-":
                    bullet = "•" if level == 0 else "–"
                    add_list_item(doc, f"{bullet} ", text, level=level)
                else:
                    add_list_item(doc, f"{marker} ", text, level=level)
            continue

        # Обычный абзац: склеиваем перенесённые строки в один абзац
        parts = []

        while i < n:
            cur = raw[i]
            s = cur.strip()

            if not s:
                break

            if (
                s.startswith("```")
                or s.startswith("|")
                or s.startswith("![")
                or s.startswith(">")
                or s == "---"
                or re.match(r"^#{1,4}\s", s)
                or re.match(r"^(\s*)([-*]|\d+\.)\s+", cur)
            ):
                break

            parts.append(s)
            i += 1

        if parts:
            add_body_paragraph(doc, " ".join(parts))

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
