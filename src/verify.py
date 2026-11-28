"""Перевірка згенерованого потоку: чи дефекти справді виявляються за схемою.

Скрипт читає файл NDJSON і рахує те, що потім має робити рівень обробки:
розриви нумерації `seq` (втрати), повтори ключа `(device_id, ts)` (дублікати),
порушення порядку за часом події, пропуски полів, залипання значень та
спрацювання порогів алертів.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict

STATE_NAMES = {0: "off", 1: "standby", 2: "active", 3: "peak"}
ALERTS = {0x01: "V<200", 0x02: "V>250", 0x04: "I>16", 0x08: "P>3680"}


def verify(path: str, sample_lines: int = 0) -> dict:
    n = 0
    seen_keys: set[tuple[str, int]] = set()
    dup_keys = 0
    last_seq: dict[str, int] = {}
    seq_seen: dict[str, set[int]] = defaultdict(set)
    seq_gaps = 0
    seq_missing = 0
    out_of_order = 0
    max_ts_seen = -1
    max_lag_ms = 0
    nulls = defaultdict(int)
    states = defaultdict(int)
    alerts = defaultdict(int)
    stuck = 0
    prev_triplet: dict[str, tuple] = {}
    devices: set[str] = set()
    energy_non_monotonic = 0
    last_energy: dict[str, float] = {}
    vmin, vmax = 1e9, -1e9
    pmin, pmax = 1e9, -1e9
    sample = []

    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            ev = json.loads(line)
            n += 1
            if len(sample) < sample_lines:
                sample.append(line.rstrip("\n"))
            dev = ev["device_id"]
            devices.add(dev)
            key = (dev, ev["ts"])
            if key in seen_keys:
                dup_keys += 1
            else:
                seen_keys.add(key)

            s = ev["seq"]
            seq_seen[dev].add(s)
            if dev in last_seq:
                d = s - last_seq[dev]
                if d > 1:
                    seq_gaps += 1
                    seq_missing += d - 1
            last_seq[dev] = max(last_seq.get(dev, 0), s)

            if ev["ts"] < max_ts_seen:
                out_of_order += 1
                max_lag_ms = max(max_lag_ms, max_ts_seen - ev["ts"])
            max_ts_seen = max(max_ts_seen, ev["ts"])

            for f in ("pf", "rssi"):
                if ev.get(f) is None:
                    nulls[f] += 1
            states[STATE_NAMES.get(ev["state"], "?")] += 1
            for bit, name in ALERTS.items():
                if ev["alerts"] & bit:
                    alerts[name] += 1

            trip = (ev["voltage"], ev["current"], ev["power"])
            if prev_triplet.get(dev) == trip:
                stuck += 1
            prev_triplet[dev] = trip

            e = ev["energy"]
            if dev in last_energy and e < last_energy[dev] - 1e-9:
                energy_non_monotonic += 1
            last_energy[dev] = max(last_energy.get(dev, 0.0), e)

            vmin, vmax = min(vmin, ev["voltage"]), max(vmax, ev["voltage"])
            pmin, pmax = min(pmin, ev["power"]), max(pmax, ev["power"])

    truly_missing = sum(max(v) - len(v) for v in seq_seen.values() if v)
    return {
        "file": path,
        "lines": n,
        "devices": len(devices),
        "unique_keys": len(seen_keys),
        "duplicate_keys": dup_keys,
        "seq_gaps_in_delivery_order": seq_gaps,
        "seq_missing_in_delivery_order": seq_missing,
        "seq_truly_missing": truly_missing,
        "out_of_order": out_of_order,
        "max_out_of_order_lag_ms": max_lag_ms,
        "nulls": dict(nulls),
        "stuck_values": stuck,
        "energy_non_monotonic_in_delivery_order": energy_non_monotonic,
        "states": dict(states),
        "alerts": dict(alerts),
        "voltage_range": [vmin, vmax],
        "power_range": [pmin, pmax],
        "sample": sample,
    }


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--sample", type=int, default=0)
    a = ap.parse_args()
    json.dump(verify(a.path, a.sample), sys.stdout, ensure_ascii=False, indent=2)
    print()
