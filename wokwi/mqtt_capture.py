"""Приймання потоку від моделі Wokwi на комп'ютері.

Запускати до старту симуляції. Префікс топіка має збігатися з тим, що
прописаний у прошивці.
"""

import json
import sys

import paho.mqtt.client as mqtt

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

TOPIC = "tv22-7f3a9c/iot/energy/#"      # той самий префікс, що в прошивці
OUT = "wokwi_stream.ndjson"
n = 0


def on_connect(c, u, f, rc, props=None):
    print(f"підключено rc={rc}, підписка {TOPIC}")
    c.subscribe(TOPIC, qos=1)


def on_message(c, u, msg):
    global n
    n += 1
    line = msg.payload.decode("utf-8", "replace")
    with open(OUT, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    rec = json.loads(line)
    print(f"{n:4d} {msg.topic} seq={rec['seq']} P={rec['power']} Вт "
          f"{len(msg.payload)} Б")


c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
c.on_connect, c.on_message = on_connect, on_message
c.connect("broker.hivemq.com", 1883, 60)
c.loop_forever()
