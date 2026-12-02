# Builds the ESP32 emulator with g++ (MinGW on Windows).
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$lib = Join-Path $here "..\firmware\lib\allocator"
g++ -std=c++17 -O2 -Wall -Wextra -I"$lib" "$here\esp_emulator.cpp" "$lib\allocator.cpp" -o "$here\esp_emulator.exe" -static -lws2_32
if ($LASTEXITCODE -eq 0) { Write-Host "built $here\esp_emulator.exe" }
