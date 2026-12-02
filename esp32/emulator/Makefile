# Linux / macOS build of the ESP32 emulator (on Windows use build.ps1).
LIB = ../firmware/lib/allocator
esp_emulator: esp_emulator.cpp $(LIB)/allocator.cpp $(LIB)/allocator.h
	g++ -std=c++17 -O2 -Wall -Wextra -I$(LIB) esp_emulator.cpp $(LIB)/allocator.cpp -o $@ -lpthread
