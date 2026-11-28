// Вузол обліку споживання побутового приладу на ESP32.
// Курсова робота, Лапа Костянтин, ТВ-22.
//
// Канал напруги GPIO34 (ADC1_CH6), канал струму GPIO35 (ADC1_CH7). Обидва
// входи належать до ADC1, тому працюють одночасно з Wi-Fi, на відміну від
// ADC2, який радіомодуль займає собі.
//
// Вузол зчитує ADC з частотою 10 Гц, кожні 10 с обчислює діючі значення,
// активну потужність, приріст енергії, стан приладу та бітову маску алертів
// і публікує один рядок NDJSON у топік iot/energy/{home_id}/{device_id}.

#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <time.h>
#include <math.h>

static const char* WIFI_SSID = "Wokwi-GUEST";
static const char* WIFI_PASS = "";

static const char* MQTT_HOST = "broker.hivemq.com";
static const uint16_t MQTT_PORT = 1883;
// ЗАМІНИТИ на власний випадковий префікс перед запуском
static const char* TOPIC = "tv22-7f3a9c/iot/energy/home00001/plug00001";

static const char* HOME_ID = "home00001";
static const char* DEVICE_ID = "plug00001";
static const char* APPLIANCE_ID = "fridge";
static const uint8_t SCHEMA_V = 1;

static const int PIN_V = 34;        // ADC1_CH6, канал напруги
static const int PIN_I = 35;        // ADC1_CH7, канал струму
static const int PIN_LED = 2;
static const int ADC_MAX = 4095;    // 12 біт

// Повні шкали каналів узяті з запасом над порогами алертів: при V_FS = 250 В
// порушення V > 250 В маскується насиченням ADC і не виявляється.
static const float V_FS = 300.0f;   // повна шкала каналу напруги, В
static const float I_FS = 20.0f;    // повна шкала каналу струму, А
static const float PF_NOM = 0.95f;  // коефіцієнт потужності, якщо не вимірюється

static const uint32_t SAMPLE_MS  = 100;    // 10 Гц
static const uint32_t PUBLISH_MS = 10000;  // 1 повідомлення / 10 с

// Пороги алертів для розетки 230 В / 16 А
static const float V_MIN = 200.0f, V_MAX = 250.0f;
static const float I_MAX = 16.0f,  P_MAX = 3680.0f;

// Пороги станів приладу, Вт
static const float P_OFF_MAX = 1.0f, P_STANDBY_MAX = 15.0f, P_PEAK_MIN = 1500.0f;

// Кільцевий буфер на час недоступності брокера
static const uint8_t BUF_N = 12;
static char ringBuf[BUF_N][320];
static uint8_t ringHead = 0, ringCount = 0;

WiFiClient net;
PubSubClient mqtt(net);

double sumVsq = 0, sumIsq = 0;
uint32_t nSamples = 0;
double energyWh = 0.0;
uint32_t seq = 0;
uint32_t tSample = 0, tPublish = 0;

void connectWiFi() {
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  while (WiFi.status() != WL_CONNECTED) { delay(250); }
  configTime(0, 0, "pool.ntp.org");
}

void connectMqtt() {
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  String cid = String("esp32-") + DEVICE_ID + "-" + String((uint32_t)esp_random(), HEX);
  for (int i = 0; i < 5 && !mqtt.connected(); i++) {
    if (mqtt.connect(cid.c_str())) break;
    delay(1000);
  }
}

int64_t nowMs() {
  time_t s = time(nullptr);
  if (s < 1600000000) return (int64_t)millis();   // NTP ще не відповів
  return (int64_t)s * 1000 + (millis() % 1000);
}

uint8_t classifyState(float p) {
  if (p < P_OFF_MAX)     return 0;    // off
  if (p < P_STANDBY_MAX) return 1;    // standby
  if (p < P_PEAK_MIN)    return 2;    // active
  return 3;                           // peak
}

uint8_t checkAlerts(float v, float i, float p) {
  uint8_t a = 0;
  if (v < V_MIN) a |= 0x01;
  if (v > V_MAX) a |= 0x02;
  if (i > I_MAX) a |= 0x04;
  if (p > P_MAX) a |= 0x08;
  return a;
}

void bufferPush(const char* line) {
  strncpy(ringBuf[ringHead], line, sizeof(ringBuf[0]) - 1);
  ringBuf[ringHead][sizeof(ringBuf[0]) - 1] = '\0';
  ringHead = (ringHead + 1) % BUF_N;
  if (ringCount < BUF_N) ringCount++;
}

void bufferFlush() {
  while (ringCount > 0 && mqtt.connected()) {
    uint8_t idx = (ringHead + BUF_N - ringCount) % BUF_N;
    if (!mqtt.publish(TOPIC, ringBuf[idx])) break;
    ringCount--;
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_LED, OUTPUT);
  analogReadResolution(12);
  connectWiFi();
  connectMqtt();
  tSample = tPublish = millis();
}

void loop() {
  uint32_t now = millis();

  if (now - tSample >= SAMPLE_MS) {
    tSample = now;
    float v = analogRead(PIN_V) * V_FS / ADC_MAX;
    float i = analogRead(PIN_I) * I_FS / ADC_MAX;
    sumVsq += (double)v * v;
    sumIsq += (double)i * i;
    nSamples++;
  }

  if (now - tPublish >= PUBLISH_MS && nSamples > 0) {
    float dtH = (now - tPublish) / 3600000.0f;
    tPublish = now;

    float vrms = sqrt(sumVsq / nSamples);
    float irms = sqrt(sumIsq / nSamples);
    float p = vrms * irms * PF_NOM;
    energyWh += p * dtH;
    sumVsq = sumIsq = 0; nSamples = 0;
    seq++;

    uint8_t st = classifyState(p);
    digitalWrite(PIN_LED, st >= 2 ? HIGH : LOW);

    StaticJsonDocument<320> doc;
    doc["schema_v"]     = SCHEMA_V;
    doc["home_id"]      = HOME_ID;
    doc["device_id"]    = DEVICE_ID;
    doc["appliance_id"] = APPLIANCE_ID;
    doc["ts"]           = nowMs();
    doc["seq"]          = seq;
    doc["voltage"]      = roundf(vrms * 100) / 100.0f;
    doc["current"]      = roundf(irms * 1000) / 1000.0f;
    doc["power"]        = roundf(p * 10) / 10.0f;
    doc["pf"]           = PF_NOM;
    doc["energy"]       = roundf(energyWh * 1000) / 1000.0;
    doc["state"]        = st;
    doc["alerts"]       = checkAlerts(vrms, irms, p);
    doc["rssi"]         = WiFi.RSSI();

    char buf[320];
    size_t n = serializeJson(doc, buf, sizeof(buf));

    // один рядок NDJSON у Serial Monitor: це і є набір даних для роботи
    Serial.println(buf);

    if (!mqtt.connected()) connectMqtt();
    bool ok = mqtt.connected() && mqtt.publish(TOPIC, buf, n);
    if (!ok) bufferPush(buf); else bufferFlush();
    Serial.printf("# seq=%u bytes=%u publish=%s buffered=%u\n",
                  seq, (unsigned)n, ok ? "ok" : "fail", (unsigned)ringCount);
  }

  mqtt.loop();
}
