#!/usr/bin/env python3
"""Guard for `ERROR_ON_MAGIC_DRC: false`.

Magic checks the IHP SRAM macros with the standard-cell rules and reports
hundreds of thousands of "errors" inside them (Magic cannot read the macro's
subcells unambiguously; see libs.tech/magic/read_sram_gds.tcl in the PDK).
The flow is therefore told not to fail on Magic DRC -- and this script makes
sure that is all it ignores: every Magic violation must lie inside a macro,
so anything Magic finds in our own logic, power grid or routing still fails.

    check_magic_drc.py REPORT DEF MACRO_LEF [MACRO_LEF ...]

REPORT  LibreLane's Magic DRC report (runs/<tag>/<n>-magic-drc/reports/*.rpt)
DEF     the final DEF (for the macro placements)
Exit status 1 when a violation lies (partly) outside every macro instance.
"""
import re
import sys


def read_macros(def_path, lef_paths):
    """{(x1, y1, x2, y2)} in DEF units for every instance of a macro master.
    The DEF placement point is the lower-left corner of the placed outline,
    which holds for the axis-preserving orientations used here."""
    sizes = {}
    for lef in lef_paths:
        text = open(lef).read()
        for macro, w, h in re.findall(r"MACRO\s+(\S+).*?SIZE\s+([\d.]+)\s+BY\s+([\d.]+)", text, re.S):
            sizes[macro] = (float(w), float(h))
    if not sizes:
        sys.exit("no MACRO ... SIZE in the given LEF files")
    text = open(def_path).read()
    unit = float(re.search(r"UNITS DISTANCE MICRONS\s+(\d+)", text).group(1))
    macros = set()
    for m in re.finditer(r"^\s*-\s+(\S+)\s+(\S+)\s+\+\s+(?:FIXED|PLACED)\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)", text, re.M):
        if m.group(2) in sizes:
            w, h = sizes[m.group(2)]
            x, y = int(m.group(3)) / unit, int(m.group(4)) / unit
            macros.add((x, y, x + w, y + h))
    if not macros:
        sys.exit("no instance of a macro master found in the DEF")
    return macros


def violations(report_path):
    """Yields the (x1, y1, x2, y2) boxes listed under each rule heading."""
    coord = re.compile(r"^\s*(-?\d+\.?\d*)um\s+(-?\d+\.?\d*)um\s+(-?\d+\.?\d*)um\s+(-?\d+\.?\d*)um")
    n = 0
    for line in open(report_path):
        m = coord.match(line)
        if m:
            n += 1
            yield tuple(float(v) for v in m.groups())
    if n == 0:
        sys.exit("no violation boxes found in the report (unexpected format?)")


def inside(box, macro):
    x1, y1, x2, y2 = box
    mx1, my1, mx2, my2 = macro
    return x1 >= mx1 - 0.01 and y1 >= my1 - 0.01 and x2 <= mx2 + 0.01 and y2 <= my2 + 0.01


def main():
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    report, def_path, lefs = sys.argv[1], sys.argv[2], sys.argv[3:]
    macros = read_macros(def_path, lefs)
    total = outside = 0
    first = None
    for box in violations(report):
        total += 1
        if not any(inside(box, m) for m in macros):
            outside += 1
            first = first or box
    print(f"{total} Magic DRC violations; {len(macros)} macro instance(s); {outside} outside the macros")
    if outside:
        print(f"first outside: ({first[0]}, {first[1]}) - ({first[2]}, {first[3]}) um")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
