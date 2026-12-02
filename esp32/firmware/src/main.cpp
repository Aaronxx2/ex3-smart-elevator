// ESP32 firmware: elevator allocation unit.
//
// The PC simulator connects over WiFi (TCP, port 5000) and sends one ALLOC
// line per elevator call; the ESP32 answers with the chosen car. The decision
// logic lives in lib/allocator (shared with the PC emulator).
//
// Hardware: any ESP32 dev board. The on-board LED blinks on every request.
// In the Wokwi simulator the board joins the "Wokwi-GUEST" network and
// wokwi.toml forwards localhost:5000 on the PC to the simulated ESP32.
#include <Arduino.h>
#include <WiFi.h>

#include "allocator.h"
#include "wifi_config.h"

static const char* FIRMWARE_ID = "esp32-elevator-allocator/1.0";
static const uint16_t PORT = 5000;
static const int LED_PIN = 2;

WiFiServer server(PORT);

static void connectWifi() {
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD, WIFI_CHANNEL);
    Serial.printf("Connecting to %s", WIFI_SSID);
    while (WiFi.status() != WL_CONNECTED) {
        delay(250);
        Serial.print('.');
    }
    Serial.printf("\nConnected, IP = %s, port %u\n", WiFi.localIP().toString().c_str(), PORT);
}

void setup() {
    Serial.begin(115200);
    pinMode(LED_PIN, OUTPUT);
    connectWifi();
    server.begin();
    server.setNoDelay(true);
}

void loop() {
    if (WiFi.status() != WL_CONNECTED) connectWifi();
    WiFiClient client = server.available();
    if (!client) {
        delay(5);
        return;
    }
    Serial.println("Simulator connected");
    String line;
    line.reserve(2048);
    bool tooLong = false;  // current line exceeded elev::MAX_LINE: drop it, answer ERR
    while (client.connected()) {
        while (client.available()) {
            char ch = (char)client.read();
            if (ch == '\n') {
                line.trim();
                if (tooLong) {
                    client.print("ERR line too long\n");
                    tooLong = false;
                } else if (line.length() > 0) {
                    digitalWrite(LED_PIN, HIGH);
                    uint32_t t0 = micros();
                    std::string reply = elev::handleLine(std::string(line.c_str()), FIRMWARE_ID);
                    uint32_t us = micros() - t0;
                    if (reply.rfind("ASSIGN", 0) == 0) reply += " " + std::to_string(us);
                    client.print(reply.c_str());
                    client.print('\n');
                    digitalWrite(LED_PIN, LOW);
                    Serial.printf("%s (%lu us)\n", reply.c_str(), (unsigned long)us);
                }
                line = "";
            } else if (!tooLong) {
                if (line.length() >= elev::MAX_LINE) {
                    tooLong = true;
                    line = "";
                } else {
                    line += ch;
                }
            }
        }
        delay(1);
    }
    client.stop();
    Serial.println("Simulator disconnected");
}
