"""Командний інтерфейс генератора потоку даних.

Приклади:
  python main.py --devices 5 --duration 86400 --out ../out/L1.ndjson
  python main.py --devices 500 --duration 3600 --sink parquet:zstd --out ../out/L2.parquet
  python main.py --devices 5 --duration 300 --rate realtime --sink mqtt
  python main.py --devices 50000 --duration 60 --fast --sink null
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from generator import GenConfig, StreamGenerator
from rates import Pacer
import sinks as sinks_mod


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Генератор потоку даних вузлів обліку")
    p.add_argument("--devices", type=int, default=5, help="кількість приладів у парку")
    p.add_argument("--duration", type=float, default=600.0,
                   help="тривалість модельного часу, с")
    p.add_argument("--period", type=float, default=10.0,
                   help="період публікації одного вузла, с")
    p.add_argument("--adc-hz", type=float, default=10.0, help="частота зчитування ADC")
    p.add_argument("--fast", action="store_true",
                   help="одна точка на інтервал замість інтегрування на adc-hz")
    p.add_argument("--seed", type=int, default=8, help="зерно генератора (варіант 8)")
    p.add_argument("--park", default=None,
                   help="явний перелік типів приладів через кому, напр. "
                        "fridge,kettle,washer,tv,pc")
    p.add_argument("--rate", choices=Pacer.MODES, default="max",
                   help="режим швидкості: realtime, accel, max")
    p.add_argument("--speed", type=float, default=1000.0,
                   help="множник прискорення для --rate accel")
    p.add_argument("--sink", default="ndjson",
                   help="null, serde, ndjson, ndjson.gz, parquet[:codec], mqtt, kafka")
    p.add_argument("--out", default="../out/stream.ndjson", help="файл виходу")
    p.add_argument("--mqtt-host", default="localhost")
    p.add_argument("--mqtt-qos", type=int, default=0)
    p.add_argument("--kafka", default="localhost:9092")
    p.add_argument("--topic", default="energy.raw")
    p.add_argument("--loss", type=float, default=0.0, help="частка втрачених подій")
    p.add_argument("--dup", type=float, default=0.0, help="частка дублікатів")
    p.add_argument("--late", type=float, default=0.0, help="частка позачергових подій")
    p.add_argument("--late-delay", type=float, default=45.0,
                   help="середня затримка позачергової події, с")
    p.add_argument("--null", type=float, default=0.0, help="частка подій із пропусками")
    p.add_argument("--anomaly", type=float, default=0.0, help="частка фізичних аномалій")
    p.add_argument("--adaptive", action="store_true",
                   help="рідша публікація в станах off і standby")
    p.add_argument("--idle-every", type=int, default=6,
                   help="у спокої публікувати кожен K-й інтервал")
    p.add_argument("--keep-delays", action="store_true",
                   help="зберігати затримки доставки для гістограми")
    p.add_argument("--delays-out", default=None, help="файл із затримками доставки, CSV")
    p.add_argument("--metrics-out", default=None, help="файл із метриками прогону, JSON")
    p.add_argument("--quiet", action="store_true")
    return p


def run(args) -> dict:
    cfg = GenConfig(
        n_devices=args.devices, duration_s=args.duration, period_s=args.period,
        adc_hz=args.adc_hz, hifi=not args.fast, seed=args.seed,
        loss=args.loss, dup=args.dup, late=args.late, late_delay_s=args.late_delay,
        null=args.null, anomaly=args.anomaly,
        adaptive=args.adaptive, idle_every=args.idle_every,
    )
    # у режимах із витримкою часу блок зводиться до одного періоду, інакше
    # події виходили б пачками раз на tick_block * period секунд
    if args.rate != "max":
        cfg.tick_block = 1
    kinds = [k.strip() for k in args.park.split(",")] if args.park else None
    gen = StreamGenerator(cfg, kinds=kinds)
    gen.stats.keep_delays = args.keep_delays

    sink = sinks_mod.build_sink(
        args.sink, path=args.out, host=args.mqtt_host, qos=args.mqtt_qos,
        bootstrap=args.kafka, topic=args.topic,
    )
    pacer = Pacer(args.rate, args.speed)

    t0 = time.perf_counter()
    for model_t, batch in gen.iter_batches():
        pacer.wait_until(model_t)
        if batch:
            sink.write(batch)
    sink.close()
    wall = time.perf_counter() - t0

    st = gen.stats
    res = {
        "config": {
            "devices": args.devices, "duration_s": args.duration,
            "period_s": args.period, "hifi": not args.fast, "seed": args.seed,
            "sink": args.sink, "rate": args.rate, "park": args.park,
            "adaptive": args.adaptive, "idle_every": args.idle_every,
            "defects": {"loss": args.loss, "dup": args.dup, "late": args.late,
                        "null": args.null, "anomaly": args.anomaly},
        },
        "stats": st.as_dict(),
        "sink": sink.summary(),
        "pacer": pacer.summary(args.duration),
        "wall_time_s": round(wall, 3),
        "events_per_s": round(st.events_emitted / wall, 1) if wall > 0 else None,
        "bytes_per_s": round(sink.bytes / wall, 1) if wall > 0 and sink.bytes else None,
    }
    if sink.count:
        res["bytes_per_event"] = round(sink.bytes / sink.count, 2) if sink.bytes else None

    if args.keep_delays and args.delays_out:
        with open(args.delays_out, "w", encoding="utf-8") as fh:
            fh.write("delay_ms\n")
            fh.writelines(f"{d:.1f}\n" for d in st.delays_ms)
        res["delays_out"] = args.delays_out
    if args.metrics_out:
        with open(args.metrics_out, "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=2)
    if not args.quiet:
        json.dump(res, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
    return res


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    run(build_parser().parse_args())
