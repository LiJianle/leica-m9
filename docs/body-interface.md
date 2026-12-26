# M9 top-cover controller ("BODY") — interface map

Target: Renesas M16C/60, 16-bit little-endian, "M9 Digital Version 0.052, Oct 23 2012".
This is the top-cover microcontroller that drives the mechanical shutter, the light
meter, the buttons/dials, the power rails, and the battery fuel gauge. The main
processor (Analog Devices BF547) is the SPI master and talks to this controller over
SPI0. This document maps the controller's external interface. Per-function names are in
`docs/body-names.tsv`.

Each statement is marked **[verified-from-code]** (seen in `work/body/body.lst` and/or
the already-mapped BF547 side in `docs/bf547-names/*.tsv`) or **[inferred]**.

This firmware is never modified; this is documentation only.

---

## 1. SPI link framing

**[verified-from-code]** The controller is the SPI **slave**. The byte-level protocol is
implemented by the receive state machine `spi_cmd_rx_isr` (0xc9942) with the low-level
transfer primitives in the 0xff bank (`spi_lowlevel_*`, `spi_driver_788`) and the camera
link register at SFR 0x360; chip-select / attention are GPIO port bits at SFR
0x3e0/0x3f0. The framing is documented from the BF547 master side (emu/m9hle.c, protocol
object 0x254c00):

- **Command (camera → controller):** `AA, len, <len bytes>, XOR` then the master reads
  back a **status** byte (0 = ok). Byte 0 of the payload is the command id.
- **Answer (controller → camera):** `55, 01, n, <n bytes>, XOR`, then an ack byte.
  Answer byte 0 repeats the command id; byte 1 is status (0 = ok); the rest is data.
- **Controller-initiated messages:** the controller raises an attention line (GPIO
  PG12 on the camera side); the camera reads the message exactly like an answer and
  replies with a 2-byte command `[message id, result]`.

**[verified-from-code]** Every exchange step is paced by a "ready" pulse from the
controller. The receive ISR logs frames when debug output is on: `"Cmd: %02x"`
(0xc25fb), `"ISR %02x, %d"` (0xc2606), `"Rec Size: %d"` (0xc25d2), `"Tr: %d"` (0xc25e0),
`"No CS in Cmd"` (0xc25ed), `"Checksum is wrong"` (0xc25ac), `"Reception aborted"`
(0xc25bf). Errors are reported by `spi_error_isr` (0xc9bbc: `"SPI-Error, rising CS not
expected"`, `"SPI-Error: LastError = %d"`) and `spi_timeout_isr` (0xc9c3c: `"Drv-Timeout"`,
`"Prot-Timeout"`).

---

## 2. Commands the camera can send (id = payload byte 0)

Command ids and their meaning are **[verified-from-code]** on the BF547 side
(`docs/bf547-names/37fd4-4bd8c.tsv`, the `body_cmdNN_*` functions, and the emu command
list). The controller-side handler for each id lives inside / downstream of the receive
state machine `spi_cmd_rx_isr`; the per-id decode on the BODY side is **[inferred]**
(the dispatch is data-driven and its jump/branch targets were not individually resolved
in this dump).

| id | payload | answer | meaning |
|----|---------|--------|---------|
| 03 | `03` | id,status,data | read a data block **[verified]** |
| 04 | `04, lo, hi` | id,status | short command, 16-bit arg **[verified]** |
| 05 | `05, arg` | id,status | short command, 1 arg **[verified]** |
| 06 | `06` | id,status | **restart into the bootloader** (firmware update) **[verified]** |
| 07 | `07` | id,status,6 bytes | read 6-byte block **[verified]** |
| 08 | `08` | id,status,4 bytes | read 4-byte block **[verified]** |
| 10 | `10` | id,status | start the exposure: the main program's answer to `90 03` once the sensor is ready **[verified]** |
| 12 | `12` | id,status | release request (`body_cmd12` 0x3f9c0 → controller 0xcab80 → 0xc7bb6): the same way as the release button with all its refusals; the controller then sends `90 01`, `90 03` and later `90 00`. Stock uses: USB tethering (0x5d96c), the debug command `relb` (0x793cc), shot sequences (0x35ad2, 0x358e4); m9-plus step 122: 检测坏点 **[verified-from-code]** |
| 13 | `13, n` | id,status | **camera state**: n=00 at start, 05 at shutdown **[verified]** |
| 18 | `18, arg` | id,status | command with one arg byte **[verified]** |
| 19 | `19, <table>` | id,status | **send a start-up table** (several sent at power-on) **[verified]** |
| 23 | `23, idx, lo, hi` | id,status | **write parameter `idx`** (16-bit value) **[verified]** |
| 28 | `28, lo, hi, <=32 bytes` | id,status | **write non-volatile memory** at 16-bit address (whole 0x000-0x8ff written at shutdown) **[verified]**; BODY rejects >32 bytes at once (`"EEPROM-Writes cannot exceed 32 Bytes"`, 0xc7282) |
| 29 | `29, lo, hi, n` | id,status,n bytes | **read non-volatile memory** (0x000-0xbff read at start) **[verified]** |
| 32 | `32 lo hi 00 00 n` | id,status,n bytes | read the controller's memory (its handler 0xca2c6). Used by m9-plus: port P0 0x3e0 (bit 1 low = S, bit 2 low = C, bit 0 low = self-timer), the shutter speed dial 0x3d2e (0 A, 1 a speed, 2 B) and its Tv 0x1dbe (16 bit, 1/256 EV, 1/30 = 0x500); 0xc7416 writes both on every change of the dial from the table at 0xc0176 **[verified-from-code]** |
| 33 | `33` | id,status,27 bytes | **version / info block** + exposure data; decoded by BF547 `body_cmd33_read_info` **[verified]** |

**[inferred]** The 27-byte info block (cmd 33) is where the BF547 reads the controller
firmware string region; the controller's own version string is
`"M9 Digital Version 0.052 Oct 23 2012,08:56:34 for ID 00"` (0xc1820), referenced by
`power_on_init` (0xc8210).

### Messages the controller sends on its own

**[verified-from-code]** (handler ids and lengths from the BF547 handler list at
manager+0x4310, `docs/bf547-names`):

| id | meaning (BF547 handler) |
|----|-------------------------|
| 90 | **button/dial/switch control event** (low nibble selects key 'e'/'S'/'a' up/down etc.) |
| 91 | **status**: exposure values and modes (27-30 bytes) |
| a0 | **main switch OFF** → camera posts power-off |
| a1 | power-save / low-power warnings |
| c0 | **lens attached** (6-bit lens code); camera replies with 50 bytes of lens data |
| c1 | battery status |
| c2 | lens / aperture |
| c3 | shutter speed |
| d0 | shutter fault |
| d1 | text message to print on the camera (`"Body: %s"`) |
| e0/e1/e2 | **bootloader** length / data / status (see §4) |
| ff | no-op / ignored |

**[inferred]** On the BODY side these messages are produced by: `button_dial_scan_a/b`
(0xc76d8/0xc7756) for 90; the meter/exposure code for 91/c2/c3; `power_off`/
`power_back_comm` for a0/a1; the lens-code reader for c0; the battery subsystem for c1;
`debug_printf`-routed text for d1.

---

## 3. Where calibration / serial / ID data is stored

**[verified-from-code]** The controller keeps its persistent data in an on-board
**non-volatile memory / EEPROM** addressed 0x000-0xbff, exchanged over SPI with cmd 28
(write, at shutdown) and cmd 29 (read, at start). `power_on_init` (0xc8210) reads the
image at power-on and `eeprom_image_validate` (0xca330) rejects a bad one
(`"Failure: EEPROM-Image is invalid"`). Block writes are bounded to 32 bytes by
`eeprom_write_block` (0xc7282).

**[verified-from-code]** The stored image holds, among other things (string evidence in
`work/body/strings.tsv`, referenced by the factory/debug handlers):

- **Serial number** — `"New SerialNumber is %04x%04xh"` (0xc0ec8), `"SerialNumber: %04x%04xh"` (0xc1b09).
- **Hardware ID** — `"New Hardware-ID is %d"` (0xc0e9c), `"HardwareID: %02xh"` (0xc1af3), `"Error: HardwareId < %d"`.
- **Feature flags** — `"FeatureFlags: %04X"` (0xc0fb9), plus `Flags1..Flags5` (0xc1b39..0xc1b91).
- **Lens code / VF-adjust offset** — `"Read LensCode %02xh"`, `"Set VF Adjust Offset to: %04xh"`.
- **Shutter calibration** — `"Adjust Shutter 8000/4000/2000/1000/500 to %d"` (0xc1010..), `"Adjust Niveau to %d"`, `"Clear Shutter adjust done"`.
- **Meter / BV calibration** — `"Adjust BV10/BV3/BV0/BV-2 done"`, `"Adjust RGB done"`, `"Clear BV done"`, `"Select Channel %d done"`, `"Adjust GNC-Flash and Temperature done"`.
- **Battery fuel-gauge learned values** are kept **in the DS2781/DS2438 chip itself**, not this EEPROM: `batt_verify_correct_registers` (0xc3e24) re-writes ~36 gauge registers (`"Correcting <X> Register"`) from reference values, and `batt_page6_learn` (0xc3aaa) manages the gauge's page-6 CEmpty/ICA learning.

**[inferred]** "Store All Values" / "Clear All Values" (0xc0f5a / 0xc0f41) are the
factory commands that commit or wipe this EEPROM image.

### Secondary interface: factory debug console

**[verified-from-code]** The controller also exposes a **serial debug monitor** on UART2
(SFR 0x374-0x37f, driver `uart2_*` at 0xc7018…). Output is formatted by `debug_printf`
(0xc953c, 27 callers). It has a German/English help menu (e.g. `"Diese Hilfe ausgeben"`
=output this help, `"Versionnummer ausgeben"`=output version, `"Kamera ausloesen"`=release
the camera, `"Software Reset"`, `"Kamera abschalten"`=power off, `"Status ausgeben"`,
`"Alle Abgleichwerte im EEPROM ausgeben/loeschen"`=dump/clear all calibration in EEPROM,
`"32 Byte aus dem/in den EEPROM"`=read/write 32 EEPROM bytes, `"Blitz zuenden"`=fire flash,
`"SV neu setzen"`=set sensitivity, `"Byte in Page vom Akku schreiben"`=write a battery
page byte). `cmd_event_dispatch` (0xc2850) is an indexed dispatcher (code − 0x82, range
0x82-0xca, jump table at 0xc286f) that is **[inferred]** to be this console's command
dispatch. `"unknown command... %d"` (0xc0f2a) is its default.

---

## 4. Bootloader / firmware-update protocol

**[verified-from-code]** (BF547 side `body_cmd06_enter_bootloader`, `body_boot_msg_e0/e1/e2`,
and emu/m9hle.c `m9_boot_reply`). Firmware update works like this:

1. Camera sends command **06**; the controller restarts into its bootloader.
2. The bootloader then drives the transfer with **controller-initiated messages**, each
   answered by the camera from its "body" flash partition:
   - **e0** → camera answers `[e0, 0, length(4 bytes)]` (length of the body program;
     `[e0, 4]` if the partition is absent).
   - **e1, offset(4), n** → camera answers `[e1, 0, n bytes]` from that offset.
   - **e2, status** → camera answers `[e2, 0, x]`; status 0 = programmed OK.
3. The program image is **Motorola S-records** (text). The camera allows ~6 s for the
   whole update.

**[verified-from-code]** The BODY-side normal-run entry checks an EEPROM magic `0x1234`
at 0xdfffe in `reset_handler` (0xfc000): if valid it jumps to `entry_point` (0xd0000) →
`main_loop` (0xc852a); otherwise it takes a recovery path. `main_loop` enters the update
when its `bStartUpdate` flag is set (`"bStartUpdate is true. Starting Firmware-Update"`,
0xc1779). The S-record receiver / flash writer is **[inferred]** to live in the 0xff /
0xd0000 bank (`flash_helper_530` and the recovery path from `reset_handler`); its
individual routines were not fully resolved in this dump.

---

## 5. Safety notes — what controls the shutter and the power rails

**[verified-from-code]**

- **Shutter firing** is done entirely by this controller. The shutter magnets are driven
  by hardware **timers** (SFR 0x380-0x39b) gated onto **GPIO port pins** (SFR
  0x3e0/0x3ec/0x3ed/0x3f0/0x3f4). The key routines are `exposure_execute` (0xcb1dc,
  `"Doing prepared exposure without Request"`), `shutter_wait_xswitch` (0xc6a4a,
  `"Error waiting for X-Switch"`), `shutter_overload_isr` (0xc96e6, `"Shutter-Overload"`,
  `"Attention: bShutterLdOe = 0"`), `shutter_timeout_check` (0xc959c, `"Shutter-Timeout
  expired"`) and `reset_shutter` (0xc968c, `"ResetShutter from CheckShutter()"`). There
  is an overload cutoff and a timeout watchdog on the magnet drive.
- **Release is interlocked on battery state.** The release switch is blocked when the
  battery is weak: `batt_percent_release_gate` (0xc4670, `"Voltage below Threshold,
  blocking Release switch"`), `batt_voltage_threshold_monitor` (0xc3644), and the
  fuel-gauge checks in `batt_page6_learn`/`batt_verify_correct_registers`
  (`"RARC too low..."`, `"ICA too low after Power On, blocking Release switch"`).
- **Power rails** are sequenced by `power_on_init` (0xc8210), `power_off`
  (0xc84ee, `"Camera is going Off"`) and `power_back_comm` (0xc83ec), all driving GPIO
  port 0x3e0 and timers. The controller cuts power when the main switch message (a0) is
  seen, when the main CPU ("Back") stops responding (`"Back does not respond => force
  power off"`), or on low battery from the main loop (`"Power Off by Battery from Main
  Loop"`).
- The CleanSensor function (`cmd_clean_sensor`, 0xc8126) holds the shutter open for
  sensor cleaning only after checking battery percent.

**[inferred]** The `cmd 23` parameter writes and `cmd 19` start-up tables from the camera
feed exposure/shutter-speed and mode values into this shutter/meter path; the camera
cannot fire the shutter directly — it requests, and this controller executes with its own
timing, interlocks and overload protection.
