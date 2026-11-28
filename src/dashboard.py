"""Макет дашборда зі згенерованих даних.

Це макет компонування, а не знімок екрана Grafana: усі панелі побудовані
matplotlib-ом із файлів у теці out, тому числа на них справжні.
"""

from __future__ import annotations

import json
import os
import sys
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np

from plots import C, OUT, IMG, WIDTH_IN, comma, APPL_UA, read_ndjson

APPL_ORDER = ["fridge", "kettle", "washer", "tv", "pc"]


def main():
    d = read_ndjson(os.path.join(OUT, "L1def.ndjson"),
                    ["device_id", "appliance_id", "ts", "power", "energy",
                     "state", "alerts"])
    ts = np.array(d["ts"], dtype=np.int64)
    t0 = ts.min()
    hours = (ts - t0) / 3_600_000.0
    power = np.array(d["power"], dtype=float)
    app = np.array(d["appliance_id"])
    dev = np.array(d["device_id"])
    alerts = np.array(d["alerts"], dtype=int)
    energy = np.array(d["energy"], dtype=float)

    # агрегати
    hour_idx = np.clip(hours.astype(int), 0, 23)
    total_kwh = sum(energy[dev == x].max() for x in np.unique(dev)) / 1000.0
    n_alerts = int((alerts > 0).sum())
    mean_p = float(power.mean()) * len(np.unique(dev))

    heat = np.zeros((len(APPL_ORDER), 24))
    for i, a in enumerate(APPL_ORDER):
        m = app == a
        for h in range(24):
            sel = m & (hour_idx == h)
            heat[i, h] = power[sel].mean() if sel.any() else 0.0

    by_app = [(a, energy[app == a].max() if (app == a).any() else 0.0)
              for a in APPL_ORDER]
    by_app.sort(key=lambda x: -x[1])

    fig = plt.figure(figsize=(WIDTH_IN, 7.3), constrained_layout=True)
    gs = fig.add_gridspec(4, 4, height_ratios=[0.55, 1.25, 1.1, 1.15])

    tiles = [("Потужність помешкання, середня", f"{mean_p:,.0f} Вт".replace(",", "\u202f")),
             ("Спожито за добу", f"{total_kwh:.2f} кВт·год".replace(".", ",")),
             ("Вузлів на зв'язку", f"{len(np.unique(dev))} з 5"),
             ("Подій з алертом", f"{n_alerts}")]
    axt = fig.add_subplot(gs[0, :])
    axt.set_xlim(0, 4); axt.set_ylim(0, 1)
    axt.axis("off")
    for k, (title, val) in enumerate(tiles):
        axt.add_patch(plt.Rectangle((k + 0.03, 0.06), 0.94, 0.88,
                                    facecolor="#F3F5F7", edgecolor="#C9CFD6",
                                    linewidth=0.7))
        axt.text(k + 0.5, 0.70, title, ha="center", va="center", fontsize=7.0,
                 color="#4A5057")
        axt.text(k + 0.5, 0.34, val, ha="center", va="center", fontsize=11)

    ax1 = fig.add_subplot(gs[1, :])
    for k, a in enumerate(["fridge", "washer"]):
        m = app == a
        o = np.argsort(hours[m])
        ax1.plot(hours[m][o], power[m][o], color=C[k], linewidth=0.7,
                 label=APPL_UA[a])
    shown = (app == "fridge") | (app == "washer")
    am = (alerts > 0) & shown
    ax1.plot(hours[am], power[am], linestyle="none", marker="v", markersize=4,
             color=C[1], markerfacecolor="none",
             label="подія з алертом на цих двох вузлах")
    ax1.set_xlim(0, 24)
    ax1.set_xticks(range(0, 25, 2))
    ax1.set_ylabel("потужність, Вт")
    ax1.set_xlabel("час доби, год")
    ax1.set_title("Потужність у часі з позначенням алертів", fontsize=9, loc="left")
    ax1.legend(loc="upper left", ncols=3)
    ax1.yaxis.set_major_formatter(mticker.FuncFormatter(comma))

    ax2 = fig.add_subplot(gs[2, :2])
    hp = np.array([power[hour_idx == h].mean() * 5 for h in range(24)])
    ax2.bar(range(24), hp, color=C[2], width=0.74)
    ax2.set_xticks(range(0, 24, 3))
    ax2.set_xlabel("година доби")
    ax2.set_ylabel("середня\nпотужність, Вт")
    ax2.set_title("Добовий профіль помешкання", fontsize=9, loc="left")
    ax2.grid(axis="x", visible=False)
    ax2.yaxis.set_major_formatter(mticker.FuncFormatter(comma))

    ax3 = fig.add_subplot(gs[2, 2:])
    names = [APPL_UA[a] for a, _ in by_app]
    vals = [v / 1000.0 for _, v in by_app]
    y = np.arange(len(names))
    ax3.barh(y, vals, color=C[0], height=0.6)
    ax3.set_yticks(y, names)
    ax3.invert_yaxis()
    ax3.set_xlabel("спожито за добу, кВт·год")
    ax3.set_title("Розподіл споживання за приладами", fontsize=9, loc="left")
    ax3.grid(axis="y", visible=False)
    for yi, v in zip(y, vals):
        ax3.text(v + max(vals) * 0.02, yi, f"{v:.2f}".replace(".", ","),
                 va="center", fontsize=7.5)
    ax3.set_xlim(0, max(vals) * 1.25)

    ax4 = fig.add_subplot(gs[3, :])
    im = ax4.imshow(heat, aspect="auto", cmap="YlGnBu", origin="lower")
    ax4.set_yticks(range(len(APPL_ORDER)), [APPL_UA[a] for a in APPL_ORDER])
    ax4.set_xticks(range(0, 24, 2), [str(h) for h in range(0, 24, 2)])
    ax4.set_xlabel("година доби")
    ax4.set_title("Теплова карта: середня потужність приладу за годинами, Вт",
                  fontsize=9, loc="left")
    ax4.grid(False)
    cb = fig.colorbar(im, ax=ax4, pad=0.01, fraction=0.035)
    cb.ax.tick_params(labelsize=7)
    cb.ax.yaxis.set_major_formatter(mticker.FuncFormatter(comma))

    out = os.path.join(IMG, "fig_5_1_dashboard.png")
    fig.savefig(out)
    plt.close(fig)

    rep = {"figure": out, "total_kwh": round(total_kwh, 3),
           "alert_events": n_alerts, "mean_total_power_w": round(mean_p, 1),
           "by_appliance_kwh": {a: round(v / 1000.0, 3) for a, v in by_app}}
    with open(os.path.join(OUT, "dashboard.json"), "w", encoding="utf-8") as fh:
        json.dump(rep, fh, ensure_ascii=False, indent=2)
    print(json.dumps(rep, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
