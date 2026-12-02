// WiFi settings. The defaults are the Wokwi simulator network ("Wokwi-GUEST",
// open, channel 6). For a real board, copy wifi_secrets.example.h to
// wifi_secrets.h (git-ignored) and put your credentials there: they are then
// used instead and never committed.
#pragma once
#if __has_include("wifi_secrets.h")
#include "wifi_secrets.h"
#else
#define WIFI_SSID "Wokwi-GUEST"
#define WIFI_PASSWORD ""
#define WIFI_CHANNEL 6
#endif
