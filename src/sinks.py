"""Виходи генератора: файл NDJSON, Parquet, публікація в MQTT, продюсер Kafka.

Усі виходи мають однаковий інтерфейс: `write(batch)`, `close()`, `summary()`.
Лічильники байтів беруться з фактичного розміру файлу або з довжини
надісланого payload, а не з оцінки.
"""

from __future__ import annotations

import gzip
import json
import os
import time

COMPACT = {"separators": (",", ":"), "ensure_ascii": False}

#: Порядок полів у подієвій схемі (підрозділ 3.1)
FIELDS = ["schema_v", "home_id", "device_id", "appliance_id", "ts", "seq",
          "voltage", "current", "power", "pf", "energy", "state", "alerts", "rssi"]


class BaseSink:
    name = "base"

    def __init__(self):
        self.count = 0
        self.bytes = 0
        self.t_write_s = 0.0

    def write(self, batch: list[dict]) -> None:
        raise NotImplementedError

    def close(self) -> None:
        pass

    def summary(self) -> dict:
        return {"sink": self.name, "events": self.count, "bytes": self.bytes,
                "write_time_s": round(self.t_write_s, 3)}


class NullSink(BaseSink):
    """Нічого не записує: потрібен, щоб виміряти чисту швидкість генерації."""

    name = "null"

    def write(self, batch):
        self.count += len(batch)


class SerializeOnlySink(BaseSink):
    """Серіалізує в NDJSON, але не пише на диск: відділяє ціну serde від вводу-виводу."""

    name = "serialize-only"

    def write(self, batch):
        t0 = time.perf_counter()
        n = 0
        for ev in batch:
            n += len(json.dumps(ev, **COMPACT).encode("utf-8")) + 1
        self.t_write_s += time.perf_counter() - t0
        self.bytes += n
        self.count += len(batch)


class NdjsonSink(BaseSink):
    """Файл NDJSON: один рядок на подію, за потреби зі стисненням gzip."""

    name = "ndjson"

    def __init__(self, path: str, gzip_level: int = 0, buffer_mb: int = 8):
        super().__init__()
        self.path = path
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        if gzip_level:
            self.fh = gzip.open(path, "wt", encoding="utf-8", compresslevel=gzip_level)
            self.name = "ndjson.gz"
        else:
            self.fh = open(path, "w", encoding="utf-8", newline="\n",
                           buffering=buffer_mb * 1024 * 1024)

    def write(self, batch):
        t0 = time.perf_counter()
        dumps = json.dumps
        lines = "".join(dumps(ev, **COMPACT) + "\n" for ev in batch)
        self.fh.write(lines)
        self.t_write_s += time.perf_counter() - t0
        self.count += len(batch)
        self.bytes += len(lines.encode("utf-8"))

    def close(self):
        self.fh.close()
        self.file_size = os.path.getsize(self.path)

    def summary(self):
        d = super().summary()
        d["file_size"] = getattr(self, "file_size", None)
        d["path"] = self.path
        return d


class ParquetSink(BaseSink):
    """Аналітичний рівень: Parquet із заданим кодеком стиснення."""

    name = "parquet"

    def __init__(self, path: str, compression: str = "snappy",
                 row_group_size: int = 100_000, partition_by_hour: bool = False):
        super().__init__()
        import pyarrow as pa
        import pyarrow.parquet as pq
        self.pa, self.pq = pa, pq
        self.path = path
        self.compression = compression
        self.row_group_size = row_group_size
        self.partition_by_hour = partition_by_hour
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        self.schema = pa.schema([
            ("schema_v", pa.uint8()), ("home_id", pa.string()),
            ("device_id", pa.string()), ("appliance_id", pa.string()),
            ("ts", pa.int64()), ("seq", pa.uint32()),
            ("voltage", pa.float32()), ("current", pa.float32()),
            ("power", pa.float32()), ("pf", pa.float32()),
            ("energy", pa.float64()), ("state", pa.uint8()),
            ("alerts", pa.uint8()), ("rssi", pa.int8()),
        ])
        self.writer = None
        self.buf: list[dict] = []
        self.name = f"parquet-{compression}"

    def _table(self, rows: list[dict]):
        pa = self.pa
        cols = {f: [r.get(f) for r in rows] for f in FIELDS}
        return pa.table({f: pa.array(cols[f], type=self.schema.field(f).type)
                         for f in FIELDS}, schema=self.schema)

    def write(self, batch):
        self.buf.extend(batch)
        self.count += len(batch)
        if len(self.buf) >= self.row_group_size:
            self._flush()

    def _flush(self):
        if not self.buf:
            return
        t0 = time.perf_counter()
        tbl = self._table(self.buf)
        if self.writer is None:
            self.writer = self.pq.ParquetWriter(self.path, self.schema,
                                                compression=self.compression)
        self.writer.write_table(tbl, row_group_size=self.row_group_size)
        self.t_write_s += time.perf_counter() - t0
        self.buf.clear()

    def close(self):
        self._flush()
        if self.writer is not None:
            self.writer.close()
        self.file_size = os.path.getsize(self.path) if os.path.exists(self.path) else 0
        self.bytes = self.file_size

    def summary(self):
        d = super().summary()
        d["file_size"] = getattr(self, "file_size", None)
        d["path"] = self.path
        d["compression"] = self.compression
        return d


class MqttSink(BaseSink):
    """Публікація в брокер MQTT, топік iot/energy/{home_id}/{device_id}."""

    name = "mqtt"

    def __init__(self, host: str = "localhost", port: int = 1883, qos: int = 0,
                 prefix: str = "iot/energy", client_id: str = "kursova-gen"):
        super().__init__()
        import paho.mqtt.client as mqtt
        self.qos = qos
        self.prefix = prefix
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                  client_id=client_id)
        self.client.connect(host, port, 60)
        self.client.loop_start()
        self.failed = 0

    def write(self, batch):
        t0 = time.perf_counter()
        for ev in batch:
            payload = json.dumps(ev, **COMPACT).encode("utf-8")
            topic = f"{self.prefix}/{ev['home_id']}/{ev['device_id']}"
            info = self.client.publish(topic, payload, qos=self.qos)
            if info.rc != 0:
                self.failed += 1
            self.bytes += len(payload) + len(topic.encode()) + 4
        self.t_write_s += time.perf_counter() - t0
        self.count += len(batch)

    def close(self):
        self.client.loop_stop()
        self.client.disconnect()

    def summary(self):
        d = super().summary()
        d["failed"] = self.failed
        d["qos"] = self.qos
        return d


class KafkaSink(BaseSink):
    """Продюсер Kafka: ключ повідомлення це device_id (ключ партиціювання)."""

    name = "kafka"

    def __init__(self, bootstrap: str = "localhost:9092", topic: str = "energy.raw",
                 linger_ms: int = 20, acks: int = 1):
        super().__init__()
        from kafka import KafkaProducer
        self.topic = topic
        self.producer = KafkaProducer(
            bootstrap_servers=bootstrap, linger_ms=linger_ms, acks=acks,
            compression_type=None, batch_size=64 * 1024,
            value_serializer=lambda v: json.dumps(v, **COMPACT).encode("utf-8"),
            key_serializer=lambda k: k.encode("utf-8"),
        )

    def write(self, batch):
        t0 = time.perf_counter()
        for ev in batch:
            fut = self.producer.send(self.topic, key=ev["device_id"], value=ev)
            self.bytes += len(json.dumps(ev, **COMPACT).encode("utf-8"))
        self.t_write_s += time.perf_counter() - t0
        self.count += len(batch)

    def close(self):
        self.producer.flush()
        self.producer.close()


def build_sink(spec: str, **kw) -> BaseSink:
    """Створити вихід за назвою: null, serde, ndjson, ndjson.gz, parquet, mqtt, kafka."""
    if spec == "null":
        return NullSink()
    if spec == "serde":
        return SerializeOnlySink()
    if spec == "ndjson":
        return NdjsonSink(kw["path"])
    if spec == "ndjson.gz":
        return NdjsonSink(kw["path"], gzip_level=kw.get("gzip_level", 6))
    if spec.startswith("parquet"):
        comp = spec.split(":", 1)[1] if ":" in spec else "snappy"
        return ParquetSink(kw["path"], compression=comp,
                           row_group_size=kw.get("row_group_size", 100_000))
    if spec == "mqtt":
        return MqttSink(host=kw.get("host", "localhost"), port=kw.get("port", 1883),
                        qos=kw.get("qos", 0))
    if spec == "kafka":
        return KafkaSink(bootstrap=kw.get("bootstrap", "localhost:9092"),
                         topic=kw.get("topic", "energy.raw"))
    raise ValueError(f"невідомий вихід: {spec}")
