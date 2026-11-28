"""Збирання KURSOVA.docx із KURSOVA.md за вимогами оформлення кафедри.

Параметри набору: Times New Roman 14 пт, міжрядковий інтервал 1,5, абзацний
відступ 1,25 см, вирівнювання за шириною, поля 25/15/20/20 мм, суцільна
нумерація сторінок у нижньому колонтитулі, титульний лист без номера.
"""

from __future__ import annotations

import os
import re
import sys

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Mm, Pt, RGBColor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
MD = os.path.join(ROOT, "KURSOVA.md")
OUT = os.path.join(ROOT, "KURSOVA.docx")

FONT = "Times New Roman"
MONO = "Courier New"
SIZE = Pt(14)
TABLE_SIZE = Pt(10)
CODE_SIZE = Pt(9)

#: Ширина рисунка в міліметрах, підібрана так, щоб рисунок не займав
#: усієї сторінки і текст лишався суцільним.
IMG_WIDTH_MM = {
    "fig_1_1_architecture.png": 165,
    "fig_2_1_flowchart.png": 92,
    "fig_3_1_power_profiles.png": 110,
    "fig_3_2_stream_rate.png": 130,
    "fig_3_3_delays.png": 135,
    "fig_3_4_volumes.png": 150,
    "fig_3_5_throughput.png": 128,
    "fig_4_1_spark_windows.png": 126,
    "fig_5_1_dashboard.png": 88,
    "01_diagram.jpg": 120,
    "02_serial_monitor.jpg": 165,
    "03_mosquitto_sub.jpg": 168,
}
INDENT = Cm(1.25)
BLACK = RGBColor(0, 0, 0)


# --------------------------------------------------------------- допоміжні дії

def set_run(run, name=FONT, size=SIZE, bold=False, italic=False):
    run.font.name = name
    run.font.size = size
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = BLACK
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rfonts.set(qn(attr), name)


def add_field(paragraph, instr: str):
    run = paragraph.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr_el = OxmlElement("w:instrText")
    instr_el.set(qn("xml:space"), "preserve")
    instr_el.text = instr
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    placeholder = OxmlElement("w:t")
    placeholder.text = "1"
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    r = run._element
    r.append(fld_begin)
    r.append(instr_el)
    r.append(fld_sep)
    r.append(placeholder)
    r.append(fld_end)
    set_run(run)
    return run


INLINE = re.compile(r"(`[^`]+`|\*\*[^*]+\*\*)")


def add_rich_text(par, text, size=SIZE, bold=False):
    for part in INLINE.split(text):
        if not part:
            continue
        if part.startswith("`") and part.endswith("`"):
            r = par.add_run(part[1:-1])
            set_run(r, name=MONO, size=Pt(size.pt - 2), bold=bold)
        elif part.startswith("**") and part.endswith("**"):
            r = par.add_run(part[2:-2])
            set_run(r, size=size, bold=True)
        else:
            r = par.add_run(part)
            set_run(r, size=size, bold=bold)


def body_par(doc, text="", indent=True, align=WD_ALIGN_PARAGRAPH.JUSTIFY,
             size=SIZE, bold=False, space_after=0):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.line_spacing = 1.5
    pf.first_line_indent = INDENT if indent else Cm(0)
    pf.space_before = Pt(0)
    pf.space_after = Pt(space_after)
    p.alignment = align
    if text:
        add_rich_text(p, text, size=size, bold=bold)
    return p


def heading(doc, text, level):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.line_spacing = 1.5
    pf.space_before = Pt(12 if level == 1 else 10)
    pf.space_after = Pt(6)
    pf.keep_with_next = True
    if level == 1:
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pf.first_line_indent = Cm(0)
    else:
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        pf.first_line_indent = INDENT
    r = p.add_run(text)
    set_run(r, bold=True)
    # рівень для автоматичного змісту
    ppr = p._element.get_or_add_pPr()
    style = OxmlElement("w:outlineLvl")
    style.set(qn("w:val"), str(level - 1))
    ppr.append(style)
    return p


def code_block(doc, lines):
    for line in lines:
        p = doc.add_paragraph()
        pf = p.paragraph_format
        pf.line_spacing = 1.0
        pf.first_line_indent = Cm(0)
        pf.left_indent = Cm(0.5)
        pf.space_before = Pt(0)
        pf.space_after = Pt(0)
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        r = p.add_run(line.rstrip("\n") if line.strip() else "")
        set_run(r, name=MONO, size=CODE_SIZE)


def column_widths(rows, total_mm=170.0, min_mm=12.0):
    """Ширини стовпців, пропорційні довжині найдовшого слова і вмісту."""
    ncols = len(rows[0])
    weights = []
    for j in range(ncols):
        longest_word = 0
        avg = 0
        for r in rows:
            cell = r[j] if j < len(r) else ""
            avg += len(cell)
            for w in cell.split():
                longest_word = max(longest_word, len(w))
        avg = avg / max(len(rows), 1)
        weights.append(max(avg * 0.7, longest_word * 1.15, 7.0))
    scale = total_mm / sum(weights)
    widths = [max(w * scale, min_mm) for w in weights]
    over = sum(widths) - total_mm
    if over > 0:
        spare = [w - min_mm for w in widths]
        pool = sum(spare) or 1.0
        widths = [w - over * (sp / pool) for w, sp in zip(widths, spare)]
    return widths


def add_table(doc, rows):
    header, body = rows[0], rows[1:]
    ncols = len(header)
    widths = column_widths(rows)
    t = doc.add_table(rows=len(rows), cols=ncols)
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    for i, row in enumerate(rows):
        for j in range(ncols):
            cell = t.cell(i, j)
            cell.width = Mm(widths[j])
            cell.text = ""
            p = cell.paragraphs[0]
            p.alignment = (WD_ALIGN_PARAGRAPH.CENTER if i == 0
                           else WD_ALIGN_PARAGRAPH.LEFT)
            pf = p.paragraph_format
            pf.line_spacing = 1.0
            pf.first_line_indent = Cm(0)
            pf.space_before = Pt(0)
            pf.space_after = Pt(0)
            add_rich_text(p, row[j] if j < len(row) else "",
                          size=TABLE_SIZE, bold=(i == 0))
    for j, wmm in enumerate(widths):
        t.columns[j].width = Mm(wmm)
    body_par(doc, "", indent=False, space_after=0)
    return t


def add_image(doc, path, max_w_mm=None, max_h_mm=200):
    from PIL import Image
    full = path if os.path.isabs(path) else os.path.join(ROOT, path)
    with Image.open(full) as im:
        w, h = im.size
    if max_w_mm is None:
        max_w_mm = IMG_WIDTH_MM.get(os.path.basename(full), 165)
    width_mm = max_w_mm
    height_mm = width_mm * h / w
    if height_mm > max_h_mm:
        height_mm = max_h_mm
        width_mm = height_mm * w / h
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Cm(0)
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.line_spacing = 1.0
    p.add_run().add_picture(full, width=Mm(width_mm))


def caption(doc, text, before=0, after=8):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.line_spacing = 1.0
    pf.first_line_indent = Cm(0)
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    pf.keep_with_next = True
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    add_rich_text(p, text, size=Pt(13))
    return p


def table_caption(doc, text):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.line_spacing = 1.0
    pf.first_line_indent = Cm(0)
    pf.space_before = Pt(8)
    pf.space_after = Pt(3)
    pf.keep_with_next = True
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    add_rich_text(p, text, size=Pt(13))
    return p


def page_break(doc):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(0)
    p.add_run().add_break(WD_BREAK.PAGE)


# ------------------------------------------------------------------- документ

def setup_document() -> Document:
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = FONT
    st.font.size = SIZE
    st.font.color.rgb = BLACK
    rpr = st.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rfonts.set(qn(attr), FONT)
    pf = st.paragraph_format
    pf.line_spacing = 1.5
    pf.first_line_indent = INDENT
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

    s = doc.sections[0]
    s.left_margin = Mm(25)
    s.right_margin = Mm(15)
    s.top_margin = Mm(20)
    s.bottom_margin = Mm(20)
    s.different_first_page_header_footer = True

    footer_p = s.footer.paragraphs[0]
    footer_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    footer_p.paragraph_format.first_line_indent = Cm(0)
    add_field(footer_p, " PAGE ")
    return doc


def title_page(doc, lines):
    for raw in lines:
        txt = raw.strip()
        p = doc.add_paragraph()
        pf = p.paragraph_format
        pf.line_spacing = 1.5
        pf.first_line_indent = Cm(0)
        pf.space_after = Pt(0)
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        if txt:
            bold = txt.startswith("КУРСОВА") or txt.startswith("НАЦІОНАЛЬНИЙ") \
                or txt.startswith("«КИЇВСЬКИЙ")
            r = p.add_run(txt)
            set_run(r, bold=bold)


def toc_field(doc):
    p = doc.add_paragraph()
    p.paragraph_format.first_line_indent = Cm(0)
    p.paragraph_format.line_spacing = 1.5
    add_field(p, ' TOC \\o "1-3" \\h \\z \\u ')


def read_sources():
    path = os.path.join(ROOT, "dzherela.md")
    items, cur = [], None
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if re.match(r"^\d+\.\s", line):
                if cur:
                    items.append(" ".join(cur))
                cur = [line.strip()]
            elif cur is not None and line.strip():
                cur.append(line.strip())
            elif cur is not None and not line.strip():
                items.append(" ".join(cur))
                cur = None
    if cur:
        items.append(" ".join(cur))
    return items


def parse_table(lines):
    rows = []
    for ln in lines:
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if all(set(c) <= set("-: ") and c for c in cells):
            continue
        rows.append(cells)
    return rows


def build(out_path=None):
    global OUT
    if out_path:
        OUT = out_path
    with open(MD, encoding="utf-8") as fh:
        text = fh.read()
    lines = text.split("\n")
    doc = setup_document()

    i = 0
    n = len(lines)
    in_abbrev = False
    pending_break = [False]

    def apply_break(par):
        if pending_break[0]:
            par.paragraph_format.page_break_before = True
            pending_break[0] = False
        return par
    while i < n:
        line = lines[i]
        s = line.strip()

        if s == "<<TITLE>>":
            j = i + 1
            block = []
            while lines[j].strip() != "<<ENDTITLE>>":
                block.append(lines[j])
                j += 1
            title_page(doc, block)
            i = j + 1
            continue

        if s == "<<PAGEBREAK>>":
            pending_break[0] = True
            i += 1
            continue

        if s == "<<TOC>>":
            toc_field(doc)
            i += 1
            continue

        if s == "<<INCLUDE_SOURCES>>":
            for item in read_sources():
                p = body_par(doc, "", indent=False)
                p.paragraph_format.left_indent = Cm(0.75)
                p.paragraph_format.first_line_indent = Cm(-0.75)
                add_rich_text(p, item)
            i += 1
            continue

        if s == "<<INCLUDE_SAMPLE>>":
            with open(os.path.join(ROOT, "out", "L1.ndjson"), encoding="utf-8") as fh:
                sample = [next(fh).rstrip("\n") for _ in range(10)]
            code_block(doc, sample)
            i += 1
            continue

        if s == "<<INCLUDE_SPARK_RESULT>>":
            import json
            with open(os.path.join(ROOT, "out", "spark_out", "result.json"),
                      encoding="utf-8") as fh:
                res = json.load(fh)
            short = {k: res[k] for k in ("spark_version", "input_rows",
                                         "stream_seconds", "windows_written")}
            short["by_appliance"] = res["by_appliance"]
            short["sample_windows"] = res["sample_windows"][:3]
            code_block(doc, json.dumps(short, ensure_ascii=False,
                                       indent=2).split("\n"))
            i += 1
            continue

        m = re.match(r"^<<INCLUDE:([^:]+):(\w+)>>$", s)
        if m:
            path = os.path.join(ROOT, m.group(1))
            with open(path, encoding="utf-8") as fh:
                code_block(doc, fh.read().split("\n"))
            i += 1
            continue

        if s.startswith("```"):
            j = i + 1
            block = []
            while j < n and not lines[j].strip().startswith("```"):
                block.append(lines[j])
                j += 1
            code_block(doc, block)
            i = j + 1
            continue

        m = re.match(r"^!\[\]\(([^)]+)\)$", s)
        if m:
            add_image(doc, m.group(1))
            i += 1
            continue

        if s.startswith("#"):
            level = len(s) - len(s.lstrip("#"))
            title_text = s.lstrip("#").strip()
            if level == 1:
                in_abbrev = title_text.startswith("ПЕРЕЛІК УМОВНИХ")
            apply_break(heading(doc, title_text, level))
            i += 1
            continue

        if s.startswith("Таблиця "):
            # підпис таблиці, далі йде сама таблиця
            j = i + 1
            while j < n and not lines[j].strip():
                j += 1
            table_caption(doc, s)
            if j < n and lines[j].strip().startswith("|"):
                k = j
                tbl = []
                while k < n and lines[k].strip().startswith("|"):
                    tbl.append(lines[k])
                    k += 1
                add_table(doc, parse_table(tbl))
                i = k
                continue
            i = j
            continue

        if s.startswith("Рисунок "):
            caption(doc, s)
            i += 1
            continue

        if s.startswith("|"):
            k = i
            tbl = []
            while k < n and lines[k].strip().startswith("|"):
                tbl.append(lines[k])
                k += 1
            add_table(doc, parse_table(tbl))
            i = k
            continue

        if not s:
            i += 1
            continue

        # абзац або елемент списку: рядки до порожнього
        block = []
        while i < n and lines[i].strip() and not lines[i].strip().startswith(("#", "|", "```", "<<", "![")) \
                and not lines[i].strip().startswith(("Таблиця ", "Рисунок ")):
            block.append(lines[i].strip())
            i += 1
        par_text = " ".join(block)
        if re.match(r"^(\d+[).]|[-*])\s", par_text):
            p = body_par(doc, "", indent=False)
            p.paragraph_format.left_indent = Cm(1.25)
            p.paragraph_format.first_line_indent = Cm(-0.5)
            add_rich_text(p, par_text)
        elif in_abbrev:
            p = apply_break(body_par(doc, "", indent=False,
                         align=WD_ALIGN_PARAGRAPH.LEFT, space_after=2))
            p.paragraph_format.line_spacing = 1.0
            add_rich_text(p, par_text)
        else:
            apply_break(body_par(doc, par_text))

    doc.save(OUT)
    return OUT


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(sys.argv) > 1:
        OUT = os.path.abspath(sys.argv[1])
    print("записано", build())
