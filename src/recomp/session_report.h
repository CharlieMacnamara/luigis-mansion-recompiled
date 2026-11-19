#pragma once
// Session totals in the log (docs/RENDERING.md, Measuring). The lines a normal quit writes
// (src/recomp/main.cpp) are also written once a minute while the game runs, because a crash skips
// the quit path and the program ends with _Exit: a 37 minute playtest died in SIGSEGV with none of
// them in the log. [mem] is the exception; it repeats on its own LM_MEM_LOG interval, from the
// sampler thread issue #43 keeps off the frame path.
//
// A snapshot keeps the line's text and adds " @<seconds>" after "session" ("[pacing] session @600s:"),
// so a grep for "session @" finds the snapshots and the quit form is unchanged.

#include <cstdio>

namespace recomp {

// The text between "session" and ":": " @600s" while the game runs (atSeconds = seconds of play,
// not since launch: the cold shader hold runs no frames), "" at a normal quit (atSeconds < 0).
struct SessionAt {
    explicit SessionAt(double atSeconds = -1) {
        if (atSeconds >= 0) std::snprintf(buf, sizeof(buf), " @%.0fs", atSeconds);
        else buf[0] = 0;
    }
    const char* c_str() const { return buf; }
    char buf[24];
};

}  // namespace recomp
