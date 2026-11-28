"""Підписник MQTT: приймає потік генератора і рахує те, що реально дійшло."""

from __future__ import annotations

import argparse
import json
import sys
import time

import paho.mqtt.client as mqtt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--topic", default="iot/energy/#")
    ap.add_argument("--qos", type=int, default=1)
    ap.add_argument("--seconds", type=float, default=130.0)
    ap.add_argument("--out", default="../out/mqtt_received.ndjson")
    ap.add_argument("--report", default="../out/mqtt_report.json")
    a = ap.parse_args()

    state = {"n": 0, "bytes": 0, "devices": set(), "first": None, "last": None,
             "topics": set()}
    fh = open(a.out, "w", encoding="utf-8", newline="\n")

    def on_connect(c, u, f, rc, props=None):
        print(f"підключено rc={rc}, підписка {a.topic}", flush=True)
        c.subscribe(a.topic, qos=a.qos)

    def on_message(c, u, msg):
        state["n"] += 1
        state["bytes"] += len(msg.payload) + len(msg.topic.encode())
        now = time.time()
        state["first"] = state["first"] or now
        state["last"] = now
        state["topics"].add(msg.topic)
        try:
            ev = json.loads(msg.payload.decode("utf-8"))
            state["devices"].add(ev["device_id"])
            fh.write(json.dumps(ev, separators=(",", ":"), ensure_ascii=False) + "\n")
        except Exception as exc:
            print("нерозібране повідомлення:", exc, flush=True)

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="kursova-sub")
    c.on_connect, c.on_message = on_connect, on_message
    c.connect(a.host, a.port, 60)
    c.loop_start()
    t0 = time.time()
    while time.time() - t0 < a.seconds:
        time.sleep(0.5)
    c.loop_stop()
    c.disconnect()
    fh.close()
    rep = {"received": state["n"], "bytes": state["bytes"],
           "devices": len(state["devices"]), "topics": sorted(state["topics"])[:8],
           "topics_total": len(state["topics"]),
           "window_s": round((state["last"] or t0) - (state["first"] or t0), 2),
           "bytes_per_message": round(state["bytes"] / state["n"], 1) if state["n"] else None,
           "qos": a.qos, "broker": f"{a.host}:{a.port}"}
    with open(a.report, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)
    print(json.dumps(rep, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
