# Linux / macOS build of the ESP32 emulator (on Windows use build.ps1).
LIB = ../firmware/lib/allocator
SRC = $(LIB)/json.cpp $(LIB)/contract.cpp $(LIB)/car.cpp $(LIB)/dispatcher.cpp

esp_emulator: esp_emulator.cpp $(SRC) $(wildcard $(LIB)/*.h)
	g++ -std=c++17 -O2 -ffp-contract=off -Wall -Wextra -I$(LIB) esp_emulator.cpp $(SRC) -o $@ -lpthread
