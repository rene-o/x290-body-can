// X290 body CAN logger — LISTEN-ONLY.
//
// Records the Fiat Ducato / Citroën Jumper / Peugeot Boxer (X290) body CAN bus with an ESP32's built-in
// TWAI controller. The controller runs in TWAI_MODE_LISTEN_ONLY: it never transmits, not even an ACK or
// an error frame, so it cannot disturb the vehicle.
//
// Bit rate is found by listening: 50 kbit/s first (the X290 body bus), then 500, 250, 125. The first rate
// that delivers frames within 2 s is kept until reboot.
//
// Wiring (3.3 V transceiver such as SN65HVD230; leave its 120 Ω terminator OFF — the bus is already terminated):
//   ESP32 (e.g. NodeMCU-32S): CTX -> GPIO19, CRX -> GPIO18
//   ESP32-S3:                 CTX -> GPIO1,  CRX -> GPIO2   (not GPIO43/44: the boot ROM prints on GPIO43)
//   Transceiver CANH/CANL -> OBD socket pin 6 (CAN-H) / pin 14 (CAN-L), GND -> OBD pin 4/5.
//
// Output, one line each (same format on USB serial and on TCP port 2323, one client):
//   F,<ms>,<id hex>[X],<dlc>,<data hex>   frame (X suffix = 29-bit extended ID)
//   M,<ms>,<label>                         mark sent from the phone page (for marked tests)
//   S,<ms>,key=value,...                   status every 5 s
// Web (port 80, Wi-Fi only): "/" mark buttons, /ids (every ID seen with count and last data), /health (JSON).
// tools/record.py turns this stream into daily CSV files.
#include <ArduinoOTA.h>
#include <WebServer.h>
#include <WiFi.h>
#include "driver/twai.h"
#include "secrets.h"

static const char FW_VERSION[] = "1.0.0";
static const char HOSTNAME[] = "x290-canlog";

#if CONFIG_IDF_TARGET_ESP32S3
static const gpio_num_t TX_PIN = GPIO_NUM_1;   // never driven: listen-only
static const gpio_num_t RX_PIN = GPIO_NUM_2;
#else
static const gpio_num_t TX_PIN = GPIO_NUM_19;  // never driven: listen-only
static const gpio_num_t RX_PIN = GPIO_NUM_18;
#endif

struct Frame {
  uint32_t ms;
  uint32_t id;  // bit 31 = extended
  uint8_t dlc;
  uint8_t data[8];
};

static const uint16_t RING = 3072;  // ~1.5 s of a busy 500 kbit/s bus while the reader is away
static Frame *ring = nullptr;
static volatile uint32_t head = 0, tail = 0, dropped = 0, frames = 0;
static portMUX_TYPE ringMux = portMUX_INITIALIZER_UNLOCKED;

struct Seen { uint32_t id; uint32_t count; uint8_t dlc; uint8_t data[8]; };
static const uint16_t MAX_IDS = 256;
static Seen seen[MAX_IDS];
static uint16_t nSeen = 0;

static const uint16_t RATES[] = {50, 500, 250, 125};
static volatile uint16_t rateK = 0;   // 0 = still searching
static volatile bool locked = false;
static volatile bool driverUp = false;
static volatile bool otaBusy = false;
static volatile uint16_t lockFrames = 0;
static volatile uint16_t startFailedAt = 0;

static const bool WIFI_ON = WIFI_SSID[0] != 0;
WebServer server(80);
WiFiServer stream(2323);
WiFiClient client;

static twai_timing_config_t timingFor(uint16_t k) {
  switch (k) {
    case 250: return TWAI_TIMING_CONFIG_250KBITS();
    case 125: return TWAI_TIMING_CONFIG_125KBITS();
    case 50: return TWAI_TIMING_CONFIG_50KBITS();
    default: return TWAI_TIMING_CONFIG_500KBITS();
  }
}

static bool startDriver(uint16_t k) {
  if (driverUp) { twai_stop(); twai_driver_uninstall(); driverUp = false; }
  twai_general_config_t g = TWAI_GENERAL_CONFIG_DEFAULT(TX_PIN, RX_PIN, TWAI_MODE_LISTEN_ONLY);
  g.rx_queue_len = 256;
  twai_timing_config_t t = timingFor(k);
  twai_filter_config_t f = TWAI_FILTER_CONFIG_ACCEPT_ALL();
  if (twai_driver_install(&g, &t, &f) != ESP_OK) return false;
  if (twai_start() != ESP_OK) { twai_driver_uninstall(); return false; }
  driverUp = true;
  rateK = k;
  return true;
}

static void remember(const twai_message_t &m, uint32_t id) {
  for (uint16_t i = 0; i < nSeen; i++)
    if (seen[i].id == id) { seen[i].count++; seen[i].dlc = m.data_length_code; memcpy(seen[i].data, m.data, 8); return; }
  if (nSeen < MAX_IDS) { seen[nSeen] = {id, 1, m.data_length_code, {0}}; memcpy(seen[nSeen].data, m.data, 8); nSeen++; }
}

// Bit-rate search. Runs only inside rxTask, the sole owner of the TWAI driver, so the driver is never
// uninstalled while a twai_receive() is waiting on it (doing it from loop() crash-loops).
static uint8_t searchIdx = 0;
static uint32_t searchStart = 0, searchFrames0 = 0;
static void searchRate() {
  if (locked) return;
  if (!driverUp || millis() - searchStart >= 2000) {
    if (driverUp && frames - searchFrames0 >= 10) {
      lockFrames = (uint16_t)min<uint32_t>(frames - searchFrames0, 65535);
      locked = true;
      return;
    }
    uint16_t k = RATES[searchIdx];
    searchIdx = (searchIdx + 1) % (sizeof RATES / sizeof RATES[0]);
    if (!startDriver(k)) startFailedAt = k;
    searchStart = millis();
    searchFrames0 = frames;
  }
}

static void rxTask(void *) {
  for (;;) {
    searchRate();
    if (!driverUp) { vTaskDelay(pdMS_TO_TICKS(20)); continue; }
    twai_message_t m;
    if (twai_receive(&m, pdMS_TO_TICKS(50)) != ESP_OK) continue;
    uint32_t id = m.identifier | (m.extd ? 0x80000000u : 0);
    portENTER_CRITICAL(&ringMux);
    frames++;
    remember(m, id);
    Frame &fr = ring[head % RING];
    fr.ms = millis(); fr.id = id; fr.dlc = m.data_length_code; memcpy(fr.data, m.data, 8);
    head++;
    if (head - tail > RING) { tail = head - RING; dropped++; }
    portEXIT_CRITICAL(&ringMux);
  }
}

// USB serial never blocks: when the host is not reading, lines are dropped and counted.
static uint32_t usbDropped = 0;
static void usbWrite(const char *s, size_t n) {
  if (Serial && Serial.availableForWrite() >= (int)n) Serial.write((const uint8_t *)s, n);
  else usbDropped++;
}
static bool tcpUp() { return client && client.connected(); }
static void sendChunk(const char *s, size_t n) {
  if (tcpUp()) client.write((const uint8_t *)s, n);
  usbWrite(s, n);
}
static void sendLine(const char *s) { sendChunk(s, strlen(s)); }

static void pumpStream() {
  if (WIFI_ON && !tcpUp()) {
    WiFiClient c = stream.accept();
    if (c) { client = c; client.setNoDelay(false); }
  }
  static char out[1400];
  size_t n = 0;
  while (true) {
    Frame fr;
    portENTER_CRITICAL(&ringMux);
    bool have = tail != head;
    if (have) { fr = ring[tail % RING]; tail++; }
    portEXIT_CRITICAL(&ringMux);
    if (!have) break;
    n += snprintf(out + n, sizeof out - n, "F,%lu,%lX%s,%u,", (unsigned long)fr.ms, (unsigned long)(fr.id & 0x1FFFFFFF),
                  (fr.id & 0x80000000u) ? "X" : "", fr.dlc);
    for (int i = 0; i < fr.dlc && i < 8; i++) n += snprintf(out + n, sizeof out - n, "%02X", fr.data[i]);
    out[n++] = '\n';
    if (n > sizeof out - 48) { sendChunk(out, n); n = 0; }
  }
  if (n) sendChunk(out, n);
}

static void status() {
  static uint32_t last = 0, lastFrames = 0;
  if (millis() - last < 5000) return;
  uint32_t dt = millis() - last;
  last = millis();
  twai_status_info_t s = {};
  if (driverUp && locked) twai_get_status_info(&s);
  char line[220];
  snprintf(line, sizeof line,
           "S,%lu,fw=%s,mode=listen_only,rate=%u,locked=%d,frames=%lu,fps=%lu,ids=%u,dropped=%lu,missed=%lu,overrun=%lu,bus_err=%lu,usb_dropped=%lu\n",
           (unsigned long)millis(), FW_VERSION, rateK, locked ? 1 : 0, (unsigned long)frames,
           (unsigned long)((frames - lastFrames) * 1000 / (dt ? dt : 1)), nSeen, (unsigned long)dropped,
           (unsigned long)s.rx_missed_count, (unsigned long)s.rx_overrun_count, (unsigned long)s.bus_error_count,
           (unsigned long)usbDropped);
  lastFrames = frames;
  sendLine(line);
}

// Phone page: tap a button the moment you do something in the van; the mark lands in the stream,
// so the survey tool can match it against bits that flipped at that time.
static const char PAGE[] PROGMEM = R"HTML(<!doctype html><html><head><meta name=viewport content="width=device-width,initial-scale=1">
<title>CAN marks</title><style>body{font-family:sans-serif;margin:12px;background:#111;color:#eee}
button{width:48%;height:64px;margin:1%;font-size:18px;border-radius:10px;border:0;background:#2a6;color:#fff}
#s{margin:8px 0;font-size:15px}</style></head><body><h3>CAN marks</h3><div id=s>tap when it happens</div>
<div id=b></div><p><input id=c placeholder="own note" style="width:70%;height:36px"><button style="width:26%;height:40px" onclick="m(c.value)">mark</button></p>
<p><a href="/ids" style="color:#8cf">seen IDs</a></p><script>
const L=["ignition on","engine start","reverse in","reverse out","left indicator","right indicator","hazards",
"door open","door closed","lights on","lights off","engine off","ignition off"];
L.forEach(t=>{const e=document.createElement('button');e.textContent=t;e.onclick=()=>m(t);b.appendChild(e)});
function m(t){if(!t)return;fetch('/mark?l='+encodeURIComponent(t)).then(r=>r.text()).then(x=>s.textContent=x).catch(()=>s.textContent='not sent!')}
</script></body></html>)HTML";

static void routes() {
  server.on("/", HTTP_GET, []() { server.send_P(200, "text/html", PAGE); });
  server.on("/mark", HTTP_GET, []() {
    String l = server.arg("l");
    l.replace(",", " "); l.replace("\n", " ");
    l = l.substring(0, 60);
    char line[96];
    snprintf(line, sizeof line, "M,%lu,%s\n", (unsigned long)millis(), l.c_str());
    sendLine(line);
    server.send(200, "text/plain", String(tcpUp() ? "marked: " : "marked (no TCP reader; USB only): ") + l);
  });
  server.on("/ids", HTTP_GET, []() {
    String o;
    o.reserve(nSeen * 40 + 120);
    o += "rate " + String(rateK) + " kbit/s" + (locked ? "" : " (searching)") + ", frames " + String(frames) + ", ids " + String(nSeen) + "\n";
    for (uint16_t i = 0; i < nSeen; i++) {
      char l[64];
      portENTER_CRITICAL(&ringMux);
      Seen e = seen[i];
      portEXIT_CRITICAL(&ringMux);
      int n = snprintf(l, sizeof l, "%lX%s %lu ", (unsigned long)(e.id & 0x1FFFFFFF), (e.id & 0x80000000u) ? "X" : "", (unsigned long)e.count);
      for (int j = 0; j < e.dlc && j < 8; j++) n += snprintf(l + n, sizeof l - n, "%02X", e.data[j]);
      o += l; o += "\n";
    }
    server.send(200, "text/plain", o);
  });
  server.on("/health", HTTP_GET, []() {
    char j[200];
    snprintf(j, sizeof j, "{\"fw\":\"%s\",\"mode\":\"listen_only\",\"rate\":%u,\"locked\":%s,\"frames\":%lu,\"ids\":%u,\"dropped\":%lu,\"reader\":%s}",
             FW_VERSION, rateK, locked ? "true" : "false", (unsigned long)frames, nSeen, (unsigned long)dropped,
             tcpUp() ? "true" : "false");
    server.send(200, "application/json", j);
  });
}

void setup() {
#if ARDUINO_USB_CDC_ON_BOOT
  Serial.setTxTimeoutMs(0);  // native USB: never wait for a host that is not reading
#endif
  Serial.begin(115200);
  ring = (Frame *)malloc(sizeof(Frame) * RING);
  if (WIFI_ON) {
    WiFi.setHostname(HOSTNAME);
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    ArduinoOTA.setHostname(HOSTNAME);
    ArduinoOTA.setPassword(OTA_PASSWORD);
    ArduinoOTA.onStart([]() { otaBusy = true; if (client) client.stop(); });
    ArduinoOTA.onError([](ota_error_t) { otaBusy = false; });
    ArduinoOTA.begin();
    routes();
    server.begin();
    stream.begin();
  }
  if (!ring) { Serial.println("S,0,error=no memory for ring"); return; }
  xTaskCreatePinnedToCore(rxTask, "canrx", 4096, nullptr, 5, nullptr, 1);
}

void loop() {
  if (WIFI_ON) {
    ArduinoOTA.handle();
    server.handleClient();
  }
  if (otaBusy || !ring) return;
  char line[80];
  if (lockFrames) { snprintf(line, sizeof line, "S,%lu,bit_rate=%u,lock_frames=%u\n", millis(), rateK, lockFrames); sendLine(line); lockFrames = 0; }
  if (startFailedAt) { snprintf(line, sizeof line, "S,%lu,driver_start_failed=%u\n", millis(), startFailedAt); sendLine(line); startFailedAt = 0; }
  pumpStream();
  status();
  delay(2);
}
