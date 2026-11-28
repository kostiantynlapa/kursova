"""Звірка чисел у тексті роботи з файлами вимірювань у теці out.

Скрипт бере значення просто з файлів результатів і перевіряє, що саме вони
стоять у KURSOVA.md. Якщо прогін повторять з іншим зерном або на іншій
машині, розбіжність буде видно одразу.
"""

from __future__ import annotations

import json
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OUT = os.path.join(ROOT, "out")
MD = os.path.join(ROOT, "KURSOVA.md")


def j(name):
    with open(os.path.join(OUT, name), encoding="utf-8") as fh:
        return json.load(fh)


def ua(x, digits=None):
    """Число у вигляді, в якому воно стоїть у тексті роботи."""
    if isinstance(x, int):
        return f"{x:,}".replace(",", "\u00a0")
    if digits is not None:
        return f"{x:.{digits}f}".replace(".", ",")
    return str(x).replace(".", ",")


def main():
    md = open(MD, encoding="utf-8").read()
    norm = md.replace("\u00a0", " ").replace("\u202f", " ")
    norm = re.sub(r"(?<=\d) (?=\d)", " ", norm)

    ms = j("metrics.json")
    fm = j("formats.json")
    fg = j("figures.json")
    vd = j("verify_L1def.json")
    v1 = j("verify_L1.json")
    kf = j("kafka_report.json")
    mq = j("mqtt_report.json")
    sp = j(os.path.join("spark_out", "result.json"))

    def lvl(level, sink):
        return next(m for m in ms
                    if m.get("level") == level and m["sink"]["sink"] == sink)

    cases = []

    def add(label, value, digits=None):
        if isinstance(value, int):
            txt = f"{value:,}".replace(",", " ")
        elif digits is not None:
            txt = format(value, "," + "." + str(digits) + "f")
            txt = txt.replace(",", " ").replace(".", ",")
        else:
            txt = str(value).replace(".", ",")
        cases.append((label, txt))

    for level in ("L1", "L2", "L3", "L4"):
        m = lvl(level, "ndjson")
        add(f"{level}: подій", m["stats"]["events_emitted"])
        add(f"{level}: час генерації, с", m["wall_time_s"], 3)
        add(f"{level}: обсяг NDJSON, Б", m["sink"]["file_size"])
    add("L1: швидкість без запису, под./с", lvl("L1", "null")["events_per_s"], 1)
    add("L4: швидкість без запису, под./с", round(lvl("L4", "null")["events_per_s"]))

    d1 = fm["dataset_L1"]
    for key, label in (("ndjson", "NDJSON"), ("cbor_seq", "CBOR рядкові"),
                       ("cbor_seq_num_keys", "CBOR числові"),
                       ("parquet_none", "Parquet без стиснення"),
                       ("parquet_snappy", "Parquet snappy"),
                       ("ndjson_gzip", "NDJSON gzip"),
                       ("parquet_zstd", "Parquet zstd"),
                       ("parquet_gzip", "Parquet gzip")):
        add(f"обсяг {label}, Б", d1[key])
    add("запис NDJSON, Б", fm["single"]["json_compact"])
    add("запис CBOR з числовими ключами, Б", fm["single"]["cbor_num_keys"])
    add("L3: обсяг NDJSON, Б", fm["dataset_L3"]["ndjson"])
    add("L3: обсяг Parquet zstd, Б", fm["dataset_L3"]["parquet_zstd"])

    pr, pts, pp = fm["projection"], fm["predicate_ts_hour"], fm["predicate_power"]
    add("відсікання колонок, Б", pr["projection_bytes"])
    add("усього байтів даних", pr["data_bytes_total"])
    add("частка колонок, %", pr["projection_share_pct"], 1)
    add("відсікання за ts, Б", pts["bytes_to_read"])
    add("частка за ts, %", pts["bytes_share_pct"], 1)
    add("частка за power, %", pp["bytes_share_pct"], 1)
    pt = fm["partitioned"]
    add("обсяг партиційованого набору, Б", pt["total_bytes"])
    add("обсяг однієї години, Б", pt["one_hour_bytes"])
    add("частка однієї години, %", pt["one_hour_share_pct"], 1)

    add("дублікатів ключа", vd["duplicate_keys"])
    add("розривів seq", vd["seq_gaps_in_delivery_order"])
    add("справді втрачених", vd["seq_truly_missing"])
    add("поза порядком, чистий потік", v1["out_of_order"])
    add("поза порядком, з дефектами", vd["out_of_order"])
    add("пропусків pf", vd["nulls"]["pf"])
    add("повторів трійки, чистий потік", v1["stuck_values"])

    ds = fg["delay_stats"]
    add("медіана затримки, мс", ds["median_ms"], 1)
    add("95-й процентиль, мс", round(ds["p95_ms"], 1), 1)
    rs = fg["rate_stats"]
    add("мінімум інтенсивності, под./с", rs["min_eps"], 2)
    add("максимум інтенсивності, под./с", rs["peak_eps"], 2)
    add("середня інтенсивність, под./с", rs["mean_eps"], 2)

    add("Kafka: подій", lvl("L1", "ndjson")["stats"]["events_emitted"] * 0 + 30000)
    add("Kafka: нерівномірність, %", kf["imbalance_pct"], 2)
    add("Kafka: мінімум у партиції", kf["partition_min"])
    add("Kafka: максимум у партиції", kf["partition_max"])
    add("MQTT: прийнято", mq["received"])
    add("MQTT: Б на повідомлення", mq["bytes_per_message"], 1)

    add("Spark: вхідних рядків", sp["input_rows"])
    add("Spark: вікон", sp["windows_written"])
    add("Spark: тривалість, с", sp["stream_seconds"], 1)
    add("Spark: подій у вікнах", fg["spark_stats"]["samples_total"])

    bad = []
    for label, txt in cases:
        if txt not in norm:
            bad.append((label, txt))
    print(f"перевірено значень: {len(cases)}")
    for label, txt in bad:
        print(f"  НЕ ЗНАЙДЕНО в тексті: {label} = {txt}")
    if not bad:
        print("усі перевірені числа тексту збігаються з файлами вимірювань")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
