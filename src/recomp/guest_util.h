#pragma once
// Small helpers for host code that calls guest functions from inside a hook (guest thread), and
// the guest memory model and layouts more than one hook has to know (one owner per fact).
#include "recomp/hle.h"
#include "recomp/version.h"

#include <atomic>
#include <bit>
#include <initializer_list>

namespace recomp::gu {

// Calls a guest function with integer arguments in r3.. and float arguments in f1..;
// the caller's registers (including the stack pointer) are left untouched. Returns r3.
inline u32 call(Ctx& c, u32 fn, std::initializer_list<u32> ints = {}, std::initializer_list<double> floats = {}) {
    const Ctx saved = c;
    int r = 3;
    for (u32 v : ints) c.r[r++] = v;
    int f = 1;
    for (double v : floats) {
        c.f[f] = v;
        c.ps1[f] = v;
        f++;
    }
    c.call(fn);
    const u32 result = c.r[3];
    c = saved;
    return result;
}

// Same, by symbol name (looked up once per call site through a static).
#define GU_SYM(name)                                     \
    ([]() -> ::recomp::u32 {                             \
        static const ::recomp::u32 a = ::recomp::guestSymbol(name); \
        return a;                                        \
    }())

inline float rdf(u32 a) { return std::bit_cast<float>(rd32(a)); }
inline void wrf(u32 a, float v) { wr32(a, std::bit_cast<u32>(v)); }

// Guest memory model (ctx.h). MEM1 is the game's 24 MiB arena at 0x80000000 (the 0xC... mirror
// is the same bytes). Above it, up to kHostWindowEnd, is the host window: memory the port makes
// for itself (hleAlloc's blocks, unused2's extraAlloc, the model viewer's heap). The window's
// first 16 KiB alias the 0xE0000000 locked cache in hostp(); the port parks GX objects there
// (hle_gx.cpp) but the game never allocates from it, so only inHostWindow() covers it.
constexpr u32 kMem1End = 0x80000000u + kMem1Size;
constexpr u32 kHostWindowEnd = 0x80000000u + kHostMemSize;
constexpr u32 kHleHeapBase = 0x81820000;    // runtime.cpp hleAlloc, the first host block
constexpr u32 kExtraAllocEnd = 0x81F00000;  // unused2.cpp kExtraEnd; early Luigi's copies follow

// A pointer into memory the game itself owns: inside MEM1. Every pointer the game keeps in its
// own tables names MEM1, so this is the test for "is this a live guest object".
inline bool inMem1(u32 a) { return a >= 0x80000000u && a < kMem1End; }
// MEM1, or the host-backed objects the port placed above it (hleAlloc, extraAlloc). For reading
// a block this side handed to the game, not for validating a pointer the game made.
inline bool inHostObjects(u32 a) { return inMem1(a) || (a >= kHleHeapBase && a < kExtraAllocEnd); }
// Anywhere the host window has bytes for a guest address: MEM1, the locked-cache alias, the
// port's own blocks. For "can I read/write here", never for "is this a guest object".
inline bool inHostWindow(u32 a) { return a >= 0x80000000u && a < kHostWindowEnd; }

// A buffer the game hands to a host transfer (DVD, CARD): main memory above the OS globals
// (0x80003100, the DOL's first section) or the host window above MEM1, never low memory. A failed
// game heap allocation leaves the pointer null, and hostp() would then carry file or card data
// over the OS globals: it zeroed the bus clock at 0x800000F8 in event01 up to 1.1
// (docs/SETUP.md, "Guest memory"). Refusals are logged once per session, not per call.
inline bool destOk(u32 buf, u32 size, const char* what, u32 lr) {
    const u64 end = u64(buf) + size;
    if ((buf >= 0x80003100u && end <= kMem1End) || (buf >= 0x81810000u && end <= kHostWindowEnd))
        return true;
    static std::atomic<u32> sRefused{0};
    if (sRefused.fetch_add(1) == 0)
        log("[hle] ERROR: %s of %X bytes at %08X refused (lr %08X): the guest buffer is outside guest "
            "memory (failed allocation?)", what, size, buf, lr);
    return false;
}

// The game camera's GX view matrix: lbl_803A3820 +0x18C, VOFF(0x18C, 0x198) on the European
// game, whose camera class gained a field. 12 floats, 3x4, the matrix fn_80057CFC/fn_80057E40
// load for the S3D lights and the one actor and stream draws place their geometry against.
inline u32 viewMatrix() { return VA(0x803A3820) + VOFF(0x18C, 0x198); }

// Character types, lbl_8033B590: 0x29C8 bytes = 382 entries of 0x1C. +0 model index into the
// model registry, +8 u16 flags (flag 8: drawn in the ghost layer, fn_80060E70), +0x10
// texture-set index, +0x14 s16 class, +0x18 name.
constexpr u32 kTypeStride = 0x1C, kTypeCount = 0x29C8 / 0x1C;
constexpr u32 kTypeModel = 0x00, kTypeFlags = 0x08, kTypeTexSet = 0x10, kTypeClass = 0x14,
              kTypeName = 0x18;
inline u32 typeTable() { return VA(0x8033B590); }
inline u32 typeEntry(u32 type) { return typeTable() + type * kTypeStride; }

}  // namespace recomp::gu
