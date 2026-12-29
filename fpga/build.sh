#!/usr/bin/env bash
# Build the Tang Nano board-demo bitstream (protocol_emulator, -D FPGA).
# Needs oss-cad-suite (yosys + nextpnr-himbaechel + gowin_pack):
#   export PATH=$HOME/opt/oss-cad-suite/bin:$PATH
# Tested with oss-cad-suite 2026-12-11 (yosys 0.72, nextpnr-himbaechel 0.11.1).
# NOTE: 2026-12-26 nextpnr-himbaechel throws std::out_of_range in the placer
# on every Gowin design (even a 24-bit counter) - pin an older suite.
#
# Usage: BOARD=tangnano9k|tangnano20k fpga/build.sh [outdir]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BOARD="${BOARD:-tangnano9k}"

case "$BOARD" in
  tangnano9k)
    TOP=tangnano9k_top; CST=tangnano9k.cst; YOSYS_FAMILY=gw1n
    DEVICE="GW1NR-LV9QN88PC6/I5"; PNR_FAMILY=GW1N-9C; PACK_DEV=GW1N-9C
    FS=tangnano9k.fs ;;
  tangnano20k)
    TOP=tangnano20k_top; CST=tangnano20k.cst; YOSYS_FAMILY=gw2a
    DEVICE="GW2AR-LV18QN88C8/I7"; PNR_FAMILY=GW2A-18C; PACK_DEV=GW2A-18C
    FS=tangnano20k.fs ;;
  *) echo "unknown BOARD: $BOARD (tangnano9k|tangnano20k)" >&2; exit 2 ;;
esac

OUT="${1:-$ROOT/build/fpga-$BOARD}"
mkdir -p "$OUT"

SRCS=(
  "$ROOT"/src/serv/*.v
  "$ROOT"/src/sram_sp_fpga.v
  "$ROOT"/src/protocol_emulator.v
  "$ROOT"/src/loader.v "$ROOT"/src/uart_rx.v
  "$ROOT"/src/serv_bus.v "$ROOT"/src/seq_mmio.v "$ROOT"/src/sequencer.v
  "$ROOT/fpga/$TOP.v"
)

yosys -q -l "$OUT/yosys.log" -p "read_verilog -sv -DFPGA ${SRCS[*]}; \
  synth_gowin -top $TOP -family $YOSYS_FAMILY -json $OUT/top.json; \
  stat" >/dev/null

nextpnr-himbaechel --device "$DEVICE" --json "$OUT/top.json" \
  --write "$OUT/top_pnr.json" --vopt "family=$PNR_FAMILY" \
  --vopt "cst=$ROOT/fpga/$CST" --report "$OUT/report.json" --freq 27 \
  2>&1 | tee "$OUT/nextpnr.log" | tail -12

gowin_pack -d "$PACK_DEV" -o "$OUT/$FS" "$OUT/top_pnr.json" 2>/dev/null
echo "bitstream: $OUT/$FS"
echo "load:       openFPGALoader -b $BOARD $OUT/$FS"
