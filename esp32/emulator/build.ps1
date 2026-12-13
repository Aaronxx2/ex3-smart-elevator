# Builds the ESP32 emulator with g++ (MinGW on Windows).
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$lib = Join-Path $here "..\firmware\lib\allocator"
g++ -std=c++17 -O2 -ffp-contract=off -Wall -Wextra -I"$lib" "$here\esp_emulator.cpp" "$lib\json.cpp" "$lib\contract.cpp" "$lib\car.cpp" "$lib\dispatcher.cpp" -o "$here\esp_emulator.exe" -static -lws2_32
if ($LASTEXITCODE -eq 0) { Write-Host "built $here\esp_emulator.exe" }
