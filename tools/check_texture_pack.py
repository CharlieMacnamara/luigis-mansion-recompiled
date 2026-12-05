#!/usr/bin/env python3
"""Check Dolphin sidecar mip levels in a texture pack against the rule the port's loader uses
(src/recomp/texture_packs.cpp, extern/aurora/lib/gfx/texture_replacement.cpp): level N must be
max(base >> N, 1) on each axis and use the base level's decoded format, sidecars are read only
when the base DDS has a single level, and the chain stops at the first gap or bad level.

    python3 tools/check_texture_pack.py <packs dir or pack dir> [--limit N]
    python3 tools/check_texture_pack.py --selftest

Exit 0 when nothing is wrong, 1 when any check fails, 2 on a usage error. Read-only.
"""

import argparse
import hashlib
import os
import re
import struct
import sys
import tempfile

SIDECAR = re.compile(r"^(.*)_mip([0-9]+)$")
TEXTURE_PREFIX = "tex1_"
# The digits must end the stem, as in Aurora's is_sidecar_mip: "..._mip1.mat.dds" is a base file.
DDS_MAGIC = 0x20534444
DDSD_MIPMAPCOUNT = 0x00020000
DDSCAPS_COMPLEX = 0x00000008
DDSCAPS_MIPMAP = 0x00400000
DDSCAPS2_CUBEMAP = 0x00000200
DDSCAPS2_VOLUME = 0x00200000

# name, block width, block height, bytes per block (uncompressed formats use 1x1 blocks).
FORMATS_FOURCC = {
    b"DXT1": ("BC1", 4, 4, 8),
    b"DXT2": ("BC2", 4, 4, 16),
    b"DXT3": ("BC2", 4, 4, 16),
    b"DXT4": ("BC3", 4, 4, 16),
    b"DXT5": ("BC3", 4, 4, 16),
    b"ATI1": ("BC4", 4, 4, 8),
    b"BC4U": ("BC4", 4, 4, 8),
    b"BC4S": ("BC4-snorm", 4, 4, 8),
    b"ATI2": ("BC5", 4, 4, 16),
    b"BC5U": ("BC5", 4, 4, 16),
    b"BC5S": ("BC5-snorm", 4, 4, 16),
    b"BC6H": ("BC6H", 4, 4, 16),
}

FORMATS_DXGI = {
    28: ("RGBA8", 1, 1, 4),
    29: ("RGBA8-sRGB", 1, 1, 4),
    87: ("BGRA8", 1, 1, 4),
    88: ("BGRX8", 1, 1, 4),
    91: ("BGRA8-sRGB", 1, 1, 4),
    70: ("BC1", 4, 4, 8),
    71: ("BC1", 4, 4, 8),
    72: ("BC1-sRGB", 4, 4, 8),
    73: ("BC2", 4, 4, 16),
    74: ("BC2", 4, 4, 16),
    75: ("BC2-sRGB", 4, 4, 16),
    76: ("BC3", 4, 4, 16),
    77: ("BC3", 4, 4, 16),
    78: ("BC3-sRGB", 4, 4, 16),
    79: ("BC4", 4, 4, 8),
    80: ("BC4", 4, 4, 8),
    81: ("BC4-snorm", 4, 4, 8),
    82: ("BC5", 4, 4, 16),
    83: ("BC5", 4, 4, 16),
    84: ("BC5-snorm", 4, 4, 16),
    94: ("BC6H", 4, 4, 16),
    95: ("BC6H", 4, 4, 16),
    96: ("BC6H", 4, 4, 16),
    97: ("BC7", 4, 4, 16),
    98: ("BC7", 4, 4, 16),
    99: ("BC7-sRGB", 4, 4, 16),
}

STATS = (
    "bases",
    "bases_with_sidecars",
    "sidecars",
    "correct",
    "wrong_dims",
    "wrong_format",
    "wrong_payload",
    "embedded",
    "gaps",
    "unreachable",
    "malformed",
    "unknown",
    "duplicates",
)


def max_mips(width, height):
    count = 1
    while width > 1 or height > 1:
        width = max(width >> 1, 1)
        height = max(height >> 1, 1)
        count += 1
    return count


def surface_size(fmt, width, height):
    _, bw, bh, size = fmt
    return ((width + bw - 1) // bw) * ((height + bh - 1) // bh) * size


def payload_size(fmt, width, height, mips):
    return sum(
        surface_size(fmt, max(width >> i, 1), max(height >> i, 1)) for i in range(mips)
    )


def parse_dds(path):
    """Header only: magic, sizes, flags, dimensions, mips, pixel format / DX10, payload."""
    try:
        with open(path, "rb") as f:
            data = f.read(148)
        total = os.path.getsize(path)
    except OSError as exc:
        return {"error": "unreadable: {}".format(exc)}
    if len(data) < 128:
        return {"error": "truncated header"}
    (magic, header_size, flags, height, width, _pitch, _depth, mip_count) = (
        struct.unpack_from("<8I", data, 0)
    )
    if magic != DDS_MAGIC:
        return {"error": "bad magic"}
    if header_size != 124:
        return {"error": "header size {}".format(header_size)}
    (pf_size, pf_flags, fourcc, rgb_bits, r_mask, g_mask, b_mask, a_mask) = (
        struct.unpack_from("<8I", data, 76)
    )
    caps, caps2 = struct.unpack_from("<II", data, 108)
    if pf_size != 32:
        return {"error": "pixel format size {}".format(pf_size)}
    if width == 0 or height == 0:
        return {"error": "zero dimension"}
    if caps2 & (DDSCAPS2_CUBEMAP | DDSCAPS2_VOLUME):
        return {"error": "cubemap or volume"}
    if mip_count <= 1:
        mips = 1
    else:
        if not (
            flags & DDSD_MIPMAPCOUNT
            and caps & DDSCAPS_COMPLEX
            and caps & DDSCAPS_MIPMAP
        ):
            return {"error": "invalid mip flags"}
        if mip_count > max_mips(width, height):
            return {"error": "mip count {}".format(mip_count)}
        mips = mip_count

    data_offset = 128
    fmt = None
    if pf_flags & 0x4:
        tag = struct.pack("<I", fourcc)
        if tag == b"DX10":
            if len(data) < 148:
                return {"error": "truncated DX10 header"}
            dxgi, resource_dim, _misc, array_size, _misc2 = struct.unpack_from(
                "<5I", data, 128
            )
            if resource_dim != 3 or array_size != 1:
                return {"error": "not a single 2D texture"}
            data_offset = 148
            fmt = FORMATS_DXGI.get(dxgi)
            name = fmt[0] if fmt else "DXGI {}".format(dxgi)
        else:
            fmt = FORMATS_FOURCC.get(tag)
            name = fmt[0] if fmt else "fourcc {!r}".format(tag.decode("latin-1"))
    elif pf_flags & 0x40 and rgb_bits == 32:
        if (r_mask, g_mask, b_mask, a_mask) == (0xFF, 0xFF00, 0xFF0000, 0xFF000000):
            fmt = ("RGBA8", 1, 1, 4)
        elif (r_mask, g_mask, b_mask, a_mask) == (0xFF0000, 0xFF00, 0xFF, 0xFF000000):
            fmt = ("BGRA8", 1, 1, 4)
        name = (
            fmt[0]
            if fmt
            else "uncompressed masks {:08x}/{:08x}/{:08x}/{:08x}".format(
                r_mask, g_mask, b_mask, a_mask
            )
        )
    else:
        name = "unsupported pixel format flags 0x{:x}".format(pf_flags)

    return {
        "error": None,
        "unknown": fmt is None,
        "format": name,
        "fmt": fmt,
        "width": width,
        "height": height,
        "mips": mips,
        "payload": total - data_offset,
        "expected": payload_size(fmt, width, height, mips) if fmt else None,
    }


def parse_png(path):
    try:
        with open(path, "rb") as f:
            data = f.read(24)
    except OSError as exc:
        return {"error": "unreadable: {}".format(exc)}
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return {"error": "bad PNG header"}
    width, height = struct.unpack_from(">II", data, 16)
    if width == 0 or height == 0:
        return {"error": "zero dimension"}
    return {
        "error": None,
        "unknown": False,
        "format": "RGBA8",
        "fmt": None,
        "width": width,
        "height": height,
        "mips": 1,
        "payload": None,
        "expected": None,
    }


def parse_texture(path):
    # PNG decodes to RGBA8; a DDS RGBA8 base therefore matches a PNG sidecar, BC7 does not.
    if path.lower().endswith(".png"):
        return parse_png(path)
    return parse_dds(path)


def file_md5(path):
    digest = hashlib.md5()
    try:
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                digest.update(block)
    except OSError:
        return None
    return digest.hexdigest()


def scan(root):
    stats = dict.fromkeys(STATS, 0)
    offenders = []
    warnings = []
    infos = {}

    def info(path):
        if path not in infos:
            infos[path] = parse_texture(path)
        return infos[path]

    def add(kind, message):
        offenders.append((kind, message))

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        bases = {}
        sidecars = []
        for name in sorted(filenames):
            stem, ext = os.path.splitext(name)
            if ext.lower() not in (".dds", ".png") or not stem.startswith(
                TEXTURE_PREFIX
            ):
                continue
            match = SIDECAR.match(stem)
            if match:
                sidecars.append((name, match.group(1) + ext, int(match.group(2))))
            else:
                bases[name] = os.path.join(dirpath, name)

        for name, path in sorted(bases.items()):
            stats["bases"] += 1
            parsed = info(path)
            if parsed.get("error"):
                stats["malformed"] += 1
                add("malformed", "{}: {}".format(path, parsed["error"]))
            elif parsed.get("unknown"):
                stats["unknown"] += 1
                add("unknown format", "{}: {}".format(path, parsed["format"]))
            elif (
                parsed.get("expected") is not None
                and parsed.get("payload", 0) < parsed["expected"]
            ):
                stats["malformed"] += 1
                add(
                    "malformed",
                    "{}: short payload, expected {} bytes, got {}".format(
                        path, parsed["expected"], parsed["payload"]
                    ),
                )

        grouped = {}
        for name, base_name, level in sidecars:
            path = os.path.join(dirpath, name)
            stats["sidecars"] += 1
            parsed = info(path)
            if parsed.get("error"):
                stats["malformed"] += 1
                add("malformed", "{}: {}".format(path, parsed["error"]))
            elif parsed.get("unknown"):
                stats["unknown"] += 1
                add("unknown format", "{}: {}".format(path, parsed["format"]))
            grouped.setdefault(base_name, []).append((level, name, path))

        for base_name in sorted(grouped):
            entries = sorted(grouped[base_name])
            if base_name in bases:
                stats["bases_with_sidecars"] += 1
            base_path = bases.get(base_name)
            base = info(base_path) if base_path else None
            if base is None:
                stats["unreachable"] += len(entries)
                for _level, _name, path in entries:
                    add("unreachable", "{}: no base {}".format(path, base_name))
                continue
            if base.get("error") or base.get("unknown"):
                stats["unreachable"] += len(entries)
                for _level, _name, path in entries:
                    add("unreachable", "{}: base cannot be read".format(path))
                continue
            if base["mips"] > 1:
                stats["embedded"] += 1
                stats["unreachable"] += len(entries)
                for _level, _name, path in entries:
                    add(
                        "unreachable",
                        "{}: base has {} embedded mips".format(path, base["mips"]),
                    )
                continue

            levels = {}
            for level, name, path in entries:
                levels.setdefault(level, []).append((name, path))
            present = sorted(levels)
            missing = [n for n in range(1, present[-1] + 1) if n not in levels]
            if missing:
                stats["gaps"] += 1
                add(
                    "gap",
                    "{}: missing {}".format(
                        base_path, ", ".join("mip{}".format(n) for n in missing)
                    ),
                )

            for level in present:
                for _name, path in levels[level]:
                    parsed = info(path)
                    if parsed.get("error") or parsed.get("unknown"):
                        continue
                    expected_w = max(base["width"] >> level, 1)
                    expected_h = max(base["height"] >> level, 1)
                    bad = False
                    if (parsed["width"], parsed["height"]) != (expected_w, expected_h):
                        stats["wrong_dims"] += 1
                        bad = True
                        add(
                            "wrong dimensions",
                            "{}: expected {}x{}, got {}x{}".format(
                                path,
                                expected_w,
                                expected_h,
                                parsed["width"],
                                parsed["height"],
                            ),
                        )
                    if parsed["format"] != base["format"]:
                        stats["wrong_format"] += 1
                        bad = True
                        add(
                            "wrong format",
                            "{}: base {}, sidecar {}".format(
                                path, base["format"], parsed["format"]
                            ),
                        )
                    if (
                        parsed["expected"] is not None
                        and parsed["payload"] != parsed["expected"]
                    ):
                        stats["wrong_payload"] += 1
                        bad = True
                        add(
                            "wrong payload",
                            "{}: expected {} bytes, got {}".format(
                                path, parsed["expected"], parsed["payload"]
                            ),
                        )
                    if not bad:
                        parsed["valid"] = True

            reachable = set()
            stop_at = None
            for level in range(1, present[-1] + 1):
                if level not in levels:
                    stop_at = level  # missing level: a gap
                    break
                if not all(
                    not info(path).get("error")
                    and not info(path).get("unknown")
                    and info(path).get("valid")
                    for _name, path in levels[level]
                ):
                    stop_at = level  # the bad level itself is in a wrong-* count
                    break
                reachable.add(level)
                stats["correct"] += 1

            for level in present:
                if level in reachable or level == stop_at:
                    continue
                for _name, path in levels[level]:
                    stats["unreachable"] += 1
                    if level == 0:
                        reason = "mip level 0 is never requested"
                    elif stop_at in missing:
                        reason = "after gap at mip{}".format(stop_at)
                    else:
                        reason = "after bad mip{}".format(stop_at)
                    add("unreachable", "{}: {}".format(path, reason))

        md5s = {}
        for name, _base_name, _level in sidecars:
            path = os.path.join(dirpath, name)
            digest = file_md5(path)
            if digest:
                md5s.setdefault(digest, []).append(path)
        for digest, paths in md5s.items():
            if len(paths) > 1:
                stats["duplicates"] += len(paths) - 1
                warnings.append(
                    "duplicate sidecar md5 {}: {}".format(
                        digest[:12], ", ".join(os.path.basename(p) for p in paths)
                    )
                )

    return stats, offenders, warnings


def report(root, stats, offenders, warnings, limit):
    print("scanning {}".format(root))
    rows = (
        ("bases", stats["bases"]),
        ("bases with sidecars", stats["bases_with_sidecars"]),
        ("sidecars", stats["sidecars"]),
        ("correct", stats["correct"]),
        ("wrong dimensions", stats["wrong_dims"]),
        ("wrong format", stats["wrong_format"]),
        ("wrong payload", stats["wrong_payload"]),
        ("embedded base mips", stats["embedded"]),
        ("gap chains", stats["gaps"]),
        ("unreachable", stats["unreachable"]),
        ("malformed", stats["malformed"]),
        ("unknown format", stats["unknown"]),
    )
    width = max(len(label) for label, _ in rows)
    for label, value in rows:
        print("  {:<{}} {:>6}".format(label, width, value))
    if stats["duplicates"]:
        print(
            "  {:<{}} {:>6} (warning)".format(
                "duplicate sidecar md5s", width, stats["duplicates"]
            )
        )

    errors = sum(
        stats[key]
        for key in (
            "wrong_dims",
            "wrong_format",
            "wrong_payload",
            "embedded",
            "gaps",
            "unreachable",
            "malformed",
            "unknown",
        )
    )
    if limit and offenders:
        shown = offenders[:limit]
        print("offenders ({} of {}):".format(len(shown), len(offenders)))
        for kind, message in shown:
            print("  {}: {}".format(kind, message))
    if limit and warnings:
        shown = warnings[:limit]
        print("warnings ({} of {}):".format(len(shown), len(warnings)))
        for message in shown:
            print("  {}".format(message))
    print("{} error(s), {} warning(s)".format(errors, len(warnings)))
    return errors


def dds_bytes(width, height, fmt="BC7", mips=1, seed="x", payload=None):
    """Synthetic DDS for --selftest: header fields the parser reads plus a deterministic payload."""
    if fmt == "BC1":
        pixel_format = (32, 0x4, struct.unpack("<I", b"DXT1")[0], 0, 0, 0, 0, 0)
        table = FORMATS_FOURCC[b"DXT1"]
    else:
        pixel_format = (32, 0x4, struct.unpack("<I", b"DX10")[0], 0, 0, 0, 0, 0)
        table = FORMATS_DXGI[98]
    size = payload_size(table, width, height, mips)
    if payload is None:
        digest = hashlib.sha256(seed.encode()).digest()
        payload = (digest * (size // len(digest) + 1))[:size]
    flags = 0x81007 | (DDSD_MIPMAPCOUNT if mips > 1 else 0)
    caps = 0x1000 | ((DDSCAPS_COMPLEX | DDSCAPS_MIPMAP) if mips > 1 else 0)
    header = struct.pack(
        "<8I11I8I5I",
        DDS_MAGIC,
        124,
        flags,
        height,
        width,
        0,
        0,
        mips if mips > 1 else 0,
        *([0] * 11),
        *pixel_format,
        caps,
        0,
        0,
        0,
        0,
    )
    if fmt == "BC1":
        return header + payload
    return header + struct.pack("<5I", 98, 3, 0, 1, 0) + payload


def selftest():
    expected = {
        "bases": 10,
        "bases_with_sidecars": 9,
        "sidecars": 17,
        "correct": 8,
        "wrong_dims": 1,
        "wrong_format": 1,
        "wrong_payload": 1,
        "embedded": 1,
        "gaps": 1,
        "unreachable": 5,
        "malformed": 2,
        "unknown": 0,
        "duplicates": 1,
    }
    with tempfile.TemporaryDirectory() as tmp:
        root = os.path.join(tmp, "TestPack", "GLM")
        os.makedirs(root)

        def put(name, data):
            with open(os.path.join(root, name), "wb") as f:
                f.write(data)

        def tex(name, *args, **kwargs):
            kwargs.setdefault("seed", name)
            put(name, dds_bytes(*args, **kwargs))

        tex("tex1_4x4_aaaa_0.dds", 4, 4)
        tex("tex1_4x4_aaaa_0_mip1.dds", 2, 2)
        tex("tex1_4x4_aaaa_0_mip2.dds", 1, 1, seed="dup")
        tex("tex1_400x120_bbbb_0.dds", 400, 120, "BC1")
        for level, (w, h) in enumerate(((200, 60), (100, 30), (50, 15), (25, 7)), 1):
            tex("tex1_400x120_bbbb_0_mip{}.dds".format(level), w, h, "BC1")
        tex("tex1_64x64_cccc_0.dds", 64, 64)
        tex("tex1_64x64_cccc_0_mip1.dds", 8, 8)
        tex("tex1_64x64_cccc_0_mip2.dds", 16, 16)
        tex("tex1_32x32_dddd_0.dds", 32, 32)
        tex("tex1_32x32_dddd_0_mip1.dds", 16, 16, payload=b"\0" * 128)
        tex("tex1_16x16_eeee_0.dds", 16, 16, mips=2)
        tex("tex1_16x16_eeee_0_mip1.dds", 8, 8)
        tex("tex1_8x8_ffff_0.dds", 8, 8)
        tex("tex1_8x8_ffff_0_mip1.dds", 4, 4)
        tex("tex1_8x8_ffff_0_mip3.dds", 1, 1)
        tex("tex1_8x8_ffff_0_mip4.dds", 1, 1)
        tex("tex1_8x8_1111_0.dds", 8, 8)
        tex("tex1_8x8_1111_0_mip1.dds", 4, 4, "BC1")
        tex("tex1_4x4_2222_0_mip1.dds", 2, 2)
        tex("tex1_2x2_3333_0.dds", 2, 2)
        tex("tex1_2x2_3333_0_mip1.dds", 1, 1, seed="dup")
        put("tex1_8x8_5555_0.dds", b"not a dds")
        tex("tex1_8x8_6666_0.dds", 8, 8)
        put("tex1_8x8_6666_0_mip1.dds", b"not a dds")

        stats, offenders, warnings = scan(root)
        report("selftest " + root, stats, offenders, warnings, 5)
        failed = False
        for key in STATS:
            if stats[key] != expected[key]:
                print(
                    "selftest FAILED: {} = {}, expected {}".format(
                        key, stats[key], expected[key]
                    )
                )
                failed = True
    if failed:
        return 1
    print("selftest ok")
    return 0


def main(argv):
    parser = argparse.ArgumentParser(
        description="Check Dolphin sidecar mip levels (<name>_mipN) in a texture pack."
    )
    parser.add_argument(
        "path", nargs="?", help="packs directory, pack directory, or texture directory"
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="offender/warning lines to print (default 20)",
    )
    parser.add_argument(
        "--selftest", action="store_true", help="run the built-in synthetic checks"
    )
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    if not args.path:
        parser.print_usage(sys.stderr)
        print("check_texture_pack: a path is required", file=sys.stderr)
        return 2
    if args.limit < 0:
        parser.print_usage(sys.stderr)
        print("check_texture_pack: --limit must be >= 0", file=sys.stderr)
        return 2
    if not os.path.isdir(args.path):
        print(
            "check_texture_pack: not a directory: {}".format(args.path), file=sys.stderr
        )
        return 2
    stats, offenders, warnings = scan(args.path)
    errors = report(args.path, stats, offenders, warnings, args.limit)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
