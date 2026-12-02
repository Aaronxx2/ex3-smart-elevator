// ESP32 emulator for the PC.
//
// Runs the very same allocator code as the firmware (../firmware/lib/allocator)
// behind the very same TCP line protocol, so the simulator cannot tell the
// difference between this program and a real ESP32 on the WiFi network.
//
// Build:  g++ -std=c++17 -O2 -I../firmware/lib/allocator esp_emulator.cpp
//             ../firmware/lib/allocator/allocator.cpp -o esp_emulator [-static -lws2_32 on Windows]
// Run:    esp_emulator [--port 5000] [--latency-ms 0] [--quiet]
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <thread>

#include "allocator.h"

#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
typedef SOCKET sock_t;
#define CLOSESOCK closesocket
static bool sockValid(sock_t s) { return s != INVALID_SOCKET; }
#else
#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <unistd.h>
typedef int sock_t;
#define CLOSESOCK close
static bool sockValid(sock_t s) { return s >= 0; }
#endif

static const char* FIRMWARE_ID = "esp32-elevator-allocator/1.0 (pc-emulator)";

static bool sendAll(sock_t s, const std::string& data) {
    size_t sent = 0;
    while (sent < data.size()) {
        int n = send(s, data.data() + sent, (int)(data.size() - sent), 0);
        if (n <= 0) return false;
        sent += (size_t)n;
    }
    return true;
}

static void serveClient(sock_t client, int latencyMs, bool quiet) {
    std::string buf;
    char chunk[4096];
    long handled = 0;
    bool discarding = false;  // inside an over-long line: drop bytes until '\n'
    while (true) {
        int n = recv(client, chunk, sizeof(chunk), 0);
        if (n <= 0) break;
        buf.append(chunk, (size_t)n);
        if (discarding) {
            size_t nl = buf.find('\n');
            if (nl == std::string::npos) {
                buf.clear();
                continue;
            }
            buf.erase(0, nl + 1);
            discarding = false;
        }
        if (buf.find('\n') == std::string::npos && buf.size() > elev::MAX_LINE) {
            buf.clear();
            discarding = true;
            if (!sendAll(client, "ERR line too long\n")) return;
            continue;
        }
        size_t pos;
        while ((pos = buf.find('\n')) != std::string::npos) {
            std::string line = buf.substr(0, pos);
            buf.erase(0, pos + 1);
            if (!line.empty() && line.back() == '\r') line.pop_back();
            if (line.empty()) continue;
            auto t0 = std::chrono::steady_clock::now();
            std::string reply = elev::handleLine(line, FIRMWARE_ID);
            long us = (long)std::chrono::duration_cast<std::chrono::microseconds>(
                          std::chrono::steady_clock::now() - t0).count();
            if (reply.rfind("ASSIGN", 0) == 0) reply += " " + std::to_string(us);
            if (latencyMs > 0) std::this_thread::sleep_for(std::chrono::milliseconds(latencyMs));
            if (!sendAll(client, reply + "\n")) return;
            ++handled;
            if (!quiet) std::printf("[esp] %-60.60s -> %s\n", line.c_str(), reply.c_str());
        }
    }
    std::printf("[esp] client disconnected after %ld messages\n", handled);
    std::fflush(stdout);
}

int main(int argc, char** argv) {
    int port = 5000, latencyMs = 0;
    bool quiet = false;
    for (int i = 1; i < argc; ++i) {
        if (!std::strcmp(argv[i], "--port") && i + 1 < argc) port = std::atoi(argv[++i]);
        else if (!std::strcmp(argv[i], "--latency-ms") && i + 1 < argc) latencyMs = std::atoi(argv[++i]);
        else if (!std::strcmp(argv[i], "--quiet")) quiet = true;
        else {
            std::printf("usage: %s [--port N] [--latency-ms N] [--quiet]\n", argv[0]);
            return 2;
        }
    }
#ifdef _WIN32
    WSADATA wsa;
    if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) {
        std::printf("WSAStartup failed\n");
        return 1;
    }
#endif
    sock_t srv = socket(AF_INET, SOCK_STREAM, 0);
    if (!sockValid(srv)) {
        std::printf("socket() failed\n");
        return 1;
    }
    int yes = 1;
    setsockopt(srv, SOL_SOCKET, SO_REUSEADDR, (const char*)&yes, sizeof(yes));
    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr.sin_port = htons((unsigned short)port);
    if (bind(srv, (sockaddr*)&addr, sizeof(addr)) != 0 || listen(srv, 4) != 0) {
        std::printf("cannot listen on 127.0.0.1:%d\n", port);
        return 1;
    }
    std::printf("[esp] %s listening on 127.0.0.1:%d\n", FIRMWARE_ID, port);
    std::fflush(stdout);
    while (true) {
        sock_t client = accept(srv, nullptr, nullptr);
        if (!sockValid(client)) continue;
#ifdef _WIN32
        DWORD idleMs = 120000;  // drop a silent client so the next one can connect
        setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, (const char*)&idleMs, sizeof(idleMs));
#else
        timeval idle{120, 0};
        setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, (const char*)&idle, sizeof(idle));
#endif
        std::printf("[esp] simulator connected\n");
        std::fflush(stdout);
        serveClient(client, latencyMs, quiet);
        CLOSESOCK(client);
    }
}
