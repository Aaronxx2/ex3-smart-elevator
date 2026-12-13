// Minimal strict JSON reader for the contract messages (no dependency, no
// exceptions). Objects keep their keys in order; duplicate keys are refused.
#pragma once

#include <string>
#include <vector>

namespace elev {

struct Json {
    enum Type { Null, Bool, Number, String, Array, Object };
    Type type = Null;
    bool b = false;
    double num = 0.0;
    std::string str;
    std::vector<Json> items;          // Array elements, or Object values
    std::vector<std::string> keys;    // Object keys (same order as items)

    const Json* get(const char* key) const;
    bool isInteger() const;           // a Number with no fractional part
};

// Parses a whole document. Returns false and an error message on failure.
bool parseJson(const std::string& text, Json& out, std::string& err);

// Quoted, escaped JSON string.
std::string jsonString(const std::string& s);

}  // namespace elev
