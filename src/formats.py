"""Порівняння форматів подання потоку та перевірка відсікань у Parquet.

Міряються: розмір одного запису в NDJSON і CBOR, розмір того самого набору в
NDJSON, NDJSON+gzip, NDJSON+zstd, CBOR-послідовності та Parquet із чотирма
кодеками, а також дві властивості колонкового формату: відсікання колонок
(projection pushdown) і відсікання за статистикою груп рядків
(predicate pushdown). Останні два рахуються з метаданих файлу, тобто з
фактичних розмірів стовпцевих блоків, а не з оцінки.
"""

from __future__ import annotations

import gzip
import json
import os
import sys
import time

import cbor2
import pyarrow as pa
import pyarrow.parquet as pq
import zstandard as zstd

from sinks import FIELDS

OUT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "out"))

NUM_KEYS = {f: i + 1 for i, f in enumerate(FIELDS)}

SCHEMA = pa.schema([
    ("schema_v", pa.uint8()), ("home_id", pa.string()), ("device_id", pa.string()),
    ("appliance_id", pa.string()), ("ts", pa.int64()), ("seq", pa.uint32()),
    ("voltage", pa.float32()), ("current", pa.float32()), ("power", pa.float32()),
    ("pf", pa.float32()), ("energy", pa.float64()), ("state", pa.uint8()),
    ("alerts", pa.uint8()), ("rssi", pa.int8()),
])


def load(path: str, limit: int | None = None) -> list[dict]:
    rows = []
    with open(path, encoding="utf-8") as fh:
        for i, line in enumerate(fh):
            if limit and i >= limit:
                break
            rows.append(json.loads(line))
    return rows


def single_record(rec: dict) -> dict:
    j = json.dumps(rec, separators=(",", ":"), ensure_ascii=False).encode()
    jp = json.dumps(rec, indent=2, ensure_ascii=False).encode()
    c = cbor2.dumps(rec)
    cn = cbor2.dumps({NUM_KEYS[k]: v for k, v in rec.items()})
    return {"json_compact": len(j), "json_pretty": len(jp),
            "cbor_string_keys": len(c), "cbor_num_keys": len(cn),
            "record": rec}


def table_of(rows: list[dict]) -> pa.Table:
    cols = {f: pa.array([r.get(f) for r in rows], type=SCHEMA.field(f).type)
            for f in FIELDS}
    return pa.table(cols, schema=SCHEMA)


def dataset_sizes(rows: list[dict], tag: str, row_group: int = 100_000) -> dict:
    res = {"events": len(rows)}
    nd = "".join(json.dumps(r, separators=(",", ":"), ensure_ascii=False) + "\n"
                 for r in rows).encode()
    res["ndjson"] = len(nd)
    t0 = time.perf_counter(); gz = gzip.compress(nd, 6)
    res["ndjson_gzip"] = len(gz); res["ndjson_gzip_s"] = round(time.perf_counter() - t0, 3)
    t0 = time.perf_counter(); zs = zstd.ZstdCompressor(level=3).compress(nd)
    res["ndjson_zstd"] = len(zs); res["ndjson_zstd_s"] = round(time.perf_counter() - t0, 3)
    res["cbor_seq"] = sum(len(cbor2.dumps(r)) for r in rows)
    res["cbor_seq_num_keys"] = sum(
        len(cbor2.dumps({NUM_KEYS[k]: v for k, v in r.items()})) for r in rows)

    tbl = table_of(rows)
    for codec in ("none", "snappy", "gzip", "zstd"):
        p = os.path.join(OUT, f"fmt_{tag}_{codec}.parquet")
        t0 = time.perf_counter()
        pq.write_table(tbl, p, compression=codec, row_group_size=row_group)
        res[f"parquet_{codec}"] = os.path.getsize(p)
        res[f"parquet_{codec}_s"] = round(time.perf_counter() - t0, 3)
    return res


def projection_pushdown(path: str, projection: list[str]) -> dict:
    """Скільки байтів треба прочитати для частини колонок."""
    md = pq.ParquetFile(path).metadata
    total = 0
    per_col: dict[str, int] = {}
    for rg in range(md.num_row_groups):
        g = md.row_group(rg)
        for c in range(g.num_columns):
            col = g.column(c)
            name = col.path_in_schema
            per_col[name] = per_col.get(name, 0) + col.total_compressed_size
            total += col.total_compressed_size
    proj = sum(per_col[c] for c in projection)
    t0 = time.perf_counter(); pq.read_table(path); t_full = time.perf_counter() - t0
    t0 = time.perf_counter(); pq.read_table(path, columns=projection)
    t_proj = time.perf_counter() - t0
    return {"file_size": os.path.getsize(path), "data_bytes_total": total,
            "per_column_bytes": per_col, "projection": projection,
            "projection_bytes": proj,
            "projection_share_pct": round(100.0 * proj / total, 2),
            "read_full_s": round(t_full, 3), "read_projection_s": round(t_proj, 3)}


def predicate_pushdown(path: str, column: str, lo=None, hi=None) -> dict:
    """Скільки груп рядків відсікається за статистикою мінімуму й максимуму.

    Умова: `column` у межах [lo, hi]; будь-яку з меж можна не задавати.
    """
    pf = pq.ParquetFile(path)
    md = pf.metadata
    names = [md.schema.column(i).name for i in range(md.num_columns)]
    ci = names.index(column)
    total_rg = md.num_row_groups
    read_rg, read_rows, read_bytes = 0, 0, 0
    total_rows, total_bytes = 0, 0
    for rg in range(total_rg):
        g = md.row_group(rg)
        st = g.column(ci).statistics
        total_rows += g.num_rows
        total_bytes += sum(g.column(c).total_compressed_size
                           for c in range(g.num_columns))
        skip = False
        if st is not None and st.max is not None and st.min is not None:
            if lo is not None and st.max < lo:
                skip = True
            if hi is not None and st.min > hi:
                skip = True
        if not skip:
            read_rg += 1
            read_rows += g.num_rows
            read_bytes += sum(g.column(c).total_compressed_size
                              for c in range(g.num_columns))
    flt = []
    if lo is not None:
        flt.append((column, ">=", lo))
    if hi is not None:
        flt.append((column, "<=", hi))
    t0 = time.perf_counter()
    tbl = pq.read_table(path, filters=flt)
    t_f = time.perf_counter() - t0
    return {"row_groups_total": total_rg, "row_groups_to_read": read_rg,
            "rows_total": total_rows, "rows_in_groups_to_read": read_rows,
            "bytes_total": total_bytes, "bytes_to_read": read_bytes,
            "bytes_share_pct": round(100.0 * read_bytes / total_bytes, 2),
            "rows_matching": tbl.num_rows, "filtered_read_s": round(t_f, 3),
            "filter": f"{column} in [{lo}, {hi}]"}


def partitioned(rows: list[dict], tag: str) -> dict:
    """Партиціювання за годиною в шляху: скільки важить вибірка однієї години."""
    import pyarrow.dataset as ds
    import datetime as dt
    tbl = table_of(rows)
    ts = tbl.column("ts").to_pylist()
    dates, hours = [], []
    for t in ts:
        d = dt.datetime.fromtimestamp(t / 1000, dt.timezone.utc)
        dates.append(d.strftime("%Y-%m-%d"))
        hours.append(f"{d.hour:02d}")
    tbl = tbl.append_column("date", pa.array(dates)) \
             .append_column("hour", pa.array(hours))
    root = os.path.join(OUT, f"part_{tag}")
    if os.path.exists(root):
        import shutil
        shutil.rmtree(root)
    ds.write_dataset(tbl, root, format="parquet", partitioning=["date", "hour"],
                     partitioning_flavor="hive",
                     file_options=ds.ParquetFileFormat().make_write_options(
                         compression="zstd"))
    total = sum(os.path.getsize(os.path.join(dp, f))
                for dp, _, fs in os.walk(root) for f in fs)
    dirs = sorted({os.path.relpath(dp, root).replace("\\", "/")
                   for dp, _, fs in os.walk(root) if fs})
    one = [d for d in dirs if d.endswith("hour=19")]
    one_bytes = 0
    if one:
        p = os.path.join(root, one[0].replace("/", os.sep))
        one_bytes = sum(os.path.getsize(os.path.join(p, f)) for f in os.listdir(p))
    dset = ds.dataset(root, format="parquet", partitioning="hive")
    t0 = time.perf_counter()
    full = dset.to_table().num_rows
    t_full = time.perf_counter() - t0
    htype = dset.schema.field("hour").type
    hval = 19 if pa.types.is_integer(htype) else "19"
    t0 = time.perf_counter()
    part = dset.to_table(filter=(ds.field("hour") == hval)).num_rows
    t_part = time.perf_counter() - t0
    return {"root": root, "partitions": len(dirs), "total_bytes": total,
            "one_hour_dir": one[0] if one else None, "one_hour_bytes": one_bytes,
            "one_hour_share_pct": round(100.0 * one_bytes / total, 2) if total else None,
            "rows_full": full, "rows_one_hour": part,
            "read_full_s": round(t_full, 3), "read_one_hour_s": round(t_part, 3)}


def main():
    src = os.path.join(OUT, "L1.ndjson")
    rows = load(src)
    res = {"source": src, "single": single_record(rows[len(rows) // 2]),
           "dataset_L1": dataset_sizes(rows, "L1")}

    # дрібніші групи рядків, щоб відсікання за статистикою було помітним
    tbl = table_of(rows)
    small = os.path.join(OUT, "fmt_L1_rg4096.parquet")
    pq.write_table(tbl, small, compression="zstd", row_group_size=4096)
    res["parquet_row_group_4096"] = {"file_size": os.path.getsize(small),
                                     "row_groups": pq.ParquetFile(small)
                                     .metadata.num_row_groups}
    res["projection"] = projection_pushdown(small, ["device_id", "ts", "power"])
    t_lo = min(r["ts"] for r in rows)
    res["predicate_ts_hour"] = predicate_pushdown(
        small, "ts", lo=t_lo + 19 * 3600_000, hi=t_lo + 20 * 3600_000)
    res["predicate_power"] = predicate_pushdown(small, "power", lo=1500.0)
    res["partitioned"] = partitioned(rows, "L1")

    big = os.path.join(OUT, "L3.ndjson")
    if os.path.exists(big):
        rows3 = load(big, limit=300000)
        res["dataset_L3"] = dataset_sizes(rows3, "L3")

    with open(os.path.join(OUT, "formats.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=2)
    json.dump({k: v for k, v in res.items() if k != "single"}, sys.stdout,
              ensure_ascii=False, indent=2)
    print()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
