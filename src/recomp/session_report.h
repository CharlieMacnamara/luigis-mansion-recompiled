#pragma once
// Session totals in the log (docs/RENDERING.md, "Memory use over time", Measuring). The four lines a
// normal quit writes (src/recomp/main.cpp: [pacing], [precache], [texpack], [mem]) are also written
// while the game runs, once a minute ([mem]: at every LM_MEM_LOG interval, from its sampler thread).
// A quit-time line alone is lost to a crash (a 37 minute playtest ended in SIGSEGV with none of them
// in the log) and the program ends with _Exit, so nothing runs afterwards; with the snapshot the last
// minute before any crash is already in the log.
//
// A snapshot keeps the function's text and adds " @<seconds>" after "session", so it reads
// "[pacing] session @600s: ..." and a grep for "session @" finds the snapshots while the quit line
// stays as it was. One format string per line then serves both call sites.

#include <cstdio>

namespace recomp {

// The text between "session" and ":": " @600s" while the game runs (atSeconds = seconds since the
// run started), "" at a normal quit (atSeconds < 0).
struct SessionAt {
    explicit SessionAt(double atSeconds = -1) {
        if (atSeconds >= 0) std::snprintf(buf, sizeof(buf), " @%.0fs", atSeconds);
        else buf[0] = 0;
    }
    const char* c_str() const { return buf; }
    char buf[24];
};

}  // namespace recomp
