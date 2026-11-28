"""Побудова рисунків роботи з реально згенерованих файлів.

Усі рисунки будуються з даних у теці out, нічого не домальовується вручну.
Палітра: набір Окабе та Іто, придатний для читачів із порушеннями колірного
зору; додатково серії відрізняються типом лінії або рознесені на окремі
панелі, тому ознака кольору не є єдиною. Ширина рисунків відповідає
текстовому полю 170 мм.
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
from matplotlib.patches import Patch

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.abspath(os.path.join(HERE, "..", "out"))
IMG = os.path.abspath(os.path.join(HERE, "..", "img"))
os.makedirs(IMG, exist_ok=True)

C = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00"]
GRID = "#D9D9D9"
INK = "#1A1A1A"
LS = ["-", "--", "-.", ":", (0, (3, 1, 1, 1))]
WIDTH_IN = 6.69

plt.rcParams.update({
    "font.family": "serif",
    "font.serif": ["Times New Roman", "DejaVu Serif"],
    "font.size": 9,
    "axes.titlesize": 10,
    "axes.labelsize": 9,
    "axes.edgecolor": "#808080",
    "axes.linewidth": 0.8,
    "axes.grid": True,
    "grid.color": GRID,
    "grid.linewidth": 0.6,
    "legend.frameon": False,
    "legend.fontsize": 8,
    "xtick.color": INK, "ytick.color": INK, "text.color": INK,
    "axes.labelcolor": INK,
    "figure.dpi": 200, "savefig.dpi": 200, "savefig.bbox": "tight",
})

APPL_UA = {"fridge": "холодильник", "kettle": "електрочайник",
           "washer": "пральна машина", "tv": "телевізор",
           "pc": "комп'ютер", "standby": "режим очікування"}

YL_WIN = "середня потужність\nу вікні 1 хв, Вт"
YL_NODE = "середня потужність\nодного вузла, Вт"


def comma(x, _pos=None):
    s = f"{x:,.0f}".replace(",", "\u202f") if abs(x) >= 1000 else f"{x:g}"
    return s.replace(".", ",")


def read_ndjson(path, fields=None, limit=None):
    rows = defaultdict(list)
    with open(path, encoding="utf-8") as fh:
        for i, line in enumerate(fh):
            if limit and i >= limit:
                break
            ev = json.loads(line)
            for k in (fields or ev.keys()):
                rows[k].append(ev.get(k))
    return rows


def fig_power_profiles():
    """Потужність п'яти приладів протягом модельної доби."""
    d = read_ndjson(os.path.join(OUT, "L1.ndjson"),
                    ["device_id", "appliance_id", "ts", "power"])
    ts = np.array(d["ts"], dtype=np.int64)
    hours = (ts - ts.min()) / 3_600_000.0
    power = np.array(d["power"], dtype=float)
    dev = np.array(d["device_id"])
    app = np.array(d["appliance_id"])
    order = sorted(set(zip(dev.tolist(), app.tolist())),
                   key=lambda x: list(APPL_UA).index(x[1]))

    fig, axes = plt.subplots(len(order), 1, figsize=(WIDTH_IN, 1.30 * len(order)),
                             sharex=True)
    for k, ((dv, ap), ax) in enumerate(zip(order, axes)):
        m = dev == dv
        h, p = hours[m], power[m]
        o = np.argsort(h)
        ax.plot(h[o], p[o], color=C[k % len(C)], linewidth=0.8)
        ax.fill_between(h[o], 0, p[o], color=C[k % len(C)], alpha=0.14, linewidth=0)
        ax.set_ylabel("Вт")
        ax.set_xlim(0, 24)
        ax.yaxis.set_major_formatter(mticker.FuncFormatter(comma))
        ax.text(0.006, 0.90, f"{APPL_UA[ap]} ({dv})", transform=ax.transAxes,
                va="top", ha="left", fontsize=8.5,
                bbox=dict(facecolor="white", edgecolor="none", pad=1.4, alpha=0.85))
        ax.grid(axis="x", alpha=0.6)
    axes[-1].set_xlabel("час модельної доби, год")
    axes[-1].set_xticks(range(0, 25, 2))
    out = os.path.join(IMG, "fig_3_1_power_profiles.png")
    fig.savefig(out)
    plt.close(fig)
    return out


def fig_stream_rate():
    """Інтенсивність потоку подій за добу, парк 500 вузлів."""
    ts = []
    with open(os.path.join(OUT, "L2day_adaptive.ndjson"), encoding="utf-8") as fh:
        for line in fh:
            i = line.find('"ts":')
            j = line.find(",", i)
            ts.append(int(line[i + 5:j]))
    ts = np.array(ts, dtype=np.int64)
    minutes = ((ts - ts.min()) // 60000).astype(np.int64)
    counts = np.bincount(minutes, minlength=1440)[:1440]
    hours = np.arange(1440) / 60.0
    rate = counts / 60.0
    fixed = 500 / 10.0

    fig, ax = plt.subplots(figsize=(WIDTH_IN, 2.9))
    ax.plot(hours, rate, color=C[0], linewidth=0.9)
    ax.axhline(fixed, color=C[1], linewidth=1.4, linestyle="--")
    ax.annotate("стала періодика 10 с, 50 подій/с (розрахунок)",
                xy=(0.6, fixed), xytext=(0.6, fixed + 2.4), color=C[1], fontsize=8)
    ax.annotate("адаптивна періодика, вимiряно", xy=(12.0, rate[720]),
                xytext=(10.5, max(rate) * 0.46), color=C[0], fontsize=8,
                arrowprops=dict(arrowstyle="-", color=C[0], linewidth=0.7))
    ax.set_xlabel("час модельної доби, год")
    ax.set_ylabel("події/с")
    ax.set_xlim(0, 24)
    ax.set_ylim(0, max(max(rate) * 1.18, fixed * 1.22))
    ax.set_xticks(range(0, 25, 2))
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(comma))
    out = os.path.join(IMG, "fig_3_2_stream_rate.png")
    fig.savefig(out)
    plt.close(fig)
    return out, {"peak_eps": float(rate.max()), "min_eps": float(rate.min()),
                 "mean_eps": float(rate.mean()),
                 "peak_hour": float(hours[rate.argmax()]), "fixed_eps": fixed}


def fig_delays():
    """Розподіл затримок доставки подій."""
    v = np.loadtxt(os.path.join(OUT, "L1def_delays.csv"), skiprows=1)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(WIDTH_IN, 2.7))
    ax1.hist(v[v < 2000], bins=60, color=C[0], edgecolor="white", linewidth=0.3)
    ax1.set_yscale("log")
    ax1.set_xlabel("затримка доставки, мс")
    ax1.set_ylabel("кількість подій")
    ax1.set_title("а) затримки до 2 с", fontsize=9)
    ax2.hist(v / 1000.0, bins=60, color=C[1], edgecolor="white", linewidth=0.3)
    ax2.set_yscale("log")
    ax2.set_xlabel("затримка доставки, с")
    ax2.set_title("б) весь діапазон, із затриманими подіями", fontsize=9)
    for ax in (ax1, ax2):
        ax.yaxis.set_major_formatter(mticker.FuncFormatter(comma))
    out = os.path.join(IMG, "fig_3_3_delays.png")
    fig.savefig(out)
    plt.close(fig)
    q = np.percentile(v, [50, 95, 99, 100])
    return out, {"median_ms": float(q[0]), "p95_ms": float(q[1]),
                 "p99_ms": float(q[2]), "max_ms": float(q[3]),
                 "mean_ms": float(v.mean()), "n": int(v.size)}


def fig_volumes():
    """Виміряний обсяг того самого набору в різних форматах."""
    with open(os.path.join(OUT, "formats.json"), encoding="utf-8") as fh:
        f = json.load(fh)["dataset_L1"]
    items = [("NDJSON", f["ndjson"], 1), ("CBOR, рядкові ключі", f["cbor_seq"], 0),
             ("CBOR, числові ключі", f["cbor_seq_num_keys"], 0),
             ("Parquet, без стиснення", f["parquet_none"], 2),
             ("Parquet + snappy", f["parquet_snappy"], 2),
             ("NDJSON + gzip", f["ndjson_gzip"], 1),
             ("Parquet + zstd", f["parquet_zstd"], 2),
             ("Parquet + gzip", f["parquet_gzip"], 2)]
    items.sort(key=lambda x: -x[1])
    labels = [i[0] for i in items]
    vals = np.array([i[1] for i in items]) / 1024.0 / 1024.0
    cols = [C[1] if i[2] == 1 else (C[0] if i[2] == 0 else C[2]) for i in items]

    fig, ax = plt.subplots(figsize=(WIDTH_IN, 2.9))
    y = np.arange(len(items))
    ax.barh(y, vals, color=cols, height=0.62)
    ax.set_yticks(y, labels)
    ax.invert_yaxis()
    ax.set_xlabel("обсяг набору 43 200 подій, МіБ")
    ax.grid(axis="y", visible=False)
    for yi, v in zip(y, vals):
        ax.text(v + max(vals) * 0.012, yi, f"{v:.2f}".replace(".", ","),
                va="center", fontsize=8)
    ax.set_xlim(0, max(vals) * 1.16)
    ax.xaxis.set_major_formatter(mticker.FuncFormatter(comma))
    ax.legend(handles=[Patch(color=C[1], label="рядковий формат NDJSON"),
                       Patch(color=C[0], label="двійковий формат CBOR"),
                       Patch(color=C[2], label="колонковий формат Parquet")],
              loc="lower right")
    out = os.path.join(IMG, "fig_3_4_volumes.png")
    fig.savefig(out)
    plt.close(fig)
    return out


def fig_throughput():
    """Виміряна швидкість генерації на рівнях навантаження."""
    with open(os.path.join(OUT, "metrics.json"), encoding="utf-8") as fh:
        ms = json.load(fh)
    want = ["null", "ndjson", "parquet-zstd"]
    names = {"null": "без запису", "ndjson": "запис NDJSON",
             "parquet-zstd": "запис Parquet + zstd"}
    levels = ["L1", "L2", "L3", "L4"]
    data = {w: [] for w in want}
    for lv in levels:
        for w in want:
            v = next((m["events_per_s"] for m in ms
                      if m.get("level") == lv and m["sink"]["sink"] == w), np.nan)
            data[w].append(v)
    fig, ax = plt.subplots(figsize=(WIDTH_IN, 2.7))
    x = np.arange(len(levels))
    w = 0.26
    for k, key in enumerate(want):
        ax.bar(x + (k - 1) * w, data[key], w, label=names[key], color=C[k])
        for xi, v in zip(x + (k - 1) * w, data[key]):
            if v == v:
                ax.text(xi, v * 1.04, comma(round(v)), ha="center", fontsize=7.2)
    ax.set_xticks(x, ["L1\n5 вузлів", "L2\n500 вузлів", "L3\n50 000 вузлів",
                      "L4\n50 000 вузлів"])
    ax.set_ylabel("події/с")
    ax.set_yscale("log")
    ax.set_ylim(5e3, 6e5)
    ax.legend(loc="upper left", ncols=3)
    ax.grid(axis="x", visible=False)
    out = os.path.join(IMG, "fig_3_5_throughput.png")
    fig.savefig(out)
    plt.close(fig)
    return out


def fig_spark_windows():
    """Результат обробки у Spark: вікна 1 хв і добовий профіль."""
    import pyarrow.dataset as ds
    root = os.path.join(OUT, "spark_out", "windows_1min")
    df = ds.dataset(root, format="parquet").to_table().to_pydict()
    starts = np.array([w["start"] for w in df["window"]])
    dev = np.array(df["device_id"])
    avg = np.array(df["avg_power_w"], dtype=float)
    samples = np.array(df["samples"], dtype=int)
    with open(os.path.join(OUT, "spark_out", "result.json"), encoding="utf-8") as fh:
        hourly = json.load(fh)["hourly"]
    t0 = starts.min()
    hours_of = np.array([(s - t0).total_seconds() / 3600.0 for s in starts])

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(WIDTH_IN, 4.6),
                                   constrained_layout=True)
    m = dev == "plug00001"
    o = np.argsort(hours_of[m])
    hh, pp = hours_of[m][o], avg[m][o]
    sel = hh <= 6.0
    ax1.plot(hh[sel], pp[sel], color=C[0], linewidth=0.9)
    anom = sel & (pp > 300)
    ax1.plot(hh[anom], pp[anom], linestyle="none", marker="o", markersize=4.5,
             markerfacecolor="none", markeredgecolor=C[1], markeredgewidth=1.0)
    if anom.sum():
        ax1.annotate("вкинуті аномалії пускового струму",
                     xy=(hh[anom][0], pp[anom][0]),
                     xytext=(2.3, pp[sel].max() * 0.94), color=C[1], fontsize=8,
                     arrowprops=dict(arrowstyle="-", color=C[1], linewidth=0.7))
    ax1.set_xlim(0, 6)
    ax1.set_xticks(np.arange(0, 6.5, 0.5))
    ax1.set_ylabel(YL_WIN)
    ax1.set_xlabel("час модельної доби, год")
    ax1.set_title("а) холодильник plug00001, перші шість годин", fontsize=9)
    ax1.yaxis.set_major_formatter(mticker.FuncFormatter(comma))

    h = np.array([r["hour"] for r in hourly])
    ph = np.array([r["avg_power_w"] for r in hourly])
    ax2.bar(h, ph, width=0.72, color=C[2])
    ax2.set_xlabel("година доби (UTC)")
    ax2.set_ylabel(YL_NODE)
    ax2.set_title("б) добовий профіль, середнє по п'яти вузлах", fontsize=9)
    ax2.set_xticks(range(0, 24, 2))
    ax2.grid(axis="x", visible=False)
    ax2.yaxis.set_major_formatter(mticker.FuncFormatter(comma))
    out = os.path.join(IMG, "fig_4_1_spark_windows.png")
    fig.savefig(out)
    plt.close(fig)
    return out, {"windows": int(len(avg)), "samples_total": int(samples.sum()),
                 "samples_mean": round(float(samples.mean()), 2),
                 "hour_peak": int(h[ph.argmax()]),
                 "hour_peak_w": round(float(ph.max()), 1),
                 "hour_min": int(h[ph.argmin()]),
                 "hour_min_w": round(float(ph.min()), 1)}


def main():
    res = {}
    res["fig_3_1"] = fig_power_profiles()
    p, rate = fig_stream_rate()
    res["fig_3_2"], res["rate_stats"] = p, rate
    p, dl = fig_delays()
    res["fig_3_3"], res["delay_stats"] = p, dl
    res["fig_3_4"] = fig_volumes()
    res["fig_3_5"] = fig_throughput()
    if os.path.exists(os.path.join(OUT, "spark_out", "result.json")):
        p, st = fig_spark_windows()
        res["fig_4_1"], res["spark_stats"] = p, st
    with open(os.path.join(OUT, "figures.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=2)
    json.dump(res, sys.stdout, ensure_ascii=False, indent=2)
    print()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
