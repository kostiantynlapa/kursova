"""Обробка потоку в Apache Spark Structured Streaming.

Читає каталог із файлами NDJSON як потокове джерело, рахує середню активну
потужність у перекривних вікнах за часом події з водяним знаком і зводить
добовий профіль за годинами. Запускається в контейнері `apache/spark:3.5.3`,
бо на хості немає JVM.
"""

import json
import os
import sys
import time

from pyspark.sql import SparkSession, functions as F
from pyspark.sql.types import (StructType, StructField, StringType, LongType,
                               DoubleType, IntegerType)

SCHEMA = StructType([
    StructField("schema_v", IntegerType()),
    StructField("home_id", StringType()),
    StructField("device_id", StringType()),
    StructField("appliance_id", StringType()),
    StructField("ts", LongType()),
    StructField("seq", LongType()),
    StructField("voltage", DoubleType()),
    StructField("current", DoubleType()),
    StructField("power", DoubleType()),
    StructField("pf", DoubleType()),
    StructField("energy", DoubleType()),
    StructField("state", IntegerType()),
    StructField("alerts", IntegerType()),
    StructField("rssi", IntegerType()),
])

IN_DIR = sys.argv[1] if len(sys.argv) > 1 else "/data/stream_in"
OUT_DIR = sys.argv[2] if len(sys.argv) > 2 else "/data/spark_out"

spark = (SparkSession.builder
         .appName("kursova-energy-windows")
         .config("spark.sql.shuffle.partitions", "8")
         .config("spark.sql.session.timeZone", "UTC")
         .getOrCreate())
spark.sparkContext.setLogLevel("WARN")

t_start = time.time()

stream = (spark.readStream
          .schema(SCHEMA)
          .option("maxFilesPerTrigger", 1)
          .json(IN_DIR)
          .withColumn("event_time", (F.col("ts") / 1000).cast("timestamp")))

# Дедуплікація за бізнес-ключем (device_id, ts) у межах водяного знака
dedup = (stream
         .withWatermark("event_time", "2 minutes")
         .dropDuplicates(["device_id", "ts"]))

windowed = (dedup
            .groupBy(F.window("event_time", "1 minute"), F.col("device_id"))
            .agg(F.avg("power").alias("avg_power_w"),
                 F.max("power").alias("max_power_w"),
                 F.count("*").alias("samples"),
                 F.max("energy").alias("energy_wh"),
                 F.sum(F.when(F.col("alerts") > 0, 1).otherwise(0)).alias("alerts")))

q = (windowed.writeStream
     .outputMode("append")
     .format("parquet")
     .option("path", os.path.join(OUT_DIR, "windows_1min"))
     .option("checkpointLocation", os.path.join(OUT_DIR, "_ckpt"))
     .trigger(availableNow=True)
     .start())
q.awaitTermination()
prog = q.lastProgress or {}
t_stream = time.time() - t_start

res = spark.read.parquet(os.path.join(OUT_DIR, "windows_1min"))
n_windows = res.count()

# Добовий профіль за годинами, пакетний запит над тим самим джерелом
batch = (spark.read.schema(SCHEMA).json(IN_DIR)
         .withColumn("event_time", (F.col("ts") / 1000).cast("timestamp")))
total_rows = batch.count()
hourly = (batch.groupBy(F.hour("event_time").alias("hour"))
          .agg(F.avg("power").alias("avg_power_w"),
               F.count("*").alias("events"))
          .orderBy("hour"))
hourly_rows = [r.asDict() for r in hourly.collect()]

by_appl = (batch.groupBy("appliance_id")
           .agg(F.avg("power").alias("avg_power_w"),
                (F.sum("power") * 10 / 3600).alias("energy_wh"),
                F.count("*").alias("events"))
           .orderBy(F.desc("energy_wh")))
appl_rows = [r.asDict() for r in by_appl.collect()]

sample = [r.asDict() for r in
          res.orderBy("window").limit(5).collect()]
sample = [{"window_start": str(r["window"]["start"]),
           "window_end": str(r["window"]["end"]),
           "device_id": r["device_id"],
           "avg_power_w": round(r["avg_power_w"], 2),
           "max_power_w": round(r["max_power_w"], 2),
           "samples": r["samples"]} for r in sample]

out = {
    "spark_version": spark.version,
    "input_dir": IN_DIR,
    "input_rows": total_rows,
    "stream_seconds": round(t_stream, 2),
    "windows_written": n_windows,
    "last_progress_batch": prog.get("batchId"),
    "num_input_rows_last_batch": prog.get("numInputRows"),
    "hourly": hourly_rows,
    "by_appliance": appl_rows,
    "sample_windows": sample,
}
with open(os.path.join(OUT_DIR, "result.json"), "w", encoding="utf-8") as fh:
    json.dump(out, fh, ensure_ascii=False, indent=2, default=str)
print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
spark.stop()
