"""Перевірка, що зібраний KURSOVA.docx відповідає заявленим параметрам набору.

Перевіряються: шрифт і кегль основного тексту, міжрядковий інтервал, абзацний
відступ, вирівнювання, поля сторінки, колір тексту, наявність нумерації
сторінок, нумерація рисунків і таблиць та посилання на них у тексті.
"""

from __future__ import annotations

import os
import re
import sys
from collections import Counter

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Mm, Pt

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DOCX = os.path.join(ROOT, "KURSOVA.docx")
MD = os.path.join(ROOT, "KURSOVA.md")

OK, FAIL = "ГАРАЗД", "НЕ ВІДПОВІДАЄ"
problems = []


def check(name, got, want, ok=None):
    good = ok if ok is not None else (got == want)
    print(f"  {name}: {got} (потрібно {want}) {OK if good else FAIL}")
    if not good:
        problems.append(name)


def main():
    doc = Document(DOCX)
    st = doc.styles["Normal"]
    print("Параметри стилю основного тексту")
    check("шрифт", st.font.name, "Times New Roman")
    check("кегль", f"{st.font.size.pt:.0f} пт", "14 пт")
    pf = st.paragraph_format
    check("міжрядковий інтервал", pf.line_spacing, 1.5)
    check("абзацний відступ", f"{pf.first_line_indent.cm:.2f} см", "1,25 см",
          abs(pf.first_line_indent.cm - 1.25) < 0.02)
    check("вирівнювання", str(pf.alignment).split()[0], "JUSTIFY",
          pf.alignment == WD_ALIGN_PARAGRAPH.JUSTIFY)
    check("колір тексту", str(st.font.color.rgb), "000000")

    s = doc.sections[0]
    print("Поля сторінки")
    for name, got, want in (("ліве", s.left_margin.mm, 25), ("праве", s.right_margin.mm, 15),
                            ("верхнє", s.top_margin.mm, 20), ("нижнє", s.bottom_margin.mm, 20)):
        check(f"{name} поле", f"{got:.0f} мм", f"{want} мм", abs(got - want) < 0.6)

    footer_xml = s.footer.paragraphs[0]._p.xml
    check("нумерація сторінок у колонтитулі", "PAGE" in footer_xml, True)
    check("титул без номера", s.different_first_page_header_footer, True)

    print("Текст документа")
    body = [p for p in doc.paragraphs]
    wrong_font = Counter()
    for p in body:
        for r in p.runs:
            nm = r.font.name
            if nm not in (None, "Times New Roman", "Courier New"):
                wrong_font[nm] += 1
    check("сторонні шрифти в тексті", dict(wrong_font) or "немає", "немає",
          not wrong_font)

    colored = sum(1 for p in body for r in p.runs
                  if r.font.color is not None and r.font.color.rgb is not None
                  and str(r.font.color.rgb) != "000000")
    check("непочорні символи", colored, 0)

    md = open(MD, encoding="utf-8").read()
    figs = re.findall(r"^Рисунок (\d+\.\d+) – ", md, re.M)
    tabs = re.findall(r"^Таблиця (\d+\.\d+) – ", md, re.M)
    print("Нумерація рисунків і таблиць")
    check("рисунків", len(figs), len(set(figs)), len(figs) == len(set(figs)))
    check("таблиць", len(tabs), len(set(tabs)), len(tabs) == len(set(tabs)))
    for num in figs:
        refs = len(re.findall(r"рисун\w* " + re.escape(num), md, re.I))
        if refs == 0:
            problems.append(f"немає посилання на рисунок {num}")
            print(f"  посилання на рисунок {num}: немає {FAIL}")
    for num in tabs:
        refs = len(re.findall(r"таблиц\w* " + re.escape(num), md, re.I))
        if refs == 0:
            problems.append(f"немає посилання на таблицю {num}")
            print(f"  посилання на таблицю {num}: немає {FAIL}")
    if not problems:
        print(f"  посилання на всі рисунки й таблиці в тексті: {OK}")

    print("Стиль тексту")
    checks = [("горизонтальні роздільники", len(re.findall(r"^---$", md, re.M))),
              ("довге тире", md.count("\u2014")),
              ("емодзі", len(re.findall(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", md)))]
    for name, cnt in checks:
        check(name, cnt, 0)
    fillers = ["ключове спостереження", "це і є головний висновок", "добре видно",
               "значно", "суттєво", "однозначний", "варто зазначити",
               "слід підкреслити"]
    low = md.lower()
    found = {w: len(re.findall(r"(?<![а-яїієґa-z])" + re.escape(w) +
                               r"(?![а-яїієґa-z])", low)) for w in fillers}
    found = {w: c for w, c in found.items() if c}
    check("слова-наповнювачі", found or "немає", "немає", not found)

    print("Перелік скорочень")
    head = md[:md.index("# ЗМІСТ")]
    listed = set(re.findall(r"^([A-Za-z][A-Za-z0-9]{1,9})\s+\(", head, re.M))
    listed.add("ПР")
    prose = md[md.index("# ВСТУП"):]
    prose = re.sub(r"```.*?```", " ", prose, flags=re.S)       # блоки коду
    prose = re.sub(r"`[^`]*`", " ", prose)                      # вбудований код
    prose = re.sub(r"<<[^>]*>>", " ", prose)                    # директиви збирача
    prose = re.sub(r"\]\([^)]*\)", " ", prose)                 # шляхи до рисунків
    prose = re.sub(r"^#+ .*$", " ", prose, flags=re.M)          # заголовки
    prose = re.sub(r"[A-Za-z]+_[A-Za-z_]+", " ", prose)         # імена констант
    used = set(re.findall(r"(?<![A-Za-z0-9/.\-])([A-Z]{2,6})(?![A-Za-z0-9\-])",
                          prose))
    # назви стандартів, організацій, виробів і мов не є скороченнями тексту
    ignore = {"IEC", "EN", "AWS", "SQL", "XML", "URL", "DOI", "UK", "DALE",
              "JSON", "OLAP", "NILM", "RSSI", "QoS"}
    missing = sorted(used - listed - ignore)
    check("скорочення в тексті без розшифровки", missing or "немає", "немає",
          not missing)
    extra = sorted(w for w in listed
                   if w not in ("ПР",) and not re.search(
                       r"(?<![A-Za-z0-9])" + re.escape(w) + r"(?![A-Za-z0-9])",
                       prose))
    check("зайві позиції в переліку скорочень", extra or "немає", "немає",
          not extra)

    print()
    if problems:
        print("НЕ ВИКОНАНО:", "; ".join(problems))
        return 1
    print("Усі перевірені параметри відповідають заявленим.")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
