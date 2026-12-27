#!/usr/bin/env bash
# Build the Tang Nano 9K board-demo bitstream (protocol_emulator, -D FPGA).
# Needs oss-cad-suite (yosys + nextpnr-himbaechel + gowin_pack):
#   export PATH=$HOME/opt/oss-cad-suite/bin:$PATH
# Tested with oss-cad-suite 2026-12-11 (yosys 0.72, nextpnr-himbaechel 0.11.1).
# NOTE: 2026-12-26 nextpnr-himbaechel throws std::out_of_range in the placer
# on every Gowin design (even a 24-bit counter) - pin an older suite.
# Usage: fpga/build.sh [outdir]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-$ROOT/build/fpga}"
mkdir -p "$OUT"

SRCS=(
  "$ROOT"/src/serv/*.v
  "$ROOT"/src/sram_sp_fpga.v
  "$ROOT"/src/protocol_emulator.v
  "$ROOT"/src/loader.v "$ROOT"/src/uart_rx.v
  "$ROOT"/src/serv_bus.v "$ROOT"/src/seq_mmio.v "$ROOT"/src/sequencer.v
  "$ROOT"/fpga/tangnano9k_top.v
)
DEVICE="GW1NR-LV9QN88PC6/I5"

yosys -q -l "$OUT/yosys.log" -p "read_verilog -sv -DFPGA ${SRCS[*]}; \
  synth_gowin -top tangnano9k_top -family gw1n -json $OUT/top.json; \
  stat" >/dev/null

nextpnr-himbaechel --device "$DEVICE" --json "$OUT/top.json" \
  --write "$OUT/top_pnr.json" --vopt "family=GW1N-9C" --vopt "cst=$ROOT/fpga/tangnano9k.cst" \
  --report "$OUT/report.json" --freq 27 2>&1 | tee "$OUT/nextpnr.log" | tail -25

gowin_pack -d GW1N-9C -o "$OUT/tangnano9k.fs" "$OUT/top_pnr.json"
echo "bitstream: $OUT/tangnano9k.fs"
echo "load:       openFPGALoader -b tangnano9k $OUT/tangnano9k.fs"
