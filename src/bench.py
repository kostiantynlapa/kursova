"""Прогін рівнів навантаження L1…L4 і збір виміряних метрик.

Кожен рівень запускається окремим процесом (`main.py`), щоб вимірювання часу
та пам'яті не залежали від попередніх прогонів. Результат зводиться у
`out/metrics.json` і `out/metrics.md`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.abspath(os.path.join(HERE, "..", "out"))
PY_EXE = os.path.abspath(os.path.join(HERE, "..", ".venv", "Scripts", "python.exe"))

PERIOD = 10.0

LEVELS = [
    # name, devices, duration_s, fast, sinks
    ("L1", 5, 86400, False,
     ["null", "serde", "ndjson", "ndjson.gz", "parquet:snappy", "parquet:zstd",
      "parquet:none"]),
    ("L2", 500, 3600, False,
     ["null", "serde", "ndjson", "ndjson.gz", "parquet:snappy", "parquet:zstd"]),
    ("L3", 50000, 60, True,
     ["null", "serde", "ndjson", "parquet:snappy", "parquet:zstd"]),
    ("L4", 50000, 600, True,
     ["null", "ndjson", "parquet:zstd"]),
]

EXT = {"ndjson": "ndjson", "ndjson.gz": "ndjson.gz", "serde": "none", "null": "none"}


def out_path(level: str, sink: str) -> str:
    if sink.startswith("parquet"):
        codec = sink.split(":", 1)[1] if ":" in sink else "snappy"
        return os.path.join(OUT, f"{level}_{codec}.parquet")
    if sink in ("null", "serde"):
        return os.path.join(OUT, f"{level}_devnull.tmp")
    return os.path.join(OUT, f"{level}.{EXT[sink]}")


PARK_L1 = ["--park", "fridge,kettle,washer,tv,pc"]


def run_one(level, devices, duration, fast, sink, extra=None) -> dict:
    path = out_path(level, sink)
    metrics = os.path.join(OUT, f"_m_{level}_{sink.replace(':', '-')}.json")
    cmd = [PY_EXE, "main.py", "--devices", str(devices), "--duration", str(duration),
           "--period", str(PERIOD), "--sink", sink, "--out", path,
           "--metrics-out", metrics, "--quiet"]
    if fast:
        cmd.append("--fast")
    if level.startswith("L1"):
        cmd += PARK_L1
    if extra:
        cmd += extra
    t0 = time.perf_counter()
    r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True)
    wall = time.perf_counter() - t0
    if r.returncode != 0:
        return {"level": level, "sink": sink, "error": r.stderr[-800:]}
    with open(metrics, encoding="utf-8") as fh:
        m = json.load(fh)
    m["level"] = level
    m["subprocess_wall_s"] = round(wall, 3)
    if sink in ("null", "serde") and os.path.exists(path):
        os.remove(path)
    return m


def main():
    os.makedirs(OUT, exist_ok=True)
    results = []
    for level, devices, duration, fast, sink_list in LEVELS:
        for sink in sink_list:
            print(f"[{level}] {sink} ...", flush=True)
            m = run_one(level, devices, duration, fast, sink)
            if "error" in m:
                print("   ПОМИЛКА:", m["error"][:300], flush=True)
            else:
                print(f"   events={m['stats']['events_emitted']} "
                      f"wall={m['wall_time_s']} s "
                      f"ev/s={m['events_per_s']} "
                      f"size={m['sink'].get('file_size')}", flush=True)
            results.append(m)

    # окремий прогін з усіма дефектами на рівні L1, для перевірки та гістограми
    print("[L1-def] ndjson з дефектами ...", flush=True)
    m = run_one("L1def", 5, 86400, False, "ndjson",
                extra=["--loss", "0.01", "--dup", "0.005", "--late", "0.03",
                       "--null", "0.01", "--anomaly", "0.005", "--keep-delays",
                       "--delays-out", os.path.join(OUT, "L1def_delays.csv")])
    results.append(m)
    if "error" not in m:
        print(f"   events={m['stats']['events_emitted']} "
              f"size={m['sink'].get('file_size')}", flush=True)

    with open(os.path.join(OUT, "metrics.json"), "w", encoding="utf-8") as fh:
        json.dump(results, fh, ensure_ascii=False, indent=2)
    print("\nзаписано", os.path.join(OUT, "metrics.json"))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
