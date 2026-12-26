#!/bin/sh
# Apply the M9 changes to GDB 16.3's Blackfin simulator source (idempotent: each change is
# skipped when already present).
#   emu/patch-sim.sh && make -C emu/build-sim all-sim CFLAGS="-O3 -flto -mcpu=native"
set -e
ROOT=$(cd "$(dirname "$0")" && pwd)
python3 -I - "$ROOT/src/gdb-16.3/sim" "$ROOT/m9hle.c" "$ROOT/dv-m9.c" <<'EOF'
import sys
sim, hle, dev = sys.argv[1], sys.argv[2], sys.argv[3]

PATCHES = [
    # 1. Build fix: BSD sed (macOS) rejects "p}" without a ';', which leaves the generated
    #    modules.c empty and the simulator crashes in sim_hw_parse.
    ("Makefile.in", "why: BSD sed",
     "s/^\\(sim_install_[a-z_0-9A-Z]*\\).*/\\1/;p}'",
     "s/^\\(sim_install_[a-z_0-9A-Z]*\\).*/\\1/;p;}'"),

    # 2. Bug fix: SIGNEXTEND shifted by the host's long width (64 on macOS arm64) while
    #    casting to 32 bits, so every PC-relative jump/call target came out as 0.
    ("bfin/bfin-sim.c", "why: SIGNEXTEND",
     "#define SIGNEXTEND(v, n) \\\n  (((bs32)(v) << (HOST_LONG_WORD_SIZE - (n))) >> (HOST_LONG_WORD_SIZE - (n)))",
     "#define SIGNEXTEND(v, n) \\\n  ((bs32)((bu32)(v) << (32 - (n))) >> (32 - (n)))"),

    # 3. Let m9hle.c answer memory accesses that no simulated device claims (camera chips on
    #    the external bus, on-chip registers the BF547 model lacks).
    ("bfin/bfin-sim.h", "why: m9_unmapped write",
     "  if (__cnt != __bytes) \\\n    mmu_process_fault (cpu, __taddr, true, false, false, true); \\\n",
     "  if (__cnt != __bytes) \\\n    { \\\n      bu32 __m9v = __v; \\\n"
     "      if (!m9_unmapped (cpu, __taddr, 1, __bytes, &__m9v)) \\\n"
     "        mmu_process_fault (cpu, __taddr, true, false, false, true); \\\n    } \\\n"),
    ("bfin/bfin-sim.h", "why: m9_unmapped read",
     "  if (__cnt != __bytes) \\\n    mmu_process_fault (cpu, __taddr, false, inst, false, true); \\\n",
     "  if (__cnt != __bytes) \\\n    { \\\n      bu32 __m9v = 0; \\\n"
     "      if (!inst && m9_unmapped (cpu, __taddr, 0, __bytes, &__m9v)) \\\n"
     "        __ret = __m9v; \\\n      else \\\n"
     "        mmu_process_fault (cpu, __taddr, false, inst, false, true); \\\n    } \\\n"),
    ("bfin/bfin-sim.h", "why: m9_unmapped decl",
     "extern void bfin_syscall (SIM_CPU *);\n",
     "extern void bfin_syscall (SIM_CPU *);\nextern int m9_unmapped (SIM_CPU *, bu32, int, int, bu32 *);\n"),

    # 4. RedBoot starts the program at interrupt level 15, out of reset. The simulator starts
    #    it in the reset level, where no interrupt (not even the 10 ms tick) can ever run.
    ("bfin/dv-bfin_cec.c", "why: redboot handoff",
     "bool\ncec_is_supervisor_mode (SIM_CPU *cpu)\n",
     "/* M9: the core state RedBoot leaves when it starts a program: supervisor code at IVG15,\n"
     "   reset level left, global interrupt disable bit clear (IMASK still decides).  */\n"
     "void\ncec_m9_redboot_handoff (SIM_CPU *cpu)\n{\n"
     "  struct bfin_cec *cec = CEC_STATE (cpu);\n  cec->ipend = IVG15_B;\n}\n\n"
     "bool\ncec_is_supervisor_mode (SIM_CPU *cpu)\n"),
    ("bfin/dv-bfin_cec.h", "why: redboot handoff decl",
     "extern void cec_return (SIM_CPU *, int ivg);\n",
     "extern void cec_return (SIM_CPU *, int ivg);\nextern void cec_m9_redboot_handoff (SIM_CPU *);\n"),

    # 6. Bug fix: the core timer divided TPERIOD by the prescaler (TSCALE+1) instead of
    #    multiplying, so the camera's 10 ms tick (48000 x 100 cycles) fired every 480 cycles and
    #    the tick handler used all the CPU time. Counting is now in core cycles like the hardware.
    #    M9_TIMER_DIV=n makes the timer n times faster, to boot quicker in the slow simulator.
    ("bfin/dv-bfin_ctimer.c", "why: ctimer m9 div",
     "#include \"dv-bfin_ctimer.h\"\n",
     "#include \"dv-bfin_ctimer.h\"\n#include <stdlib.h>\n\n"
     "/* M9: M9_TIMER_DIV=n runs the core timer n times faster than the hardware.  */\n"
     "static unsigned\nbfin_ctimer_m9_div (void)\n{\n  static unsigned div;\n  if (!div)\n    {\n"
     "      const char *s = getenv (\"M9_TIMER_DIV\");\n      div = s ? (unsigned) strtoul (s, NULL, 0) : 1;\n"
     "      if (!div)\n        div = 1;\n    }\n  return div;\n}\n"),
    ("bfin/dv-bfin_ctimer.c", "why: ctimer count decl",
     "  bu32 scale, ticks;\n  int64_t timeout;\n",
     "  bu32 scale;\n  int64_t timeout;\n"),
    ("bfin/dv-bfin_ctimer.c", "why: ctimer count",
     "  ticks = ctimer->timeout - timeout;\n  ctimer->tcount -= (scale * ticks);\n",
     "  /* M9: TCOUNT drops by one every TSCALE+1 core cycles.  */\n"
     "  ctimer->tcount = ((uint64_t) timeout * bfin_ctimer_m9_div () + scale - 1) / scale;\n"),
    ("bfin/dv-bfin_ctimer.c", "why: ctimer schedule",
     "  bu32 scale = bfin_ctimer_scale (ctimer);\n  ctimer->timeout = (ctimer->tcount / scale) + !!(ctimer->tcount % scale);\n",
     "  /* M9: the event queue counts core cycles; TCOUNT drops every TSCALE+1 of them.  */\n"
     "  ctimer->timeout = (uint64_t) ctimer->tcount * bfin_ctimer_scale (ctimer) / bfin_ctimer_m9_div ();\n"
     "  if (ctimer->timeout == 0)\n    ctimer->timeout = 1;\n"),

    # 7. DMA: support any x_modify (the stock model aborted unless it equalled the element
    #    size). The firmware uses x_modify 0, e.g. to clock the same byte out over SPI.
    ("bfin/dv-bfin_dma.c", "why: dma stride helper",
     "static void\nbfin_dma_process_desc (struct hw *me, struct bfin_dma *dma)\n",
     "/* M9: memory side of a DMA chunk, element by element when x_modify is not the element\n"
     "   size (the stock model only handled contiguous transfers).  */\n"
     "static unsigned\nbfin_dma_m9_mem (struct hw *me, struct bfin_dma *dma, bu8 *buf, unsigned nr_bytes,\n"
     "                 int write)\n{\n  unsigned i, r, n = 0;\n\n"
     "  if (dma->x_modify == (bs16) dma->ele_size)\n"
     "    return write ? sim_write (hw_system (me), dma->curr_addr, buf, nr_bytes)\n"
     "                 : sim_read (hw_system (me), dma->curr_addr, buf, nr_bytes);\n"
     "  for (i = 0; i + dma->ele_size <= nr_bytes; i += dma->ele_size)\n    {\n"
     "      address_word a = dma->curr_addr + (bs32) (i / dma->ele_size) * dma->x_modify;\n"
     "      r = write ? sim_write (hw_system (me), a, buf + i, dma->ele_size)\n"
     "                : sim_read (hw_system (me), a, buf + i, dma->ele_size);\n"
     "      if (r != dma->ele_size)\n        break;\n      n += r;\n    }\n  return n;\n}\n\n"
     "static void\nbfin_dma_process_desc (struct hw *me, struct bfin_dma *dma)\n"),
    ("bfin/dv-bfin_dma.c", "why: dma stride no abort",
     "  if (dma->ele_size != (unsigned) abs (dma->x_modify))\n"
     "    hw_abort (me, \"DMA config (striding) %#x not supported (x_modify: %d)\",\n"
     "\t      dma->config, dma->x_modify);\n",
     "  /* M9: any x_modify is handled by bfin_dma_m9_mem.  */\n"),
    ("bfin/dv-bfin_dma.c", "why: dma stride to mem",
     "      ret = sim_write (hw_system (me), dma->curr_addr, buf, ret);\n",
     "      ret = bfin_dma_m9_mem (me, dma, buf, ret, 1);\n"),
    ("bfin/dv-bfin_dma.c", "why: dma stride from mem",
     "      ret = sim_read (hw_system (me), dma->curr_addr, buf, nr_bytes);\n",
     "      ret = bfin_dma_m9_mem (me, dma, buf, nr_bytes, 0);\n"),
    ("bfin/dv-bfin_dma.c", "why: dma stride peer read",
     "  /* XXX: handle x_modify ...  */\n  ret = sim_read (hw_system (me), dma->curr_addr, dest, nr_bytes);\n",
     "  ret = bfin_dma_m9_mem (me, dma, dest, nr_bytes, 0);\n"),
    ("bfin/dv-bfin_dma.c", "why: dma stride peer write",
     "  /* XXX: handle x_modify ...  */\n  ret = sim_write (hw_system (me), dma->curr_addr, source, nr_bytes);\n",
     "  ret = bfin_dma_m9_mem (me, dma, (bu8 *) (uintptr_t) source, nr_bytes, 1);\n"),
    # The element size must come from the config word the descriptor just loaded (the stock model
    # used the one before it): the firmware's flash->RAM copies (0x90db8, e.g. the PROCESS archive
    # at 0x5abe80) start with an 8-bit config and load WDSIZE_32 from the descriptor.
    ("bfin/dv-bfin_dma.c", "why: dma element size from descriptor",
     "\t*stores[idx] = flows[idx];\n    }\n\n  dma->curr_desc_ptr",
     "\t*stores[idx] = flows[idx];\n\n"
     "      /* M9: the element size is the one of the config word just loaded from the descriptor.  */\n"
     "      dma->ele_size = (dma->config & WDSIZE) == WDSIZE_32 ? 4 : (dma->config & WDSIZE) == WDSIZE_16 ? 2 : 1;\n"
     "    }\n\n  dma->curr_desc_ptr"),
    # Descriptor arrays (DMAFLOW_ARRAY): the next descriptor follows the one just read. The stock model went on at
    # NEXT_DESC_PTR, which arrays do not use, so every second descriptor came from a wrong address (the DNG writer 0x39668).
    ("bfin/dv-bfin_dma.c", "why: dma array flow",
     "  bu16 _flows[9], *flows = _flows;\n\n  HW_TRACE ((me, \"dma starting up %#x\", dma->config));\n",
     "  bu16 _flows[9], *flows = _flows;\n"
     "  int m9_array = (dma->config & DMAFLOW) == DMAFLOW_ARRAY, m9_size = ndsize * 2;   /* M9: before the descriptor changes them */\n\n"
     "  HW_TRACE ((me, \"dma starting up %#x\", dma->config));\n"),
    ("bfin/dv-bfin_dma.c", "why: dma array next",
     "  dma->curr_desc_ptr = dma->next_desc_ptr;\n",
     "  dma->curr_desc_ptr = m9_array ? dma->curr_desc_ptr + m9_size : dma->next_desc_ptr;      /* M9: arrays are read in sequence */\n"),
    # Memory-to-memory copies whose two sides are cut differently (JPEG encoder 0x209a4: rows of a strip -> one block in L1):
    # a chunk must end at the peer's row. The stock model read on past it and the source side never finished.
    ("bfin/dv-bfin_dma.c", "why: dma peer row read",
     "  ret = bfin_dma_m9_mem (me, dma, dest, nr_bytes, 0);\n",
     "  if (nr_bytes > dma->curr_x_count * dma->ele_size)      /* M9: not past the end of this side's row */\n"
     "    nr_bytes = dma->curr_x_count * dma->ele_size;\n"
     "  ret = bfin_dma_m9_mem (me, dma, dest, nr_bytes, 0);\n"),
    ("bfin/dv-bfin_dma.c", "why: dma peer row write",
     "  ret = bfin_dma_m9_mem (me, dma, (bu8 *) (uintptr_t) source, nr_bytes, 1);\n",
     "  if (nr_bytes > dma->curr_x_count * dma->ele_size)      /* M9: not past the end of this side's row */\n"
     "    nr_bytes = dma->curr_x_count * dma->ele_size;\n"
     "  ret = bfin_dma_m9_mem (me, dma, (bu8 *) (uintptr_t) source, nr_bytes, 1);\n"),

    # 8. SPI: the stock model is a stub (no devices, DMA never completes). Every transfer now
    #    goes through m9_spi_xfer() in m9hle.c, which models what sits on each bus (by default
    #    nothing: MISO floats high and reads give 0xff, like real hardware).
    ("bfin/dv-bfin_spi.c", "why: spi m9 decl",
     "#include \"dv-bfin_spi.h\"\n",
     "#include \"dv-bfin_spi.h\"\n\n"
     "/* M9: defined in emu/m9hle.c (tx or rx may be NULL).  */\n"
     "extern void m9_spi_xfer (unsigned base, unsigned flg, unsigned ctl, const unsigned char *tx,\n"
     "                         unsigned char *rx, unsigned n);\n"),
    ("bfin/dv-bfin_spi.c", "why: spi m9 word",
     "#define mmr_name(off) mmr_names[(off) / 4]\n",
     "#define mmr_name(off) mmr_names[(off) / 4]\n\n"
     "/* M9: one core-mode SPI word (8 or 16 bits) through m9_spi_xfer.  */\n"
     "static void\nbfin_spi_m9_word (struct bfin_spi *spi, bu16 tx)\n{\n"
     "  unsigned char o[2] = { tx & 0xff, tx >> 8 }, i[2] = { 0xff, 0xff };\n"
     "  unsigned n = (spi->ctl & SZE) ? 2 : 1;\n\n"
     "  m9_spi_xfer (spi->base, spi->flg, spi->ctl, o, i, n);\n"
     "  spi->rdbr = n == 2 ? (i[0] | (i[1] << 8)) : i[0];\n"
     "  spi->stat |= RXS | SPIF;\n  spi->stat &= ~TXS;\n}\n"),
    ("bfin/dv-bfin_spi.c", "why: spi core tx",
     "\t  spi->stat |= RXS;\n\t  spi->stat &= ~TXS;\n",
     "\t  bfin_spi_m9_word (spi, value);\n"),
    ("bfin/dv-bfin_spi.c", "why: spi core rx",
     "      if (bfin_spi_enabled (spi) && bfin_spi_timod (spi) == RDBR_CORE)\n\tspi->stat &= ~(RXS | TXS);\n",
     "      /* M9: in RDBR_CORE mode a read of RDBR starts the next transfer.  */\n"
     "      if (bfin_spi_enabled (spi) && bfin_spi_timod (spi) == RDBR_CORE)\n"
     "\tbfin_spi_m9_word (spi, spi->tdbr);\n"),
    ("bfin/dv-bfin_spi.c", "why: spi dma rx",
     "  HW_TRACE_DMA_READ ();\n  return 0;\n",
     "  struct bfin_spi *spi = hw_data (me);\n\n  HW_TRACE_DMA_READ ();\n"
     "  if (!bfin_spi_enabled (spi))\n    return 0;\n"
     "  m9_spi_xfer (spi->base, spi->flg, spi->ctl, NULL, dest, nr_bytes);\n"
     "  spi->stat |= SPIF;\n  return nr_bytes;\n"),
    ("bfin/dv-bfin_spi.c", "why: spi dma tx",
     "  HW_TRACE_DMA_WRITE ();\n  return 0;\n",
     "  struct bfin_spi *spi = hw_data (me);\n\n  HW_TRACE_DMA_WRITE ();\n"
     "  if (!bfin_spi_enabled (spi))\n    return 0;\n"
     "  m9_spi_xfer (spi->base, spi->flg, spi->ctl, source, NULL, nr_bytes);\n"
     "  spi->stat |= SPIF;\n  return nr_bytes;\n"),

    # 9. A device that rejects a CPU access (wrong size, missing register) has already raised
    #    the hardware error the chip would raise; the stock code then aborted the instruction,
    #    so it re-ran forever. Drop the access like the hardware does (reads give 0) and report
    #    each device address once.
    ("common/sim-hw.c", "why: rejected access helper",
     "void\nsim_cpu_hw_io_read_buffer (sim_cpu *cpu,\n",
     "/* M9: report a rejected access once per device address.  */\n"
     "static void\nm9_hw_rejected (struct hw *hw, const char *rw, unsigned_word addr, unsigned nr_bytes)\n{\n"
     "  static unsigned_word seen[256];\n  static unsigned n;\n  unsigned i;\n\n"
     "  for (i = 0; i < n; i++)\n    if (seen[i] == addr)\n      return;\n"
     "  if (n < 256)\n    seen[n++] = addr;\n"
     "  fprintf (stderr, \"[m9] %s rejected %s of %u bytes @%#lx (dropped)\\n\", hw_path (hw), rw,\n"
     "           nr_bytes, (unsigned long) addr);\n}\n\n"
     "void\nsim_cpu_hw_io_read_buffer (sim_cpu *cpu,\n"),
    ("common/sim-hw.c", "why: rejected read",
     "    sim_engine_abort (sd, cpu, cia, \"broken CPU read\");\n",
     "    {\n      memset (dest, 0, nr_bytes);\n      m9_hw_rejected (hw, \"read\", addr, nr_bytes);\n    }\n"),
    ("common/sim-hw.c", "why: rejected write",
     "    sim_engine_abort (sd, cpu, cia, \"broken CPU write\");\n",
     "    m9_hw_rejected (hw, \"write\", addr, nr_bytes);\n"),

    # 10. Data watchpoint for m9hle.c (M9_WATCH=lo-hi): every CPU load/store is checked
    #     against one address range.
    ("bfin/bfin-sim.h", "why: m9 watch decl",
     "extern int m9_unmapped (SIM_CPU *, bu32, int, int, bu32 *);\n",
     "extern int m9_unmapped (SIM_CPU *, bu32, int, int, bu32 *);\n"
     "extern bu32 m9_watch_lo, m9_watch_hi;\n"
     "extern void m9_watch_hit (SIM_CPU *, bu32, int, int, bu32);\n"),
    ("bfin/bfin-sim.h", "why: m9 watch write",
     "  BFIN_TRACE_CORE (cpu, __taddr, __bytes, write_map, __v); \\\n",
     "  if (__taddr < m9_watch_hi && __taddr + __bytes > m9_watch_lo) \\\n"
     "    m9_watch_hit (cpu, __taddr, 1, __bytes, __v); \\\n"
     "  BFIN_TRACE_CORE (cpu, __taddr, __bytes, write_map, __v); \\\n"),
    ("bfin/bfin-sim.h", "why: m9 watch read",
     "  BFIN_TRACE_CORE (cpu, __taddr, __bytes, map, __ret); \\\n",
     "  if (!inst && __taddr < m9_watch_hi && __taddr + __bytes > m9_watch_lo) \\\n"
     "    m9_watch_hit (cpu, __taddr, 0, __bytes, __ret); \\\n"
     "  BFIN_TRACE_CORE (cpu, __taddr, __bytes, map, __ret); \\\n"),

    # 11. GPIO: reading a port returned only the output latch; input pins never reached the
    #     program. Reads now ask m9_gpio_read() in m9hle.c for the camera's input pin levels.
    ("bfin/dv-bfin_gpio2.c", "why: gpio m9 decl",
     "#define mmr_base()      offsetof(struct bfin_gpio, fer)\n",
     "#define mmr_base()      offsetof(struct bfin_gpio, fer)\n"
     "/* M9: defined in emu/m9hle.c.  */\n"
     "extern bu16 m9_gpio_read (bu32 base, bu16 latch, bu16 dir, bu16 inen);\n"
     "extern void m9_gpio_written (bu32 base, bu16 latch, bu16 dir);\n"),
    ("bfin/dv-bfin_gpio2.c", "why: gpio m9 read",
     "    case mmr_offset(data):\n    case mmr_offset(clear):\n    case mmr_offset(set):\n"
     "      dv_store_2 (dest, port->data);\n",
     "    case mmr_offset(data):\n    case mmr_offset(clear):\n    case mmr_offset(set):\n"
     "      dv_store_2 (dest, m9_gpio_read (port->base, port->data, port->dir, port->inen));\n"),

    # 12. GPIO: input pins never told the pin interrupt unit when their level changed. After
    #     every port register write, and whenever m9hle.c changes a button, input levels are
    #     recomputed and changes are sent on to the PINTs. Output changes were not visible
    #     outside the port either: after every write m9_gpio_written() gets the output latch
    #     (the sensor board's serial flash on SPI1 has its chip select on a port pin).
    ("bfin/dv-bfin_gpio2.c", "why: gpio m9 fields",
     "  bu32 base;\n\n  /* Only accessed indirectly via dir_{set,clear}.  */\n",
     "  bu32 base;\n  /* M9: input levels last sent to the pin interrupt units.  */\n  bu16 m9_last, m9_valid;\n\n"
     "  /* Only accessed indirectly via dir_{set,clear}.  */\n"),
    ("bfin/dv-bfin_gpio2.c", "why: gpio m9 refresh",
     "extern void m9_gpio_written (bu32 base, bu16 latch, bu16 dir);\n",
     "extern void m9_gpio_written (bu32 base, bu16 latch, bu16 dir);\n"
     "extern void m9_gpio_register (struct hw *me);\n"
     "\n"
     "/* M9: send input pins whose level changed to the pin interrupt units.  */\n"
     "void\n"
     "bfin_gpio_m9_refresh (struct hw *me)\n"
     "{\n"
     "  struct bfin_gpio *port = hw_data (me);\n"
     "  bu16 in = ~port->dir & port->inen;\n"
     "  bu16 now = m9_gpio_read (port->base, port->data, port->dir, port->inen);\n"
     "  bu16 diff = port->m9_valid ? (now ^ port->m9_last) & in : in;\n"
     "  int i;\n"
     "\n"
     "  port->m9_last = now;\n"
     "  port->m9_valid = 1;\n"
     "  for (i = 0; i < 16; ++i)\n"
     "    if (diff & (1 << i))\n"
     "      hw_port_event (me, i, !!(now & (1 << i)));\n"
     "}\n"),
    ("bfin/dv-bfin_gpio2.c", "why: gpio m9 refresh on write",
     "\tbreak;\n      }\n    }\n\n  return nr_bytes;\n}\n",
     "\tbreak;\n      }\n    }\n\n  m9_gpio_written (port->base, port->data, port->dir);\n"
     "  bfin_gpio_m9_refresh (me);\n\n  return nr_bytes;\n}\n"),
    ("bfin/dv-bfin_gpio2.c", "why: gpio m9 register",
     "  set_hw_port_event (me, bfin_gpio_port_event);\n",
     "  set_hw_port_event (me, bfin_gpio_port_event);\n  m9_gpio_register (me);\n"),

    # 22. GPIO: a write to a port's function enable register goes to m9_gpio_fer() too (the
    #     beeper is heard while PB8 is switched to its timer function).
    ("bfin/dv-bfin_gpio2.c", "why: gpio m9 fer decl",
     "#define mmr_base()      offsetof(struct bfin_gpio, fer)\n",
     "extern void m9_gpio_fer (bu32 base, bu16 fer);\n"
     "#define mmr_base()      offsetof(struct bfin_gpio, fer)\n"),
    ("bfin/dv-bfin_gpio2.c", "why: gpio m9 fer",
     "  HW_TRACE_WRITE ();\n\n  switch (mmr_off)\n    {\n    case mmr_offset(fer):\n"
     "    case mmr_offset(data):\n",
     "  HW_TRACE_WRITE ();\n\n  switch (mmr_off)\n    {\n    case mmr_offset(fer):\n"
     "      *value16p = value;\n      m9_gpio_fer (port->base, port->fer);\n      break;\n"
     "    case mmr_offset(data):\n"),

    # 23. General-purpose timers only stored their registers, and the BF54x model has no timer
    #     group registers, so no timer ever ran (the beeper task hung waiting for one). m9hle.c
    #     runs them: it learns each timer device at creation (m9_timer_register) and gets every
    #     register write (m9_timer_written); it answers the group registers and raises each
    #     timer's interrupt on the device's "stat" port.
    ("bfin/dv-bfin_gptimer.c", "why: gptimer m9 decl",
     "struct bfin_gptimer\n{\n",
     "/* M9: defined in emu/m9hle.c.  */\n"
     "extern void m9_timer_written (bu32 base, bu16 config, bu32 period, bu32 width);\n"
     "extern void m9_timer_register (struct hw *me, bu32 base);\n\n"
     "struct bfin_gptimer\n{\n"),
    ("bfin/dv-bfin_gptimer.c", "why: gptimer m9 register",
     "  attach_bfin_gptimer_regs (me, gptimer);\n}\n",
     "  attach_bfin_gptimer_regs (me, gptimer);\n  m9_timer_register (me, gptimer->base);\n}\n"),
    ("bfin/dv-bfin_gptimer.c", "why: gptimer m9 written",
     "  return nr_bytes;\n}\n\nstatic unsigned\nbfin_gptimer_io_read_buffer",
     "  m9_timer_written (gptimer->base, gptimer->config, gptimer->period, gptimer->width);\n"
     "  return nr_bytes;\n}\n\nstatic unsigned\nbfin_gptimer_io_read_buffer"),

    # 13. Pin interrupt unit (PINT): pin changes were ignored ("XXX: TODO"), and the set/clear
    #     registers did the opposite of their names. Implemented after the BF54x hardware
    #     reference: ASSIGN picks a port byte per lane, EDGE/INVERT select rising-edge or
    #     active-high (inverted: falling-edge or active-low), LATCH/REQUEST are write-1-to-clear,
    #     and the interrupt output is LATCH & MASK.
    ("bfin/dv-bfin_pint.c", "why: pint m9 pins field",
     "  bu32 mask, edge, invert;\n",
     "  bu32 mask, edge, invert;\n  /* M9: raw levels of the pins, one bit per PINT bit.  */\n  bu32 pins;\n"),
    ("bfin/dv-bfin_pint.c", "why: pint m9 update",
     "#define mmr_name(off) mmr_names[(off) / 4]\n",
     "#define mmr_name(off) mmr_names[(off) / 4]\n"
     "\n"
     "/* M9: level-sensitive bits stay latched while their input is active; the interrupt output\n"
     "   follows LATCH & MASK.  */\n"
     "static void\n"
     "bfin_pint_m9_update (struct hw *me, struct bfin_pint *pint)\n"
     "{\n"
     "  pint->latch |= ~pint->edge & (pint->pins ^ pint->invert);\n"
     "  hw_port_event (me, 0, !!(pint->latch & pint->mask));\n"
     "}\n"),
    ("bfin/dv-bfin_pint.c", "why: pint m9 write",
     "    case mmr_offset(request):\n    case mmr_offset(assign):\n    case mmr_offset(pinstate):\n"
     "    case mmr_offset(latch):\n      *valuep = value;\n      break;\n"
     "    case mmr_offset(mask_set):\n      dv_w1c_4 (&pint->mask, value, -1);\n      break;\n"
     "    case mmr_offset(mask_clear):\n      pint->mask |= value;\n      break;\n"
     "    case mmr_offset(edge_set):\n      dv_w1c_4 (&pint->edge, value, -1);\n      break;\n"
     "    case mmr_offset(edge_clear):\n      pint->edge |= value;\n      break;\n"
     "    case mmr_offset(invert_set):\n      dv_w1c_4 (&pint->invert, value, -1);\n      break;\n"
     "    case mmr_offset(invert_clear):\n      pint->invert |= value;\n      break;\n",
     "    case mmr_offset(request):\n    case mmr_offset(latch):\n      pint->latch &= ~value;\n      break;\n"
     "    case mmr_offset(assign):\n      *valuep = value;\n      break;\n"
     "    case mmr_offset(pinstate):\n      break;\n"
     "    case mmr_offset(mask_set):\n      pint->mask |= value;\n      break;\n"
     "    case mmr_offset(mask_clear):\n      pint->mask &= ~value;\n      break;\n"
     "    case mmr_offset(edge_set):\n      pint->edge |= value;\n      break;\n"
     "    case mmr_offset(edge_clear):\n      pint->edge &= ~value;\n      break;\n"
     "    case mmr_offset(invert_set):\n      pint->invert |= value;\n      break;\n"
     "    case mmr_offset(invert_clear):\n      pint->invert &= ~value;\n      break;\n"),
    ("bfin/dv-bfin_pint.c", "why: pint m9 write update",
     "#if 0\n  /* If updating masks, make sure we send updated port info.  */\n",
     "  bfin_pint_m9_update (me, pint);\n\n#if 0\n  /* If updating masks, make sure we send updated port info.  */\n"),
    ("bfin/dv-bfin_pint.c", "why: pint m9 read",
     "    case mmr_offset(request):\n    case mmr_offset(assign):\n    case mmr_offset(pinstate):\n"
     "    case mmr_offset(latch):\n      dv_store_4 (dest, *valuep);\n      break;\n",
     "    case mmr_offset(request):\n      dv_store_4 (dest, pint->latch & pint->mask);\n      break;\n"
     "    case mmr_offset(latch):\n      dv_store_4 (dest, pint->latch);\n      break;\n"
     "    case mmr_offset(pinstate):\n      dv_store_4 (dest, pint->pins ^ pint->invert);\n      break;\n"
     "    case mmr_offset(assign):\n      dv_store_4 (dest, *valuep);\n      break;\n"),
    ("bfin/dv-bfin_pint.c", "why: pint m9 port event",
     "  /* XXX: TODO.  */\n}\n",
     "  /* M9: lanes 0 and 2 take the low byte (pins 0-7) and lanes 1 and 3 the high byte (8-15) of\n"
     "     the port their ASSIGN field selects; my_port encodes (port << 8) + pin.  */\n"
     "  struct bfin_pint *pint = hw_data (me);\n"
     "  bu32 bmap = my_port >> 8, piq = my_port & 0xff;\n"
     "  int lane;\n"
     "\n"
     "  for (lane = 0; lane < 4; ++lane)\n"
     "    {\n"
     "      bu32 bit, was;\n"
     "\n"
     "      if ((bu32) (lane & 1) != piq / 8\n"
     "\t  || ((pint->assign >> (8 * lane)) & 0xff) != bmap)\n"
     "\tcontinue;\n"
     "      bit = 1u << (8 * lane + piq % 8);\n"
     "      was = (pint->pins ^ pint->invert) & bit;\n"
     "      if (level)\n"
     "\tpint->pins |= bit;\n"
     "      else\n"
     "\tpint->pins &= ~bit;\n"
     "      if ((pint->edge & bit) && !was && ((pint->pins ^ pint->invert) & bit))\n"
     "\tpint->latch |= bit;\n"
     "    }\n"
     "  bfin_pint_m9_update (me, pint);\n"
     "}\n"),

    #     The pins are wired to the unit by ASSIGN: keep the level of every port pin, so that the lanes
    #     show the port they are switched to (they kept the old port's levels, and the first change of a
    #     pin could be lost: opening the bottom plate, PA15, was not noticed; 2026-12-23).
    ("bfin/dv-bfin_pint.c", "why: pint m9 levels field",
     "  /* Order after here is important -- matches hardware MMR layout.  */\n  bu32 mask_set;\n",
     "  /* M9: raw levels of all the port pins wired to the unit, one word per port.  */\n  bu32 level[8];\n\n"
     "  /* Order after here is important -- matches hardware MMR layout.  */\n  bu32 mask_set;\n"),
    ("bfin/dv-bfin_pint.c", "why: pint m9 levels",
     "static unsigned\nbfin_pint_io_write_buffer (",
     "/* M9: ASSIGN is written: the lanes take the levels of their new ports.  */\n"
     "static void\n"
     "bfin_pint_m9_assign (struct bfin_pint *pint, bu32 assign)\n"
     "{\n"
     "  int lane;\n"
     "\n"
     "  for (lane = 0; lane < 4; ++lane)\n"
     "    {\n"
     "      bu32 bmap = (assign >> (8 * lane)) & 0xff;\n"
     "      if (bmap < 8)\n"
     "\tpint->pins = (pint->pins & ~(0xffu << (8 * lane)))\n"
     "\t\t     | ((pint->level[bmap] >> (8 * (lane & 1))) & 0xff) << (8 * lane);\n"
     "    }\n"
     "}\n"
     "\n"
     "static unsigned\nbfin_pint_io_write_buffer ("),
    ("bfin/dv-bfin_pint.c", "why: pint m9 levels assign",
     "  HW_TRACE_WRITE ();\n",
     "  HW_TRACE_WRITE ();\n\n  if (mmr_off == mmr_offset(assign))\n    bfin_pint_m9_assign (pint, value);\n"),
    ("bfin/dv-bfin_pint.c", "why: pint m9 levels event",
     "\t\t      int source_port, int level)\n{\n",
     "\t\t      int source_port, int level)\n{\n"
     "  bu32 *m9_port = &((struct bfin_pint *) hw_data (me))->level[(my_port >> 8) & 7];\n"
     "  *m9_port = level ? *m9_port | 1u << (my_port & 15) : *m9_port & ~(1u << (my_port & 15));\n"
     "\n"),

    # 14. BF54x SIC: interrupts of the second and third SIC banks were recorded in bank 0.
    ("bfin/dv-bfin_sic.c", "why: sic 54x banks",
     "    case 1: bfin_sic_port_event (me, &sic->bf54x.isr0, bit, level); break;\n"
     "    case 2: bfin_sic_port_event (me, &sic->bf54x.isr0, bit, level); break;\n",
     "    case 1: bfin_sic_port_event (me, &sic->bf54x.isr1, bit, level); break;\n"
     "    case 2: bfin_sic_port_event (me, &sic->bf54x.isr2, bit, level); break;\n"),

    # 15. BF54x: the SD host registers were plain RAM ("RSI stub"), so the card driver polled a
    #     status that never changed. Removed; the bfin_sdh device (16, 17) answers them.
    ("bfin/machs.c", "why: bf54x sdh stub",
     "  LAYOUT (0xFFC03900, 0x100, read_write),\t/* RSI stub */\n",
     "  /* M9: SD host (0xFFC03900) is the bfin_sdh device, emu/dv-m9.c.  */\n"),

    # 16. BF547: an SD host at 0xFFC03900 (DMA channel 22's "sdh" peripheral) and the rotary
    #     counter at 0xFFC04200 (the thumbwheel); their interrupt lines are already in the SIC table.
    ("bfin/machs.c", "why: bf547 sdh device",
     "  DEVICE (0xFFC03B00, BFIN_MMR_NFC_SIZE,       \"bfin_nfc\"),\n};\n#define bf548_dev bf547_dev\n",
     "  DEVICE (0xFFC03900, 0x100,                   \"bfin_sdh\"),\t/* M9 */\n"
     "  DEVICE (0xFFC04200, 0x20,                    \"bfin_counter@0\"),\t/* M9 */\n"
     "  DEVICE (0xFFC03B00, BFIN_MMR_NFC_SIZE,       \"bfin_nfc\"),\n};\n#define bf548_dev bf547_dev\n"),

    # 17. Those two devices (emu/dv-m9.c), registered as more device types of the NFC file so the
    #     generated device table needs no change.
    ("bfin/dv-bfin_nfc.c", "why: m9 devices",
     "const struct hw_descriptor dv_bfin_nfc_descriptor[] =\n{\n  {\"bfin_nfc\", bfin_nfc_finish,},\n",
     f"#include \"{dev}\"\n\nconst struct hw_descriptor dv_bfin_nfc_descriptor[] =\n{{\n"
     "  {\"bfin_nfc\", bfin_nfc_finish,},\n  {\"bfin_sdh\", bfin_m9_sdh_finish,},\n"
     "  {\"bfin_counter\", bfin_m9_cnt_finish,},\n"),

    # 18. CFI flash: the Intel command set answered "read device ID" with a fixed 0xad. The M9's
    #     flash driver (0xbb084) only accepts its own chip, an Intel 28F128P30T (0x8818), and
    #     otherwise finds no flash partitions. Take the ID from an optional "device-id" property.
    ("common/dv-cfi.c", "why: cfi device id",
     "\t  /* XXX: Push to device tree ?  */\n\t  cfi_encode_16bit (dest, 0xad);",
     "\t  cfi_encode_16bit (dest, hw_find_property (me, \"device-id\")\n"
     "\t\t\t\t  ? hw_find_integer_property (me, \"device-id\") : 0xad);"),

    # 20. CFI flash: the Intel command set lacked buffered programming (0xE8: word count less
    #     one, the words, 0xD0), which is how the M9's flash driver writes (32 words at a time),
    #     so nothing it programmed reached the flash. Also: a new command is accepted while the
    #     status register is shown (as on the chip), 0x70 shows the status register, and status
    #     reads clear the upper byte.
    ("common/dv-cfi.c", "why: cfi buffer fields",
     "  unsigned char *erase_region_info;\n  struct cfi_erase_region *erase_regions;\n};\n",
     "  unsigned char *erase_region_info;\n  struct cfi_erase_region *erase_regions;\n\n"
     "  /* M9: buffered programming: words still to come (-1: the count comes next) and the\n"
     "     words received so far.  */\n"
     "  int buf_left;\n  unsigned buf_n, buf_off[512];\n  unsigned char buf_val[512][4];\n};\n"),
    ("common/dv-cfi.c", "why: cfi buffer command",
     "    case CFI_STATE_READ:\n    case CFI_STATE_READ_ID:\n      switch (value)\n\t{\n"
     "\tcase INTEL_CMD_ERASE_BLOCK:\n",
     "    case CFI_STATE_READ:\n    case CFI_STATE_READ_ID:\n    case CFI_STATE_STATUS:\n"
     "      switch (value)\n\t{\n"
     "\tcase INTEL_CMD_STATUS_READ:\n\t  cfi->state = CFI_STATE_STATUS;\n\t  break;\n"
     "\tcase INTEL_CMD_WRITE_BUFFER:\n\t  cfi->state = CFI_STATE_WRITE_BUFFER;\n"
     "\t  cfi->buf_left = -1;\n\t  cfi->buf_n = 0;\n\t  cfi->status |= INTEL_SR_DWS;\n\t  break;\n"
     "\tcase INTEL_CMD_ERASE_BLOCK:\n"),
    ("common/dv-cfi.c", "why: cfi buffer confirm",
     "    case CFI_STATE_PROTECT:\n      switch (value)\n",
     "    case CFI_STATE_WRITE_BUFFER_CONFIRM:\n"
     "      if (value == INTEL_CMD_WRITE_BUFFER_CONFIRM)\n\t{\n\t  unsigned i, j;\n\n"
     "\t  /* NOR flash can only go from 1 to 0.  */\n"
     "\t  for (i = 0; i < cfi->buf_n; ++i)\n\t    for (j = 0; j < cfi->width; ++j)\n"
     "\t      cfi->data[cfi->buf_off[i] + j] &= cfi->buf_val[i][j];\n"
     "\t  cfi->status &= ~(INTEL_SR_PS | INTEL_SR_ES);\n\t}\n"
     "      else\n\tcfi->status |= INTEL_SR_PS | INTEL_SR_ES;\n"
     "      cfi->state = CFI_STATE_STATUS;\n      break;\n\n"
     "    case CFI_STATE_PROTECT:\n      switch (value)\n"),
    ("common/dv-cfi.c", "why: cfi buffer words",
     "      cfi->state = CFI_STATE_STATUS;\n\n      return nr_bytes;\n    }\n\n  value = ssource[0];\n",
     "      cfi->state = CFI_STATE_STATUS;\n\n      return nr_bytes;\n    }\n\n"
     "  /* M9: buffered programming: first the word count less one, then the words.  */\n"
     "  if (cfi->state == CFI_STATE_WRITE_BUFFER)\n    {\n"
     "      if (cfi->buf_left < 0)\n\t{\n"
     "\t  cfi->buf_left = (ssource[0] | (nr_bytes > 1 ? ssource[1] << 8 : 0)) + 1;\n"
     "\t  if (cfi->buf_left > 512)\n\t    {\n"
     "\t      cfi->status |= INTEL_SR_PS | INTEL_SR_ES;\n\t      cfi->state = CFI_STATE_STATUS;\n\t    }\n\t}\n"
     "      else\n\t{\n"
     "\t  memcpy (cfi->buf_val[cfi->buf_n], ssource, nr_bytes > 4 ? 4 : nr_bytes);\n"
     "\t  cfi->buf_off[cfi->buf_n++] = offset;\n"
     "\t  if (--cfi->buf_left == 0)\n\t    cfi->state = CFI_STATE_WRITE_BUFFER_CONFIRM;\n\t}\n"
     "      HW_TRACE ((me, \"buffer write %#x\", offset));\n      return nr_bytes;\n    }\n\n"
     "  value = ssource[0];\n"),
    ("common/dv-cfi.c", "why: cfi buffer status",
     "    case CFI_STATE_STATUS:\n    case CFI_STATE_ERASE:\n      *sdest = cfi->status;\n",
     "    case CFI_STATE_STATUS:\n    case CFI_STATE_ERASE:\n    case CFI_STATE_WRITE_BUFFER:\n"
     "    case CFI_STATE_WRITE_BUFFER_CONFIRM:\n      memset (sdest, 0, nr_bytes);\n"
     "      *sdest = cfi->status;\n"),

    # 21. CFI flash: a writable flash file ("file <path> rw") needs posix_fallocate, which macOS
    #     lacks, so the flash was never written back and changes were lost at exit. Size the
    #     file with ftruncate instead and keep the shared mapping.
    ("common/dv-cfi.c", "why: cfi write back",
     "#if defined (HAVE_MMAP) && defined (HAVE_POSIX_FALLOCATE)\n      posix_fallocate (fd, 0, cfi->dev_size);\n",
     "#if defined (HAVE_MMAP)\n#ifdef HAVE_POSIX_FALLOCATE\n      posix_fallocate (fd, 0, cfi->dev_size);\n"
     "#else\n      if (lseek (fd, 0, SEEK_END) < (off_t) cfi->dev_size\n"
     "\t  && ftruncate (fd, cfi->dev_size) != 0)\n"
     "\thw_abort (me, \"unable to extend the flash file: %s\", strerror (errno));\n#endif\n"),

    # 5. Include m9hle.c and call m9_hle() before every instruction.
    ("bfin/interp.c", "why: m9hle include",
     "#include \"dv-bfin_mmu.h\"\n",
     f"#include \"dv-bfin_mmu.h\"\n\n#include \"{hle}\"\n"),
    ("bfin/interp.c", "why: m9hle hook",
     "  BFIN_CPU_STATE.did_jump = false;\n\n  insn_len = interp_insn_bfin (cpu, oldpc);",
     "  BFIN_CPU_STATE.did_jump = false;\n\n  if (m9_hle (cpu, oldpc))\n    return oldpc;\n\n"
     "  insn_len = interp_insn_bfin (cpu, oldpc);"),
]

for rel, name, old, new in PATCHES:
    path = f"{sim}/{rel}"
    s = open(path).read()
    if new in s:
        print(f"ok       {rel}  ({name[5:]})")
        continue
    if s.count(old) != 1:
        sys.exit(f"cannot apply '{name[5:]}' to {path}: source differs; update emu/patch-sim.sh")
    open(path, "w").write(s.replace(old, new, 1))
    print(f"patched  {rel}  ({name[5:]})")
EOF
