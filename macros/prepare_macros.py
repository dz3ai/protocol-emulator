#!/usr/bin/env python3
"""Prepare the SRAM macro views for the TinyTapeout/LibreLane flow.

Copies the views of RM_IHPSG13_1P_1024x32_c2_bm_bist from the IHP-Open-PDK
checkout at the commit LibreLane pins (e73adb40) into this directory: the
abstract LEF, the GDS, the typical-corner liberty, the Verilog simulation
models (unchanged, so the testbenches need no PDK) and a port header; the
LEF/GDS power pins are renamed to match the liberty:

    LEF/GDS "VDD!"  -> "VDD"      "VDDARRAY!" -> "VDDARRAY"     "VSS!" -> "VSS"

Why: the PDK ships the abstract LEF/GDS with a "!" suffix on the power pins
(OpenROAD reads them literally as "VDD!" etc.) while the liberty's pg_pins
are "VDD"/"VDDARRAY"/"VSS". The flow blackboxes the macro from the liberty
and inserts power pins into the netlist from it, so LVS would otherwise see
VDD (netlist) vs VDD! (layout). One consistent name everywhere fixes that.

The GDS is the PDK's abstract view (pin shapes + labels + boundary only);
the array is not in it - same file the PDK ships.

Also emits a Verilog header (<MACRO>.vh): a blackbox module declaration with
the macro's port list. LibreLane lints the design against it and (by view
priority) synthesizes the macro as a blackbox from it; timing still comes
from the liberty. The header is derived from the PDK behavioral model's
(non-ANSI) port list and cross-checked against the liberty and LEF pin sets,
so the three views cannot silently disagree.

Usage:  python3 prepare_macros.py [PDK_SRAM_DIR]   (default: IHP-Open-PDK
        clone next to the repo; or the ciel install)
"""
import os
import re
import shutil
import subprocess
import sys

MACRO = "RM_IHPSG13_1P_1024x32_c2_bm_bist"
HERE = os.path.dirname(os.path.abspath(__file__))
# No bare ~: inside the hardening container HOME=/root, and the repo is bind-
# mounted at its host path. First existing candidate wins.
PDK_REL = "src/asic-competition/ihp-pdk-e73adb40/ihp-sg13cmos5l/libs.ref/sg13cmos5l_sram"
DEFAULT_CANDIDATES = [os.path.expanduser("~/" + PDK_REL), "/home/danny/" + PDK_REL]
RENAMES = {"VDD!": "VDD", "VDDARRAY!": "VDDARRAY", "VSS!": "VSS"}


def patch_lef(src, dst):
    text = open(src).read()
    for old, new in RENAMES.items():
        text = text.replace(old, new)
    open(dst, "w").write(text)
    assert "VDD!" not in text, "lef still has '!' pins"


def patch_gds(src, dst):
    """Rename pin labels via KLayout (needs klayout on PATH)."""
    script = f"""
import pya
ly = pya.Layout()
ly.read("{src}")
top = ly.top_cell()
ren = {RENAMES!r}
n = 0
for li in ly.layer_indexes():
    for sh in top.shapes(li).each():
        if sh.is_text():
            t = sh.text.string
            if t in ren:
                sh.text.string = ren[t]
                n += 1
print("renamed labels:", n)
ly.write("{dst}")
"""
    # klayout picks the interpreter from the file suffix, so a real .py file
    # (container-local temp dir) is required
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as fh:
        fh.write(script)
    try:
        out = subprocess.run(["klayout", "-b", "-r", fh.name],
                             text=True, capture_output=True)
    finally:
        os.unlink(fh.name)
    sys.stdout.write(out.stdout)
    if out.returncode != 0:
        sys.exit(out.stderr)
    assert "renamed labels: 104" in out.stdout, "expected 104 power labels"


def verilog_ports(model_src):
    """Port list of a non-ANSI module: (name, direction, (msb, lsb) | None)."""
    text = open(model_src).read()
    head = re.search(r"module\s+(\w+)\s*\((.*?)\)\s*;", text, re.S)
    assert head, "module header not found"
    names = [p.strip() for p in head.group(2).split(",") if p.strip()]
    decl = {}
    for d, msb, lsb, name in re.findall(
            r"^\s*(input|output|inout)\s*(?:\[(\d+):(\d+)\]\s*)?(\w+)\s*;",
            text, re.M):
        assert name not in decl, f"duplicate declaration of {name}"
        decl[name] = (d, (int(msb), int(lsb)) if msb else None)
    assert set(names) == set(decl), \
        f"header/declaration mismatch: {set(names) ^ set(decl)}"
    return head.group(1), [(n, *decl[n]) for n in names]


def make_vh(model_src, dst):
    name, ports = verilog_ports(model_src)
    assert name == MACRO, name
    lines = ["(* blackbox *)", f"module {name} ("]
    last = len(ports) - 1
    for i, (n, d, rng) in enumerate(ports):
        width = f"[{rng[0]}:{rng[1]}] " if rng else ""
        lines.append(f"    {d} {width}{n}{',' if i < last else ''}")
    lines += [");", "endmodule", ""]
    open(dst, "w").write("\n".join(lines))
    return name, ports


def expand(ports):
    """Leaf pin names of a port list: A_CLK, A_ADDR[0] ... A_ADDR[9]."""
    pins = set()
    for n, _, rng in ports:
        pins |= {n} if rng is None else {f"{n}[{i}]" for i in range(rng[1], rng[0] + 1)}
    return pins


def liberty_pins(lib_path):
    """Bit coverage of the liberty cell's signal pins. The PDK liberty is
    loosely structured: a bus is either listed bit by bit, or as one range
    pin carrying the power/timing groups (A_DIN[31:0]), or both (A_ADDR[0..8]
    plus A_ADDR[9:0]). pg_pin (...) and bus (...) entries do not match."""
    text = open(lib_path).read()
    cell = re.search(r"^\s*cell\s*\(\s*(\w+)\s*\)", text, re.M)
    assert cell and cell.group(1) == MACRO, "liberty cell name mismatch"
    pins = set()
    for name, bit, msb, lsb in re.findall(
            r"\bpin\((\w+)(?:\[(\d+)\]|\[(\d+):(\d+)\])?\)\s*\{", text):
        assert not (bit and msb), (name, bit, msb, lsb)   # scalar, bit or range
        if msb:
            pins |= {f"{name}[{i}]" for i in range(int(lsb), int(msb) + 1)}
        elif bit:
            pins.add(f"{name}[{bit}]")
        else:
            pins.add(name)
    return pins


def lef_pins(lef_path):
    text = open(lef_path).read()
    return set(re.findall(r"^\s*PIN\s+(\S+)\s*$", text, re.M))


def crosscheck(ports, lib_path, lef_path):
    """vh == liberty bit coverage == LEF pins minus the three power pins."""
    vh = expand(ports)
    lib = liberty_pins(lib_path)
    assert vh == lib, f"vh vs liberty: {sorted(vh ^ lib)}"
    lef = lef_pins(lef_path) - set(RENAMES.values())
    assert vh == lef, f"vh vs LEF: {sorted(vh ^ lef)}"
    return len(vh)


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else next(
        (p for p in DEFAULT_CANDIDATES if os.path.isdir(p)), None)
    assert src and os.path.isdir(src), "PDK sram dir not found (pass it as argv[1])"
    lef = f"{src}/lef/{MACRO}.lef"
    gds = f"{src}/gds/{MACRO}.gds"
    lib = f"{src}/lib/{MACRO}_typ_1p20V_25C.lib"
    model = f"{src}/verilog/{MACRO}.v"
    core = f"{src}/verilog/RM_IHPSG13_1P_core_behavioral_bm_bist.v"
    # NB: sg13cmos5l_sram is a symlink to ihp-sg13g2/libs.ref/sg13g2_sram (the
    # PDK shares the SRAM macros between the two families), so the stdcell
    # models must be addressed via the string parent of libs.ref/*_sram, not
    # through a resolved .. path.
    stdcell = f"{os.path.dirname(src)}/sg13cmos5l_stdcell/verilog/sg13cmos5l_stdcell.v"
    for f in (lef, gds, lib, model, core, stdcell):
        assert os.path.exists(f), f"missing {f}"
    patch_lef(lef, f"{HERE}/{MACRO}.lef")
    patch_gds(gds, f"{HERE}/{MACRO}.gds")
    shutil.copyfile(lib, f"{HERE}/{MACRO}_typ.lib")
    for f in (core, model, stdcell):             # simulation models, verbatim
        shutil.copyfile(f, f"{HERE}/{os.path.basename(f)}")
    _, ports = make_vh(model, f"{HERE}/{MACRO}.vh")
    n = crosscheck(ports, f"{HERE}/{MACRO}_typ.lib", f"{HERE}/{MACRO}.lef")
    print(f"ok: {n} signal pins agree across vh/liberty/LEF;",
          sorted(f for f in os.listdir(HERE) if f.startswith(MACRO)))


if __name__ == "__main__":
    main()
