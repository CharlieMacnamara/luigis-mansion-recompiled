// HLE: ARAM (16 MiB auxiliary memory) and the ARQ DMA queue. Transfers
// complete immediately; their callbacks are delivered as interrupts.
#include "recomp/audio.h"
#include "recomp/hle.h"
#include "recomp/runtime.h"
#include "recomp/sched.h"

#include <algorithm>
#include <cstring>
#include <vector>

namespace recomp {
namespace {

constexpr u32 kAramSize = 0x01000000;
constexpr u32 kAramBase = 0x4000;  // the first 16 KiB are reserved for the audio DSP
std::vector<u8> sAram(kAramSize);
u32 sAramTop = kAramBase;

// The console masks a DMA to the ARAM it targets and the copy completes (ar.c's __ARChecksize
// depends on that), so a guest request that leaves ARAM is clamped and reported once instead of
// ending the run on a guest bug the hardware survives.
u32 aramLength(u32 addr, u32 len) {
    if (!len) return 0;
    if (addr < kAramSize && len <= kAramSize - addr) return len;
    static bool sLogged = false;
    if (!sLogged) {
        sLogged = true;
        log("[ar] transfer %08X+%X leaves ARAM (%X bytes): clamped", addr, len, kAramSize);
    }
    return addr < kAramSize ? kAramSize - addr : 0;
}

// The main-memory side of the same transfer: hostp() places an address below the locked cache at
// `addr & kHostMemMask` (ctx.h), the same 24 bits the console's DMA register keeps, so a copy is
// clamped at the end of that window instead of wrapping into its start.
u32 memLength(u32 addr, u32 len) {
    if (!len) return 0;
    const u32 off = addr & kHostMemMask;
    if (len <= kHostMemSize - off) return len;
    static bool sLogged = false;
    if (!sLogged) {
        sLogged = true;
        log("[ar] transfer %08X+%X runs past the guest window: clamped", addr, len);
    }
    return kHostMemSize - off;
}

u8* aram(u32 addr) { return sAram.data() + addr; }

}  // namespace

// Read access for the audio DSP stand-in (src/recomp/audio_dsp.cpp).
const u8* audio::aramRead(u32 addr, u32 len) {
    if (addr >= kAramSize || len > kAramSize - addr) return nullptr;
    return sAram.data() + addr;
}

// ARInit hands back the user base (0x4000, ar.c) and the allocator state lives here: a second
// ARInit is a fresh audio heap (a re-created JKRAram), which must start at the base again rather
// than above the heaps the first one handed out.
HLE(ARInit) {
    sAramTop = kAramBase;
    c.r[3] = kAramBase;
}
HLE(ARGetBaseAddress) { c.r[3] = kAramBase; }
HLE(ARGetSize) { c.r[3] = kAramSize; }
// DMA moves whole 32-byte blocks, which is also the alignment the SDK asserts (ar.c ARAlloc).
// Out of ARAM returns 0: the console's release build hands back a pointer past the end, which
// only fails at the DMA that uses it.
HLE(ARAlloc) {
    const u64 end = u64(sAramTop) + ((u64(c.r[3]) + 31) & ~u64(31));
    if (end > kAramSize) {
        static bool sLogged = false;
        if (!sLogged) {
            sLogged = true;
            log("[ar] ARAlloc(%X) does not fit ARAM (%X bytes left at %08X)", c.r[3], kAramSize - sAramTop, sAramTop);
        }
        c.r[3] = 0;
        return;
    }
    c.r[3] = sAramTop;
    sAramTop = u32(end);
}
HLE(ARQInit) {}

// ARQPostRequest(request, owner, type, priority, source, dest, length, callback)
HLE(ARQPostRequest) {
    const u32 req = c.r[3], type = c.r[5], src = c.r[7], dst = c.r[8], len = c.r[9], cb = c.r[10];
    wr32(req + 0x00, 0);
    wr32(req + 0x04, c.r[4]);
    wr32(req + 0x08, type);
    wr32(req + 0x0C, c.r[6]);
    wr32(req + 0x10, src);
    wr32(req + 0x14, dst);
    wr32(req + 0x18, len);
    wr32(req + 0x1C, cb);
    // The request fields keep what the guest asked for; only the copy is bounded, to the ARAM
    // side and the main-memory side of the transfer.
    const u32 n = std::min(len, std::min(aramLength(type == 0 ? dst : src, len),
                                         memLength(type == 0 ? src : dst, len)));
    if (type == 0) {  // main memory -> ARAM
        if (n) std::memcpy(aram(dst), hostp(src), n);
    } else {  // ARAM -> main memory
        watchRange(dst, n, "ARQ");
        if (n) std::memcpy(hostp(dst), aram(src), n);
    }
    if (cb) sched::postIrq([req, cb](Ctx& ic) { guestCall(ic, cb, req); });
}

}  // namespace recomp
