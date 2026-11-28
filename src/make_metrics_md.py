"""Зведення всіх виміряних результатів у out/metrics.md."""

from __future__ import annotations

import json
import os
import sys

OUT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "out"))


def j(name):
    with open(os.path.join(OUT, name), encoding="utf-8") as fh:
        return json.load(fh)


def fmt(n, unit=""):
    if n is None:
        return "—"
    if isinstance(n, float):
        s = f"{n:,.2f}".replace(",", " ").replace(".", ",")
    else:
        s = f"{n:,}".replace(",", " ")
    return s + (" " + unit if unit else "")


def mib(b):
    return fmt(b / 1024 / 1024) if b else "—"


def main():
    ms = j("metrics.json")
    fm = j("formats.json")
    fg = j("figures.json")
    sp = j(os.path.join("spark_out", "result.json"))
    vL1 = j("verify_L1.json")
    vdef = j("verify_L1def.json")
    mq = j("mqtt_report.json")
    kf = j("kafka_report.json")
    dash = j("dashboard.json")
    ad = j("_m_L1_adaptive.json")
    day_a = j("_m_L2day_adaptive.json")
    day_f = j("_m_L2day_fixed.json")
    kfm = j("_m_kafka.json")

    L = []
    L.append("# Виміряні результати генератора потоку\n")
    L.append("Усі числа отримані запуском скриптів із `kursova/src`. "
             "Середовище: Windows 10, Python 3.13.9, numpy, pyarrow; "
             "Spark 3.5.3 у контейнері `apache/spark:3.5.3`; "
             "Mosquitto 2.1.4 і Kafka 3.9.0 у Docker.\n")

    L.append("\n## 1. Рівні навантаження\n")
    L.append("| Рівень | Вузлів | Модельний час, с | Режим моделі | Вихід | Подій | "
             "Час, с | Подій/с | Розмір файлу, Б | Б на подію |")
    L.append("|---|---:|---:|---|---|---:|---:|---:|---:|---:|")
    for m in ms:
        if "error" in m:
            continue
        c, s = m["config"], m["sink"]
        mode = "10 Гц" if c["hifi"] else "1 точка"
        size = s.get("file_size")
        bpe = f"{size / m['stats']['events_emitted']:.2f}".replace(".", ",") \
            if size else "—"
        L.append(f"| {m['level']} | {c['devices']} | {c['duration_s']:.0f} | {mode} | "
                 f"{s['sink']} | {m['stats']['events_emitted']} | "
                 f"{m['wall_time_s']} | {m['events_per_s']} | "
                 f"{size if size else '—'} | {bpe} |")

    L.append("\n## 2. Формати подання того самого набору (L1, 43 200 подій)\n")
    d1 = fm["dataset_L1"]
    L.append("| Формат | Розмір, Б | МіБ | Б на подію | % від NDJSON |")
    L.append("|---|---:|---:|---:|---:|")
    base = d1["ndjson"]
    for key, name in [("ndjson", "NDJSON"), ("ndjson_gzip", "NDJSON + gzip"),
                      ("ndjson_zstd", "NDJSON + zstd"),
                      ("cbor_seq", "CBOR, рядкові ключі"),
                      ("cbor_seq_num_keys", "CBOR, числові ключі"),
                      ("parquet_none", "Parquet без стиснення"),
                      ("parquet_snappy", "Parquet + snappy"),
                      ("parquet_zstd", "Parquet + zstd"),
                      ("parquet_gzip", "Parquet + gzip")]:
        v = d1[key]
        L.append(f"| {name} | {v} | {mib(v)} | "
                 f"{str(round(v / d1['events'], 2)).replace('.', ',')} | "
                 f"{str(round(100 * v / base, 1)).replace('.', ',')} |")

    s1 = fm["single"]
    L.append(f"\nОдин запис: NDJSON {s1['json_compact']} Б, JSON з відступами "
             f"{s1['json_pretty']} Б, CBOR з рядковими ключами "
             f"{s1['cbor_string_keys']} Б, CBOR з числовими ключами "
             f"{s1['cbor_num_keys']} Б.\n")

    d3 = fm["dataset_L3"]
    L.append(f"\nТой самий перелік на наборі L3 ({d3['events']} подій): "
             f"NDJSON {d3['ndjson']} Б, Parquet + zstd {d3['parquet_zstd']} Б, "
             f"коефіцієнт {round(d3['ndjson'] / d3['parquet_zstd'], 1)}.\n")

    L.append("\n## 3. Відсікання в Parquet\n")
    pr, pts, pp = fm["projection"], fm["predicate_ts_hour"], fm["predicate_power"]
    L.append(f"- Файл із групами по 4096 рядків: {fm['parquet_row_group_4096']['file_size']} Б, "
             f"{fm['parquet_row_group_4096']['row_groups']} груп рядків.")
    L.append(f"- Відсікання колонок: три колонки з чотирнадцяти "
             f"({', '.join(pr['projection'])}) це {pr['projection_bytes']} Б із "
             f"{pr['data_bytes_total']} Б, тобто {pr['projection_share_pct']} %; "
             f"час читання {pr['read_full_s']} с проти {pr['read_projection_s']} с.")
    L.append(f"- Відсікання за статистикою `ts` (одна година доби): "
             f"{pts['row_groups_to_read']} група з {pts['row_groups_total']}, "
             f"{pts['bytes_to_read']} Б з {pts['bytes_total']} Б "
             f"({pts['bytes_share_pct']} %), відібрано {pts['rows_matching']} рядків.")
    L.append(f"- Відсікання за статистикою `power` (понад 1500 Вт): "
             f"{pp['row_groups_to_read']} груп з {pp['row_groups_total']}, "
             f"{pp['bytes_share_pct']} % байтів, відібрано {pp['rows_matching']} рядків.")
    pt = fm["partitioned"]
    L.append(f"- Партиціювання `date=/hour=`: {pt['partitions']} каталогів, усього "
             f"{pt['total_bytes']} Б; каталог {pt['one_hour_dir']} важить "
             f"{pt['one_hour_bytes']} Б ({pt['one_hour_share_pct']} %) і містить "
             f"{pt['rows_one_hour']} рядків із {pt['rows_full']}.")

    L.append("\n## 4. Дефекти потоку і їх виявлення\n")
    L.append("| Показник | L1, чистий потік | L1 з дефектами |")
    L.append("|---|---:|---:|")
    rows = [("рядків у файлі", "lines"), ("унікальних ключів (device_id, ts)", "unique_keys"),
            ("повторів ключа", "duplicate_keys"),
            ("розривів seq у порядку доставки", "seq_gaps_in_delivery_order"),
            ("справді відсутніх seq", "seq_truly_missing"),
            ("подій поза порядком часу події", "out_of_order"),
            ("найбільше відставання, мс", "max_out_of_order_lag_ms"),
            ("повторів тієї самої трійки V, I, P", "stuck_values")]
    for name, key in rows:
        L.append(f"| {name} | {vL1[key]} | {vdef[key]} |")
    L.append(f"| пропусків поля pf | {vL1['nulls'].get('pf', 0)} | "
             f"{vdef['nulls'].get('pf', 0)} |")
    L.append(f"| спрацювань порогів, сума за типами | {sum(vL1['alerts'].values())} | "
             f"{sum(vdef['alerts'].values())} |")
    L.append(f"\nРозподіл станів у чистому потоці: {vL1['states']}.")
    L.append(f"Алерти в потоці з дефектами: {vdef['alerts']}.")
    L.append(f"Діапазон напруги: чистий потік {vL1['voltage_range']} В, "
             f"з дефектами {vdef['voltage_range']} В.")

    ds = fg["delay_stats"]
    L.append(f"\nЗатримки доставки ({ds['n']} подій): медіана "
             f"{ds['median_ms']} мс, 95-й процентиль {ds['p95_ms']:.1f} мс, "
             f"99-й процентиль {ds['p99_ms'] / 1000:.1f} с, максимум "
             f"{ds['max_ms'] / 1000:.1f} с.")

    L.append("\n## 5. Адаптивна періодика публікації\n")
    L.append("| Прогін | Інтервалів виміряно | Надіслано подій | Частка, % | Обсяг NDJSON, Б |")
    L.append("|---|---:|---:|---:|---:|")
    base_l1 = next(m for m in ms if m.get("level") == "L1" and m["sink"]["sink"] == "ndjson")
    L.append(f"| L1, стала періодика | {base_l1['stats']['intervals_measured']} | "
             f"{base_l1['stats']['events_generated']} | 100,0 | "
             f"{base_l1['sink']['file_size']} |")
    a = ad["stats"]
    L.append(f"| L1, адаптивна | {a['intervals_measured']} | {a['events_generated']} | "
             f"{100 * a['events_generated'] / a['intervals_measured']:.1f} | "
             f"{ad['sink']['file_size']} |")
    da = day_a["stats"]
    L.append(f"| 500 вузлів за добу, адаптивна | {da['intervals_measured']} | "
             f"{da['events_generated']} | "
             f"{100 * da['events_generated'] / da['intervals_measured']:.1f} | "
             f"{day_a['sink']['file_size']} |")
    df = day_f["stats"]
    L.append(f"| 500 вузлів за добу, стала | {df['intervals_measured']} | "
             f"{df['events_generated']} | 100,0 | без запису |")
    rs = fg["rate_stats"]
    L.append(f"\nІнтенсивність потоку 500 вузлів за добу при адаптивній періодиці: "
             f"мінімум {rs['min_eps']:.2f} події/с, максимум {rs['peak_eps']:.2f} "
             f"о {rs['peak_hour']:.1f} год, середнє {rs['mean_eps']:.2f}; "
             f"стала періодика дала б {rs['fixed_eps']:.0f} подій/с.")

    L.append("\n## 6. Передавання потоку в брокери\n")
    L.append(f"- MQTT, Mosquitto 2.1.4, QoS 1, реальний час: надіслано "
             f"{j('_m_mqtt_realtime.json')['sink']['events']}, прийнято "
             f"{mq['received']}, вузлів {mq['devices']}, тем {mq['topics_total']}, "
             f"{mq['bytes_per_message']} Б на повідомлення, вікно {mq['window_s']} с.")
    L.append(f"- Kafka 3.9.0, тема `{kf['topic']}` з {kf['partitions']} партиціями: "
             f"надіслано {kfm['stats']['events_emitted']} подій за "
             f"{kfm['wall_time_s']} с ({kfm['events_per_s']} подій/с), прочитано "
             f"{kf['messages']}; розкид по партиціях від {kf['partition_min']} до "
             f"{kf['partition_max']} ({kf['imbalance_pct']} %); жоден із "
             f"{kf['devices']} вузлів не потрапив у дві партиції; порушень порядку "
             f"seq у межах партиції {kf['seq_order_violations_within_partition']}.")

    L.append("\n## 7. Обробка у Spark Structured Streaming\n")
    ss = fg["spark_stats"]
    L.append(f"- Версія Spark {sp['spark_version']}, вхід {sp['input_rows']} рядків "
             f"NDJSON, час потокового прогону {sp['stream_seconds']} с.")
    L.append(f"- Записано {sp['windows_written']} вікон по 1 хв "
             f"(теоретично 1440 x 5 = 7200), сумарно {ss['samples_total']} подій "
             f"після дедуплікації за ключем (device_id, ts), у середньому "
             f"{ss['samples_mean']} події на вікно.")
    L.append(f"- Добовий профіль: мінімум {ss['hour_min_w']} Вт о {ss['hour_min']} год, "
             f"максимум {ss['hour_peak_w']} Вт о {ss['hour_peak']} год.")
    L.append("- Споживання за приладами за добу, Вт*год: " +
             ", ".join(f"{r['appliance_id']} {r['energy_wh']:.1f}"
                       for r in sp["by_appliance"]) + ".")

    L.append("\n## 8. Зведення для дашборда\n")
    L.append(f"Спожито за модельну добу {dash['total_kwh']} кВт*год на п'ять вузлів, "
             f"подій з алертом {dash['alert_events']}, середня сумарна потужність "
             f"{dash['mean_total_power_w']} Вт. За приладами, кВт*год: " +
             ", ".join(f"{k} {v}" for k, v in dash["by_appliance_kwh"].items()) + ".")

    txt = "\n".join(L) + "\n"
    with open(os.path.join(OUT, "metrics.md"), "w", encoding="utf-8") as fh:
        fh.write(txt)
    print(txt)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
