#!/bin/sh
# Run the M9 main program (BF547) in GDB's Blackfin simulator.
#   emu/run.sh [extra simulator options...]
# Needs: emu/build-sim (see docs/DEVELOPMENT.md) and firmware/stock/m9-1_216.upd (for emu/mkflash.py).
# Memory map used here (inferred from the firmware):
#   0x00000000  64 MB DDR SDRAM (the app keeps RedBoot's call table at 0x03ffff00)
#   0x20000000  16 MB parallel NOR flash (FIS partitions, see emu/mkflash.py)
# The program is started the way the camera's RedBoot does it ("fis load app; go"): the "app"
# partition is copied from flash to its load address and run from its entry point, so after a
# firmware update in the emulator the new program runs at the next start. M9_APP=file runs a
# raw program image instead (loaded and started at 0x20000), without touching the flash.
set -e
ROOT=$(cd "$(dirname "$0")/.." && pwd)
SIM="${M9_SIM:-$ROOT/emu/build-sim/sim/bfin/run}"   # M9_SIM: another simulator build
OBJCOPY=${OBJCOPY:-/opt/homebrew/opt/binutils/bin/objcopy}
W="$ROOT/emu/work"
mkdir -p "$W"
[ -x "$SIM" ] || { echo "simulator not built: $SIM" >&2; exit 1; }

# flash image and partition directory: emu/mkflash.py builds both from a firmware file
# (M9_FLASH / M9_FIS select another pair, e.g. for a second emulator running at the same time)
FLASH="${M9_FLASH:-$W/flash.bin}"
[ -f "$FLASH" ] || python3 -I "$ROOT/emu/mkflash.py" --out "$(dirname "$FLASH")"
export M9_FIS="${M9_FIS:-$(dirname "$FLASH")/fis.bin}"
# the sensor board's serial flash (factory data; see m9_prom_byte), also from emu/mkflash.py
export M9_PROM="${M9_PROM:-$(dirname "$FLASH")/prom.bin}"
# where the controller's bootloader keeps a program the camera sends it (see m9_boot_reply)
export M9_BODY="${M9_BODY:-$(dirname "$FLASH")/body.srec}"
# the image processor BF561 is not emulated: keep its partition out of sight (see m9_fis_op)
export M9_FIS_HIDE="${M9_FIS_HIDE-bf.ar}"

# the program: "fis load app" (or M9_APP), as an ELF for the simulator
APP="$(dirname "$FLASH")/app.bin"
ELF="$(dirname "$FLASH")/app.elf"
if [ -n "$M9_APP" ]; then
  cp "$M9_APP" "$APP"
  LOAD="APP_MEM=0x20000 APP_ENTRY=0x20000"
else
  LOAD=$(python3 -I - "$FLASH" "$M9_FIS" "$APP" <<'EOP'
import struct, sys
flash, fis, out = sys.argv[1:4]
d = open(fis, "rb").read()
for i in range(0, len(d) - 43, 44):
    name, base, mem, size, entry, length = struct.unpack_from("<16s5I", d, i)
    if name.split(b"\0")[0] == b"app" and 0 < length <= size:
        with open(flash, "rb") as f:
            f.seek(base - 0x20000000)
            data = f.read(length)
        open(out, "wb").write(data)
        print(f"APP_MEM={mem:#x} APP_ENTRY={entry:#x} APP_FLASH={base:#x}")
        break
else:
    sys.exit(f"no \"app\" partition in {fis}: the camera would stop in RedBoot")
EOP
)
fi
eval "$LOAD"
echo "[run] program: ${M9_APP:-flash partition app at $APP_FLASH}, $(wc -c < "$APP" | tr -d ' ') bytes, load $APP_MEM, entry $APP_ENTRY" >&2
"$OBJCOPY" -I binary -O elf32-bfin -B bfin --change-section-address .data="$APP_MEM" \
  --rename-section .data=.text,alloc,load,code,contents --set-start "$APP_ENTRY" "$APP" "$ELF"

# The flash is the simulator's Intel CFI device (as an Intel 28F128P30T: 127 blocks of 128 KB and
# four 32 KB parameter blocks at the top) on async bank 0 of the external bus controller
# (bfin_ebiu_amc), backed by flash.bin: what the program erases and programs is written back
# to it. It is added through a board file because those devices are created after the chip's
# own ones (the bus controller must exist first). M9_CFI_TRACE=1 prints the flash commands.
BOARD="$(dirname "$FLASH")/board.hw"
cat > "$BOARD" <<EOT
/core/bfin_ebiu_amc/cfi@0/reg 0 1
/core/bfin_ebiu_amc/cfi@0/cmdset 1
/core/bfin_ebiu_amc/cfi@0/size 0x1000000
/core/bfin_ebiu_amc/cfi@0/width 16
/core/bfin_ebiu_amc/cfi@0/device-id 0x8818
/core/bfin_ebiu_amc/cfi@0/erase_regions 127 0x20000 4 0x8000
/core/bfin_ebiu_amc/cfi@0/write_size 64
/core/bfin_ebiu_amc/cfi@0/file "$FLASH" "rw"
${M9_CFI_TRACE:+/core/bfin_ebiu_amc/cfi@0/trace? true}
EOT
exec "$SIM" --environment operating --model bf547 --hw-board-file "$BOARD" \
  --memory-region 0,0x4000000 \
  "$@" "$ELF"
