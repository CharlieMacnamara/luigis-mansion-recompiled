#!/usr/bin/env python3
"""Check a playtest log for the failure modes the run's own diagnostics already record
(docs/RENDERING.md, "Measuring"; src/port/crash_handler.cpp, src/recomp/mem_report.cpp,
src/recomp/pacing.cpp).

    python tools/logcheck.py <log> [--minutes N] [--mb-per-hour M] [--allow-growth]

Fails (exit 1) on:
  - a crash handler banner ("=== signal ..." / "=== exception ...") or a "[hang]" line;
  - no quit-form "[pacing] session:" line (the run never reached the normal quit path;
    a snapshot has " @<seconds>" after "session"); the "[mem] session:" quit line is
    required only when [mem] reporting is on (LM_MEM_LOG != 0);
  - private memory growth from the first to the last sample over the budget
    (--minutes, default 60, times --mb-per-hour, default 150; so 150 MB per hour);
  - any "[ERROR" line.

--allow-growth keeps the growth report but does not fail: a soak run made while a leak is
being chased is expected to grow. Exit 2 is a usage error (bad file, bad arguments).
"""
import argparse
import re
import sys
from pathlib import Path

# The log line time prefix is an optional "12345.67 " ahead of LM_LOG_TIME=1 lines.
TIME_PREFIX = re.compile(r"^\s*\d+(?:\.\d+)?\s+")
MEM_SAMPLE = re.compile(
    r"\[mem\]\s+(\d+(?:\.\d+)?)\s*s,\s+guest frame\s+(\d+):.*?\bprivate\s+(-?\d+(?:\.\d+)?)\s*MB")
MEM_SESSION = re.compile(
    r"\[mem\] session(?: @\d+s)?: private\s+(\d+(?:\.\d+)?)\s*MB first,\s*(\d+(?:\.\d+)?)\s*MB last")
PACING_SESSION = re.compile(r"\[pacing\] session( @\d+s)?:")
PACING_COUNTS = re.compile(r"(\d+)\s+slowdowns,\s+(\d+)\s+hitches")
PACING_LONG = re.compile(r"(\d+)\s+hitches over 1 s")
PLAY_TIME = re.compile(r"at\s+(\d+(?:\.\d+)?)\s*s of play")


def text_of(line: str) -> str:
    """The line without LM_LOG_TIME's millisecond prefix."""
    return TIME_PREFIX.sub("", line, count=1)


def hhmmss(seconds: float) -> str:
    total = int(round(seconds))
    return f"{total // 3600}h {total % 3600 // 60}m {total % 60}s"


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("log", type=Path, help="playtest log (stdout and stderr of one run)")
    ap.add_argument("--minutes", type=float, default=60.0,
                    help="session length the growth budget is scaled to (default 60)")
    ap.add_argument("--mb-per-hour", type=float, default=150.0,
                    help="private-memory growth allowed per hour (default 150)")
    ap.add_argument("--allow-growth", action="store_true",
                    help="report growth but do not fail (a soak run chasing a leak)")
    a = ap.parse_args()
    if a.minutes <= 0 or a.mb_per_hour <= 0:
        print("logcheck: --minutes and --mb-per-hour must be positive", file=sys.stderr)
        return 2
    try:
        raw = a.log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as e:
        print(f"logcheck: cannot read {a.log}: {e}", file=sys.stderr)
        return 2

    failures = []
    crash_lines, hang_lines, error_lines = [], [], []
    samples = []          # (seconds, guest frame, private MB)
    mem_session = None    # (first MB, last MB) from the quit line
    final_mem = None
    mem_logging = False
    pacing_sessions = []  # (snapshot marker or "", line)
    run_seconds = 0.0
    guest_frame = 0

    for n, raw_line in enumerate(raw, 1):
        line = text_of(raw_line)
        if "=== signal " in line or "=== exception " in line:
            crash_lines.append((n, line.strip()))
        if "[hang]" in line:
            hang_lines.append((n, line.strip()))
        if "[ERROR" in line or re.match(r"ERROR\b", line):
            error_lines.append((n, line.strip()))
        if "[mem]" in line:
            mem_logging = True
        m = MEM_SAMPLE.search(line)
        if m:
            t, frame, mb = float(m[1]), int(m[2]), float(m[3])
            if mb >= 0:
                samples.append((t, frame, mb))
            run_seconds = max(run_seconds, t)
            guest_frame = frame
        m = MEM_SESSION.search(line)
        if m:
            mem_session = (float(m[1]), float(m[2]))
            if not re.search(r"\[mem\] session @\d+s:", line):
                final_mem = line
        m = PACING_SESSION.search(line)
        if m:
            pacing_sessions.append((m[1] or "", line.strip()))
            marker = re.search(r"@(\d+)s", m[1] or "")
            if marker:
                run_seconds = max(run_seconds, float(marker[1]))
        m = PLAY_TIME.search(line)
        if m:
            run_seconds = max(run_seconds, float(m[1]))

    final_pacing = next((line for marker, line in reversed(pacing_sessions) if not marker), None)

    if crash_lines:
        n, line = crash_lines[0]
        failures.append(f"crash banner at line {n}: {line}")
    if hang_lines:
        n, line = hang_lines[0]
        failures.append(f"hang at line {n}: {line}")
    if not final_pacing:
        last = pacing_sessions[-1][1] if pacing_sessions else "(none)"
        failures.append(f"no final [pacing] session line (last: {last})")
    if not final_mem:
        if mem_logging:
            failures.append("no final [mem] session line (the run did not reach the quit path)")
    if error_lines:
        n, line = error_lines[0]
        failures.append(f"{len(error_lines)} ERROR line(s), first at line {n}: {line}")

    first_mb = last_mb = peak_mb = None
    if samples:
        first_mb, last_mb = samples[0][2], samples[-1][2]
        peak_mb = max(s[2] for s in samples)
    elif mem_session:
        first_mb, last_mb = mem_session
        peak_mb = max(mem_session)
    growth = None if first_mb is None else last_mb - first_mb
    budget = a.mb_per_hour * a.minutes / 60.0
    if growth is not None and growth > budget:
        if a.allow_growth:
            pass
        else:
            failures.append(
                f"private memory grew {growth:+.0f} MB (budget {budget:.0f} MB for "
                f"{a.minutes:g} min at {a.mb_per_hour:g} MB/h)")

    total_hitches = long_hitches = 0
    if final_pacing:
        m = PACING_COUNTS.search(final_pacing)
        if m:
            total_hitches = int(m[2])
        m = PACING_LONG.search(final_pacing)
        if m:
            long_hitches = int(m[1])

    print(f"logcheck: {a.log}")
    print("  checks: crash banner/hang, final session lines, private growth, ERROR lines")
    if run_seconds:
        print(f"  run length: {run_seconds:.0f} s ({hhmmss(run_seconds)}), guest frame {guest_frame}")
    else:
        print(f"  run length: unknown (no timed [mem] sample), guest frame {guest_frame}")
    print(f"  last [pacing] session: {final_pacing or '(none)'}")
    if growth is None:
        print("  private memory: no [mem] samples (growth not measured)"
              + ("" if mem_logging else "; [mem] reporting was off, LM_MEM_LOG=0"))
    else:
        print(f"  private memory: first {first_mb:.0f} MB, last {last_mb:.0f} MB, peak {peak_mb:.0f} MB "
              f"({growth:+.0f} MB; budget {budget:.0f} MB"
              f"{' for ' + format(a.minutes, 'g') + ' min' if a.minutes != 60 else ''})")
        if a.allow_growth and growth > budget:
            print("  growth: over budget, allowed by --allow-growth")
    print(f"  hitches: {total_hitches} total, {long_hitches} over 1 s")

    checked = 4
    if failures:
        print(f"  verdict: FAIL ({len(failures)} finding(s) of {checked} checks)")
        for f in failures:
            print(f"    - {f}")
        return 1
    print(f"  verdict: PASS ({checked} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
