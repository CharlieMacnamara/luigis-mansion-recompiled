#!/bin/bash
# Builds and packages the Linux release (docs/LINUX.md):
#   tools/package_linux.sh <LLVM bin dir> [out dir]
# <LLVM bin dir>: bin/ of the official LLVM release for Linux x86_64 (LLVM-<ver>-Linux-X64),
# whose clang and ld.lld are bundled. Produces <out>/LuigisMansionRecompiled-linux-x86_64/ plus
# .tar.gz and .zip of it. No game data is involved.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
LLVM_BIN=${1:?usage: package_linux.sh <LLVM bin dir> [out dir]}
OUT=${2:-$ROOT/out}
NAME=LuigisMansionRecompiled-linux-x86_64
BUILD=$ROOT/build/linux-clang
VERSION=$(sed -n 's/^project(lmport .*VERSION \([0-9][0-9.]*\)).*/\1/p' "$ROOT/CMakeLists.txt" | head -1)
[ -n "$VERSION" ] || { echo "no project version in CMakeLists.txt" >&2; exit 1; }

[ -x "$LLVM_BIN/clang" ] && [ -e "$LLVM_BIN/ld.lld" ] || { echo "no clang/ld.lld in $LLVM_BIN" >&2; exit 1; }

cd "$ROOT"
cmake --preset linux-clang -DLM_LLVM_DIR="$LLVM_BIN" > /dev/null
cmake --build "$BUILD" --target LuigisMansionRecomp lm_libxml2_stub

rm -rf "${OUT:?}/$NAME"
mkdir -p "$OUT"
cmake --install "$BUILD" --prefix "$OUT/$NAME" --strip

# README.txt names the version in its title: stamp the project's in (the copy in packaging/
# drifts) and fail if the package's does not carry it.
sed -i -E "1s/^(Luigi's Mansion Recompiled) [0-9][0-9.]* - /\1 $VERSION - /" "$OUT/$NAME/README.txt"
grep -qF "Luigi's Mansion Recompiled $VERSION - " "$OUT/$NAME/README.txt" ||
    { echo "README.txt does not carry version $VERSION" >&2; exit 1; }

# Sanity checks: what the package needs from the system.
echo "== $NAME"
(cd "$OUT/$NAME" && find . -type f -printf '%m %10s %p\n' | sort -k3)
echo "== required glibc / libstdc++ versions"
for b in "$OUT/$NAME/LuigisMansionRecomp" "$OUT/$NAME/llvm/bin/clang" "$OUT/$NAME/llvm/bin/ld.lld"; do
    printf '%s: ' "${b#$OUT/}"
    objdump -T "$b" | grep -o 'GLIBC_[0-9.]*\|GLIBCXX_[0-9.]*' | sort -uV | awk -F_ '{m[$1]=$0} END {printf "%s %s\n", m["GLIBC"], m["GLIBCXX"]}'
    readelf -d "$b" | grep NEEDED | sed 's/.*\[\(.*\)\]/  needs \1/' | tr '\n' ' '; echo
done
"$OUT/$NAME/llvm/bin/clang" --version | head -1
"$OUT/$NAME/llvm/bin/ld.lld" --version
# The release must load on glibc 2.34 (docs/LINUX.md "Portable executable"): fail on newer
# symbol versions (add a shim to src/port/glibc_compat.c).
for b in "$OUT/$NAME/LuigisMansionRecomp" "$OUT/$NAME/llvm/bin/clang" "$OUT/$NAME/llvm/bin/ld.lld"; do
    if objdump -T "$b" | grep -E 'GLIBC_2\.(3[5-9]|[4-9][0-9])'; then
        echo "${b#$OUT/} needs glibc newer than 2.34 (symbols above)" >&2
        exit 1
    fi
done
# A name the executable both exports and imports (a glibc shim that calls the original through
# the PLT) binds to itself at run time: the loader lets the executable's unversioned definition
# satisfy the versioned import, so the first call loops forever (hypotf, issues #2/#11). Shims
# must be hidden (src/port/glibc_compat.c).
selfbound=$(objdump -T "$OUT/$NAME/LuigisMansionRecomp" | awk '/^[0-9a-f]+ / { if (/\*UND\*/) u[$NF] = 1; else d[$NF] = 1 } END { for (n in u) if (n in d) print n }')
if [ -n "$selfbound" ]; then
    echo "LuigisMansionRecomp exports names it also imports (they would call themselves): $selfbound" >&2
    exit 1
fi

cd "$OUT"
rm -f "$NAME.tar.gz" "$NAME.zip"
tar -czf "$NAME.tar.gz" --owner=0 --group=0 "$NAME"
zip -qry "$NAME.zip" "$NAME"
ls -la "$NAME.tar.gz" "$NAME.zip"
du -sh "$NAME"
