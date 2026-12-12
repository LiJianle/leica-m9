#!/bin/sh
# Disassemble a Blackfin section of the unpacked M9 firmware.
#   tools/bfdis.sh [section] [start_addr] [end_addr]
#   tools/bfdis.sh BF547 0x9e400 0x9e510        # the update-file CRC check
# BF547 is a raw image loaded at 0x20000. Other sections are disassembled at offset 0.
# Needs Homebrew binutils (brew install binutils), whose objdump includes the bfin target.
set -e
OBJDUMP=${OBJDUMP:-/opt/homebrew/opt/binutils/bin/objdump}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
SEC=${1:-BF547}
FILE="$ROOT/work/unpacked/$SEC"
[ -f "$FILE" ] || { echo "missing $FILE - run: python3 tools/m9fw.py unpack firmware/stock/m9-1_216.upd work/unpacked" >&2; exit 1; }
VMA=0
[ "$SEC" = "BF547" ] && VMA=0x20000
set -- "${2:-}" "${3:-}"
if [ -n "$1" ]; then
  "$OBJDUMP" -D -b binary -m bfin --adjust-vma=$VMA --start-address="$1" ${2:+--stop-address="$2"} "$FILE" | sed '1,7d'
else
  "$OBJDUMP" -D -b binary -m bfin --adjust-vma=$VMA "$FILE" | sed '1,7d'
fi
