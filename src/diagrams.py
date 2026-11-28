"""Схеми роботи: архітектура системи та блок-схема алгоритму вузла."""

from __future__ import annotations

import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Polygon

from plots import IMG, WIDTH_IN

INK = "#1A1A1A"
LINE = "#5A6069"
FILL = "#F3F5F7"
ACCENT = "#0072B2"

plt.rcParams.update({"font.family": "serif",
                     "font.serif": ["Times New Roman", "DejaVu Serif"],
                     "font.size": 8.5, "figure.dpi": 200, "savefig.dpi": 200,
                     "savefig.bbox": "tight"})


def box(ax, x, y, w, h, text, fill=FILL, edge=LINE, fontsize=8.2, bold=False):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.012,rounding_size=0.02",
                                facecolor=fill, edgecolor=edge, linewidth=0.9))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fontsize,
            color=INK, weight="bold" if bold else "normal", linespacing=1.35)


def diamond(ax, cx, cy, w, h, text, fontsize=8.0):
    ax.add_patch(Polygon([(cx, cy + h / 2), (cx + w / 2, cy),
                          (cx, cy - h / 2), (cx - w / 2, cy)],
                         closed=True, facecolor="#FFF6E8", edgecolor=LINE,
                         linewidth=0.9))
    ax.text(cx, cy, text, ha="center", va="center", fontsize=fontsize, color=INK,
            linespacing=1.3)


def arrow(ax, p1, p2, text=None, rad=0.0, dx=0.0, dy=0.0, fontsize=7.6):
    ax.add_patch(FancyArrowPatch(p1, p2, arrowstyle="-|>", mutation_scale=9,
                                 color=LINE, linewidth=0.9,
                                 connectionstyle=f"arc3,rad={rad}"))
    if text:
        ax.text((p1[0] + p2[0]) / 2 + dx, (p1[1] + p2[1]) / 2 + dy, text,
                ha="center", va="center", fontsize=fontsize, color=INK,
                bbox=dict(facecolor="white", edgecolor="none", pad=0.8))


def architecture():
    fig, ax = plt.subplots(figsize=(WIDTH_IN, 2.35))
    ax.set_xlim(0, 11.2)
    ax.set_ylim(0, 2.85)
    ax.axis("off")
    y, h, w = 1.25, 1.0, 1.55
    xs = [0.05, 2.05, 4.05, 6.05]
    texts = ["Побутовий\nприлад\n(розетка 230 В)",
             "Датчики\nPZEM-004T,\nSCT-013",
             "Вузол ESP32\nADC 10 Гц,\nNDJSON / 10 с",
             "Шлюз\nMosquitto,\nбуфер"]
    for x, t in zip(xs, texts):
        box(ax, x, y, w, h, t)
    box(ax, 7.95, 1.85, 1.55, 0.72, "Kafka\nenergy.raw")
    box(ax, 7.95, 0.95, 1.55, 0.72, "Сирий рівень\nNDJSON")
    box(ax, 9.7, 1.85, 1.45, 0.72, "Spark,\nвікна")
    box(ax, 9.7, 0.95, 1.45, 0.72, "Parquet,\nInfluxDB")
    box(ax, 4.05, 0.08, 4.0, 0.62, "Візуалізація: Grafana, дашборд",
        fill="#EAF2F8")

    for x in xs[:-1]:
        arrow(ax, (x + w, y + h / 2), (x + w + 0.45, y + h / 2))
    ax.text(5.82, 2.52, "MQTT", ha="center", fontsize=7.6, color=INK)
    arrow(ax, (7.6, y + h / 2 + 0.2), (7.95, 2.21))
    arrow(ax, (7.6, y + h / 2 - 0.2), (7.95, 1.31))
    arrow(ax, (9.5, 2.21), (9.7, 2.21))
    arrow(ax, (9.5, 1.31), (9.7, 1.31))
    arrow(ax, (10.4, 0.95), (8.05, 0.39), rad=0.1)
    out = os.path.join(IMG, "fig_1_1_architecture.png")
    fig.savefig(out)
    plt.close(fig)
    return out

def flowchart():
    fig, ax = plt.subplots(figsize=(WIDTH_IN * 0.78, 6.6))
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 25)
    ax.axis("off")
    cx = 4.3
    w, h = 5.6, 1.5

    steps = [
        ("Початок: ініціалізація ADC,\nWi-Fi, синхронізація часу (NTP)", 23.2),
        ("Зчитування каналів V та I,\nнакопичення сум квадратів", 20.6),
    ]
    for text, y in steps:
        box(ax, cx - w / 2, y - h / 2, w, h, text)

    diamond(ax, cx, 18.0, 6.6, 2.9, "минуло 10 с\nвід попередньої\nпублікації?")
    box(ax, cx - w / 2, 15.0 - h / 2, w, h,
        "V = sqrt(sum V^2 / N), I = sqrt(sum I^2 / N),\n"
        "P = V * I * PF,  E += P * dt / 3600")
    box(ax, cx - w / 2, 12.4 - h / 2, w, h,
        "Класифікація стану приладу\n(off, standby, active, peak)")
    box(ax, cx - w / 2, 9.8 - h / 2, w, h,
        "Перевірка порогів, формування\nбітової маски alerts")
    box(ax, cx - w / 2, 7.2 - h / 2, w, h,
        "Формування запису NDJSON:\n14 полів схеми 3.1, seq += 1")
    diamond(ax, cx, 4.4, 6.6, 2.4, "публікація MQTT\nQoS 1 успішна?")
    box(ax, cx - w / 2, 1.4 - h / 2, w, h,
        "Запис у кільцевий буфер,\nповтор після відновлення зв'язку",
        fill="#FDF0E6")

    arrow(ax, (cx, 23.2 - h / 2), (cx, 20.6 + h / 2))
    arrow(ax, (cx, 20.6 - h / 2), (cx, 19.45))
    arrow(ax, (cx, 16.55), (cx, 15.0 + h / 2), "так", dx=0.5)
    arrow(ax, (cx, 15.0 - h / 2), (cx, 12.4 + h / 2))
    arrow(ax, (cx, 12.4 - h / 2), (cx, 9.8 + h / 2))
    arrow(ax, (cx, 9.8 - h / 2), (cx, 7.2 + h / 2))
    arrow(ax, (cx, 7.2 - h / 2), (cx, 5.6))
    arrow(ax, (cx, 3.2), (cx, 1.4 + h / 2), "ні", dx=0.4)

    # гілка "ні" від умови часу: повернення до вибірки
    ax.add_patch(FancyArrowPatch((cx + 3.3, 18.0), (9.4, 18.0), arrowstyle="-",
                                 color=LINE, linewidth=0.9))
    ax.add_patch(FancyArrowPatch((9.4, 18.0), (9.4, 20.6), arrowstyle="-",
                                 color=LINE, linewidth=0.9))
    ax.add_patch(FancyArrowPatch((9.4, 20.6), (cx + w / 2, 20.6), arrowstyle="-|>",
                                 mutation_scale=9, color=LINE, linewidth=0.9))
    ax.text(9.0, 18.45, "ні", fontsize=7.6, ha="center", color=INK)

    # гілка "так" від умови публікації: повернення до вибірки
    ax.add_patch(FancyArrowPatch((cx - 3.3, 4.4), (0.5, 4.4), arrowstyle="-",
                                 color=LINE, linewidth=0.9))
    ax.add_patch(FancyArrowPatch((0.5, 1.4), (0.5, 21.4), arrowstyle="-",
                                 color=LINE, linewidth=0.9))
    ax.add_patch(FancyArrowPatch((0.5, 21.4), (cx - w / 2, 21.0), arrowstyle="-|>",
                                 mutation_scale=9, color=LINE, linewidth=0.9))
    ax.text(0.95, 4.85, "так", fontsize=7.6, ha="center", color=INK)
    ax.add_patch(FancyArrowPatch((cx - w / 2, 1.4), (0.5, 1.4),
                                 arrowstyle="-", color=LINE, linewidth=0.9))

    out = os.path.join(IMG, "fig_2_1_flowchart.png")
    fig.savefig(out)
    plt.close(fig)
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(architecture())
    print(flowchart())
