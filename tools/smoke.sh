#!/bin/sh
# Thin end-to-end gate for a local playtest: run the game offscreen against a throwaway profile
# from the recorded boot route, then check the log for the failures that already have
# diagnostics (tools/logcheck.py) plus frame state, a room change and the quit-path line.
#
#   tools/smoke.sh <exe> [minutes]        (default 3 minutes, normal quit via LM_QUIT_AFTER)
#
# CI cannot hold a disc, so this is the local gate; the CI step only runs the aurora unit tests.
# Exit 0: clean. Exit 1: an assertion failed (the log and the temp dir are kept). Exit 2: cannot
# run (missing executable, no isolated profile, no recorded route).
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)

exe=${1:-}
minutes=${2:-3}
profile=${LM_SMOKE_PROFILE:-}
if [ -z "$exe" ]; then
    echo "usage: tools/smoke.sh <exe> [minutes]" >&2
    exit 2
fi
case $minutes in
    ''|*[!0-9]*|0)
        echo "smoke: minutes must be a positive integer (got '$minutes')" >&2
        exit 2
        ;;
esac
case $exe in
    /*) ;;
    *) exe=$PWD/$exe ;;
esac
if [ ! -f "$exe" ] || [ ! -x "$exe" ]; then
    echo "smoke: no executable at $exe" >&2
    exit 2
fi
if ! command -v python3 >/dev/null 2>&1; then
    echo "smoke: python3 is needed for tools/logcheck.py" >&2
    exit 2
fi

# The recorded boot route: the local measurement script when this checkout has one, otherwise
# the BOOT constant the pipeline tools use. Neither is modified or sourced.
route=
route_from=
if [ -r "$root/build/test/run.sh" ]; then
    route=$(sed -n 's/.*--input "\([^"]*\)".*/\1/p' "$root/build/test/run.sh" | head -n 1)
    route_from=build/test/run.sh
fi
if [ -z "$route" ] && [ -r "$root/tools/pipelines/sweep.py" ]; then
    route=$(sed -n 's/^BOOT = "\([^"]*\)".*/\1/p' "$root/tools/pipelines/sweep.py" | head -n 1)
    route_from=tools/pipelines/sweep.py
fi
if [ -z "$route" ]; then
    echo "smoke: no boot route in build/test/run.sh or tools/pipelines/sweep.py" >&2
    exit 2
fi

# Scratch XDG dirs only: the user's real settings, saves and pipeline cache are never opened.
tmp_base=${TMPDIR:-/tmp}
tmp_base=${tmp_base%/}
tmp=$(mktemp -d "$tmp_base/lm-smoke.XXXXXX") || {
    echo "smoke: cannot create a temp dir for the profile" >&2
    exit 2
}
# The guest needs an installed copy of the game before the main loop runs, so the scratch
# profile is a clone of an installed one. The source is only read.
if [ -z "$profile" ]; then
    case $(uname -s) in
        Darwin) profile="$HOME/Library/Application Support/Luigi's Mansion Recompiled" ;;
        *) profile="${XDG_DATA_HOME:-$HOME/.local/share}/Luigi's Mansion Recompiled" ;;
    esac
fi
if [ ! -d "$profile" ]; then
    echo "smoke: no installed profile at $profile (set LM_SMOKE_PROFILE)" >&2
    rm -rf "$tmp"
    exit 2
fi
# The port appends the application's folder name to XDG_CONFIG_HOME and XDG_DATA_HOME, so the clone
# has to sit one level down, as the real one does.
profile_copy="$tmp/root/Luigi's Mansion Recompiled"
mkdir -p "$tmp/root"
if [ "$(uname -s)" = Darwin ]; then
    cp -c -R "$profile" "$profile_copy" 2>/dev/null || cp -R "$profile" "$profile_copy"
else
    cp -R "$profile" "$profile_copy"
fi
cfg=$tmp/root
data=$tmp/root
cache=$tmp/cache
card=$tmp/card
mkdir -p "$cache" "$card" 2>/dev/null || {
    echo "smoke: cannot create the scratch cache under $tmp" >&2
    rm -rf "$tmp"
    exit 2
}
case $cfg in
    "$tmp"/*) ;;
    *)
        echo "smoke: profile is not under the temp dir ($cfg)" >&2
        rm -rf "$tmp"
        exit 2
        ;;
esac
for d in "$cfg" "$data" "$cache" "$card"; do
    if [ ! -w "$d" ]; then
        echo "smoke: scratch profile directory is not writable: $d" >&2
        rm -rf "$tmp"
        exit 2
    fi
done

log=$tmp/run.log
printf 'smoke: exe %s\n' "$exe"
printf 'smoke: scratch profile %s\n' "$tmp"
printf 'smoke: route from %s (%s)\n' "$route_from" "$route"
printf 'smoke: offscreen, LM_QUIT_AFTER=%s, LM_DEV_STATUS_LOG=30, LM_INPUT_CLOCK=frames\n' "$((minutes * 60))"

status=0
cd "$root"
XDG_CONFIG_HOME="$cfg" XDG_DATA_HOME="$data" XDG_CACHE_HOME="$cache" \
LM_OFFSCREEN=1 LM_QUIT_AFTER="$((minutes * 60))" LM_DEV_STATUS_LOG=30 LM_INPUT_CLOCK=frames \
LM_CARD_DIR="$card" \
    "$exe" --input "$route" >"$log" 2>&1 || status=$?

fail=0
bad() {
    printf 'smoke: FAIL - %s\n' "$*" >&2
    fail=1
}

if [ "$status" -eq 0 ]; then
    printf 'smoke: ok   exit code 0\n'
else
    bad "exit code $status (expected 0)"
fi

# logcheck.py owns the crash banner, hang, quit-path and memory/ERROR verdict.
if python3 "$root/tools/logcheck.py" "$log"; then
    printf 'smoke: ok   logcheck\n'
else
    bad "logcheck reported findings (see above)"
fi

last_dev=$(grep '\[dev\] f' "$log" | tail -n 1)
case $last_dev in
    *"ingame 1"*) printf 'smoke: ok   last [dev] line is ingame 1\n' ;;
    *) bad "last [dev] line is not ingame 1: ${last_dev:-none}" ;;
esac

# Room changes only count on ingame lines: the title screen's map 0 room 0 is not a room.
pairs=$tmp/rooms
sed -n 's/.*\[dev\] f[0-9]* scene [0-9]* ingame 1 map \([-0-9]*\) room \([-0-9]*\).*/\1 \2/p' "$log" |
    sort -u >"$pairs"
rooms=$(wc -l <"$pairs" | tr -d ' ')
if [ "$rooms" -ge 2 ]; then
    printf 'smoke: ok   %s distinct ingame map/room values (a room change)\n' "$rooms"
else
    # The short boot route only reaches the foyer: one room plus a door event is the gate then.
    printf 'smoke: note route never changed room (%s ingame map/room value(s)); gating on one room plus a door event\n' "$rooms"
    if [ "$rooms" -ge 1 ]; then
        printf 'smoke: ok   one ingame room: %s\n' "$(head -n 1 "$pairs")"
    else
        bad "no ingame map/room value in the [dev] lines"
    fi
    if grep -v 'event 00000000' "$log" | grep -q '\[dev\].*event '; then
        printf 'smoke: ok   door event seen (non-zero event cursor)\n'
    else
        bad "no door event (every [dev] event is 00000000)"
    fi
fi

if grep -q '\[pacing\] session:' "$log"; then
    printf 'smoke: ok   final [pacing] session line present\n'
else
    bad "no final [pacing] session line"
fi

printf 'smoke: checked exit code, logcheck (crash/hang/session/memory/ERROR), last [dev] ingame, room change, final [pacing] session\n'
if [ "$fail" -ne 0 ]; then
    printf 'smoke: FAILED - log %s\n' "$log" >&2
    printf 'smoke: temp dir kept: %s\n' "$tmp" >&2
    exit 1
fi
printf 'smoke: PASS\n'
rm -rf "$tmp"
