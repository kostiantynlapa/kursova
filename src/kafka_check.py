"""Перевірка властивостей шини Kafka на згенерованому потоці.

Зчитує тему з початку і перевіряє дві властивості, на яких тримаються
аргументи підрозділу 3.4: розподіл ключів по партиціях та збереження порядку
подій у межах одного вузла всередині партиції.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict

from kafka import KafkaConsumer, TopicPartition


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bootstrap", default="localhost:9092")
    ap.add_argument("--topic", default="energy.raw")
    ap.add_argument("--timeout-ms", type=int, default=15000)
    ap.add_argument("--out", default="../out/kafka_report.json")
    a = ap.parse_args()

    c = KafkaConsumer(bootstrap_servers=a.bootstrap, auto_offset_reset="earliest",
                      enable_auto_commit=False, consumer_timeout_ms=a.timeout_ms,
                      value_deserializer=lambda v: json.loads(v.decode()),
                      key_deserializer=lambda k: k.decode() if k else None)
    parts = c.partitions_for_topic(a.topic)
    tps = [TopicPartition(a.topic, p) for p in sorted(parts)]
    c.assign(tps)
    c.seek_to_beginning(*tps)

    per_part = defaultdict(int)
    dev_part = defaultdict(set)
    last_seq = {}
    order_violations = 0
    total = 0
    bytes_total = 0
    for msg in c:
        total += 1
        bytes_total += len(msg.value and json.dumps(msg.value).encode() or b"")
        per_part[msg.partition] += 1
        dev = msg.key
        dev_part[dev].add(msg.partition)
        s = msg.value["seq"]
        if dev in last_seq and s < last_seq[dev]:
            order_violations += 1
        last_seq[dev] = s
    c.close()

    multi = {d: sorted(p) for d, p in dev_part.items() if len(p) > 1}
    counts = sorted(per_part.values())
    rep = {"topic": a.topic, "partitions": len(tps), "messages": total,
           "messages_per_partition": dict(sorted(per_part.items())),
           "partition_min": counts[0] if counts else 0,
           "partition_max": counts[-1] if counts else 0,
           "imbalance_pct": round(100.0 * (counts[-1] - counts[0]) / counts[-1], 2)
           if counts and counts[-1] else None,
           "devices": len(dev_part),
           "devices_in_more_than_one_partition": len(multi),
           "seq_order_violations_within_partition": order_violations}
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(rep, fh, ensure_ascii=False, indent=2)
    print(json.dumps(rep, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
