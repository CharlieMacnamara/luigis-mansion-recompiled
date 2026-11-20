# The hand-port prototype (`src/game/`)

`src/game/` is not part of the product. It holds the hand-written scene tree, the ported system
and asset helpers, and the dev viewers (`boot_scene`, `title_scene`, `map_viewer`, `model_viewer`)
of `lmport`, the older Windows prototype; `CMakeLists.txt:87-88` compiles `src/game/*.cpp` into
that target only, and `LuigisMansionRecomp` links `src/recomp/` and `src/setup/` plus a few
`src/port/` helpers, never this tree.

The product does not hand-translate game functions. First-run setup recompiles the player's own
`main.dol` into the game module (docs/RECOMPILER.md, docs/SETUP.md). New behaviour is a hook or
HLE implementation on the host side, under `src/recomp/` (`tools/recomp/hooks.txt`, `HLE(name)`,
`callOriginal`); docs/ENHANCEMENTS.md describes how each option is built.

Build the prototype on Windows with `powershell -ExecutionPolicy Bypass -File tools\build.ps1
-Target lmport`, then run `build\windows-clang\lmport.exe` from that directory: like the product,
it opens `orig/GLME01.iso` (or `--disc <path>`). `python tools/tu_status.py` still reports how much
of the game has no ported source; the `[unported]` lines are its runtime ledger.
