// ESP32 firmware: elevator allocation unit.
//
// The ESP32 is the allocation algorithm of the shared class contract: the PC
// simulator sends the SimulationConfig once, then before each call one
// ElevatorState per car and the Request; the ESP32 answers with the Response
// (one JSON object per line, docs/protocol.md). It keeps its own model of the
// cars between messages. The logic lives in lib/allocator (shared with the PC
// emulator). Two transports carry the SAME line protocol:
//   * WiFi : TCP server on port 5000 (the assignment's link);
//   * USB  : the serial console (115200 baud), used for bring-up, tests and
//            timing measurements before the board is on a WiFi network.
// On the serial console every log line starts with "# " so the PC can tell
// logs apart from protocol replies.
//
// The loop never blocks: WiFi connection attempts time out and are retried in
// the background, and both transports are polled on every iteration.
#include <Arduino.h>
#include <WiFi.h>
#include <esp_system.h>
#include <esp_timer.h>

#include "dispatcher.h"
#include "wifi_config.h"

static const char* FIRMWARE_ID = "esp32-elevator-allocator/2.0";
static const uint16_t PORT = 5000;
static const uint32_t WIFI_ATTEMPT_MS = 15000;   // give up an attempt after this
static const uint32_t WIFI_RETRY_MS = 30000;     // then retry this often

#ifdef RGB_BUILTIN
static void led(bool on) { rgbLedWrite(RGB_BUILTIN, 0, on ? 24 : 0, 0); }
#else
static const int LED_PIN = 2;
static void led(bool on) { digitalWrite(LED_PIN, on ? HIGH : LOW); }
#endif

// Accumulates bytes into lines, dropping (and flagging) lines over MAX_LINE.
struct LineReader {
    String line;
    bool tooLong = false;

    // Returns true when a complete line is available in `out`.
    bool feed(char ch, String& out) {
        if (ch == '\r') return false;
        if (ch == '\n') {
            out = tooLong ? String("\x01") : line;  // \x01 = marker for "too long"
            line = "";
            tooLong = false;
            return true;
        }
        if (tooLong) return false;
        if (line.length() >= elev::MAX_LINE) {
            tooLong = true;
            line = "";
        } else {
            line += ch;
        }
        return false;
    }
};

// One algorithm instance for both transports: the building and the model of
// the cars survive a reconnection (the PC sends the same config again).
static elev::Dispatcher dispatcher;

static uint64_t clockUs() { return (uint64_t)esp_timer_get_time(); }

static String answer(String line) {
    if (line == "\x01") return "ERR line too long";
    line.trim();
    if (line.length() == 0) return "";  // blank line: keep-alive, no reply
    if (line == "WIFI") {               // link status (the boot message is easy to miss)
        // uptime and reset reason (esp_reset_reason_t: 1 power-on, 4 panic, 9 brownout...)
        String boot = " up " + String(millis() / 1000) + "s reset " + String((int)esp_reset_reason());
        if (WiFi.status() != WL_CONNECTED) return "WIFI down" + boot;
        return "WIFI " + WiFi.localIP().toString() + " " + String(PORT) + " rssi " + String(WiFi.RSSI()) + boot;
    }
    led(true);
    std::string reply = dispatcher.handleLine(std::string(line.c_str()), FIRMWARE_ID, clockUs);
    led(false);
    return String(reply.c_str());
}

// ------------------------------------------------------------------- WiFi
WiFiServer server(PORT);
WiFiClient client;
LineReader tcpReader;
bool serverStarted = false;
uint32_t wifiAttemptStart = 0;
uint32_t wifiNextAttempt = 0;
bool wifiAttempting = false;

static void wifiPoll() {
    uint32_t now = millis();
    if (WiFi.status() == WL_CONNECTED) {
        if (wifiAttempting || !serverStarted) {
            wifiAttempting = false;
            if (!serverStarted) {
                server.begin();
                server.setNoDelay(true);
                serverStarted = true;
            }
            Serial.printf("# WiFi connected to %s, IP = %s, port %u\n", WIFI_SSID,
                          WiFi.localIP().toString().c_str(), PORT);
        }
        return;
    }
    if (wifiAttempting && now - wifiAttemptStart > WIFI_ATTEMPT_MS) {
        wifiAttempting = false;
        WiFi.disconnect();
        wifiNextAttempt = now + WIFI_RETRY_MS;
        Serial.printf("# WiFi: cannot join \"%s\" (status %d); serial link still active, retry in %lus\n",
                      WIFI_SSID, (int)WiFi.status(), (unsigned long)(WIFI_RETRY_MS / 1000));
    }
    if (!wifiAttempting && (int32_t)(now - wifiNextAttempt) >= 0) {
        WiFi.mode(WIFI_STA);
        WiFi.setSleep(false);  // modem sleep adds ~100 ms to every reply (measured)
        WiFi.begin(WIFI_SSID, WIFI_PASSWORD, WIFI_CHANNEL);
        wifiAttempting = true;
        wifiAttemptStart = now;
        Serial.printf("# WiFi: joining \"%s\"...\n", WIFI_SSID);
    }
}

static void tcpPoll() {
    if (!serverStarted) return;
    if (!client || !client.connected()) {
        WiFiClient incoming = server.accept();
        if (incoming) {
            client = incoming;
            tcpReader = LineReader();
            Serial.println("# simulator connected over WiFi");
        }
        return;
    }
    String line;
    while (client.available()) {
        if (tcpReader.feed((char)client.read(), line)) {
            String reply = answer(line);
            if (reply.length()) {
                client.print(reply);
                client.print('\n');
            }
        }
    }
}

// ------------------------------------------------------------------ serial
LineReader serialReader;

static void serialPoll() {
    String line;
    while (Serial.available()) {
        if (serialReader.feed((char)Serial.read(), line)) {
            String reply = answer(line);
            if (reply.length()) {
                Serial.print(reply);
                Serial.print('\n');
            }
        }
    }
}

void setup() {
    // The USB serial RX buffer is 256 bytes by default: a multi-KB config line
    // overflowed it and arrived corrupted, found on the
    // real ESP32-S3. It must hold a whole message; this must precede begin().
    Serial.setRxBufferSize(elev::MAX_LINE + 1024);
    Serial.begin(115200);
#if ARDUINO_USB_CDC_ON_BOOT
    Serial.setTxTimeoutMs(0);  // native USB: never block if no host reads the console
#endif
#ifndef RGB_BUILTIN
    pinMode(LED_PIN, OUTPUT);
#endif
    led(false);
    delay(200);
    Serial.printf("# %s ready on serial; protocol: contract JSON lines, PING, STATS\n", FIRMWARE_ID);
}

void loop() {
    serialPoll();
    wifiPoll();
    tcpPoll();
    delay(1);
}
