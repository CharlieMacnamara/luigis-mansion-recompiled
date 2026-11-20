# Luigi's Mansion Recompiled — Roadmap

A source port in the style of [Dusklight](https://github.com/TwilitRealm/dusklight), built on
[Aurora](https://github.com/encounter/aurora). Base executable: **GLME01 (USA rev 0)**, with
the PAL Hidden Mansion ported in from **GLMP01 (PAL rev 0)**.

## How the project began

It began as a hand port of the decompiled game: lm-decomp (c347326, 2026-10-06) had about 18%
matched, so scenes had to be written by hand to get a picture on screen. It does not work that
way now: setup recompiles the player's own `main.dol` into C++ and compiles it into a game
module (docs/RECOMPILER.md, docs/SETUP.md), so no game function is hand-translated here; the
hand-written scene tree survives only as the Windows dev prototype `lmport` (docs/LINUX.md).

What exists today: [ENHANCEMENTS.md](ENHANCEMENTS.md) (PC features, per option),
[HIDDEN_MANSION.md](HIDDEN_MANSION.md) and [PAL_PARITY.md](PAL_PARITY.md) (the European game and
the PAL Hidden Mansion), [ACCURACY.md](ACCURACY.md) (hardware-accuracy research),
[UNUSED_CONTENT.md](UNUSED_CONTENT.md) (restored cut content).

## PC features
Status for the recompiled build: [ENHANCEMENTS.md](ENHANCEMENTS.md). Resolution and
widescreen (Hor+, 4:3 or edge-anchored HUD, widened camera culling), field of view and
frame interpolation (60 fps / display rate, game logic at 30 Hz) work.

- **High frame rate.** Keep the simulation at a fixed 30 Hz tick. Record matrices, camera,
  particles and UI each tick, and draw intermediate frames by interpolating between the last
  two ticks. Uses the same design as Dusklight's `src/dusk/interp` (CC0, usable as reference).
- **Arbitrary resolution.** Aurora renders at native output resolution. EFB copies and
  render-to-texture passes (the flashlight cone, the vacuum, ghost transparency, the Boolossus
  freeze, etc.) need to scale with it rather than assume 640×480.
- **Widescreen / ultrawide.** Hor+ projection fix in the camera. Anchor 2D/HUD elements to
  screen edges. Widen frustum culling and room visibility, since LM culls aggressively per
  room.
- **Faithful effects.** Indirect-texture distortion, TEV fog, per-room lighting, the flashlight
  and darkness model, ghost alpha, and the mirror/reflection rooms. Validate each one against
  Dolphin at native res.

## PAL Hidden Mansion

The differences are found and catalogued by diffing GLMP01 against GLME01 with the two
`symbols.txt` maps plus the disassembly (docs/HIDDEN_MANSION.md). Known PAL Hidden Mansion
differences: mirrored mansion, higher ghost HP and damage, changed money/gem behavior and
rankings, and Boo/boss changes. They ship as a selectable mode alongside the US Hidden Mansion:
E. Gadd's lab with both discs, otherwise F1 > Enhancements > *Hidden Mansion version*
(docs/HIDDEN_MANSION.md "Implementation in the port"). Each change is a behavioral port, not a
binary patch. Assets come from the user's own PAL dump only if a difference turns out to be
data-driven; otherwise from the US dump.

## Out of scope / rules
- No Nintendo assets or retail code in the repo, ever. Users supply their own dump.
- Nothing written here is submitted to lm-decomp (they prohibit AI-assisted contributions).
