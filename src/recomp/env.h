#pragma once
// Test-aid environment switches: one parser for all of them. A value of "0" is off, so a launcher
// or a profile that exports LM_FOO=0 disables the aid instead of turning it on.
#include <cstdlib>

namespace recomp {

inline bool envFlag(const char* name) {
    const char* v = std::getenv(name);
    return v && *v && *v != '0';
}

inline int envInt(const char* name, int fallback) {
    const char* v = std::getenv(name);
    return v && *v ? std::atoi(v) : fallback;
}

inline float envFloat(const char* name, float fallback) {
    const char* v = std::getenv(name);
    return v && *v ? float(std::atof(v)) : fallback;
}

}  // namespace recomp
