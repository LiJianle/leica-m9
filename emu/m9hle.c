#include <ctype.h>
/* Leica M9 high-level emulation hooks for GDB's Blackfin simulator (sim/bfin).
   emu/patch-sim.sh makes sim/bfin/interp.c include this file and call m9_hle() before every
   instruction.

   On the camera, RedBoot runs first and leaves a "virtual vector" call table at 0x03ffff00
   that the main program (BF547) calls for console output, flash configuration and FIS
   (flash partition) lookups. Nothing provides that table in the simulator, so we fill it with
   addresses of stubs. Execution of a stub is intercepted here, logged, and answered in C.

   Environment variables:
     M9_MAX_INSNS=n     stop after n instructions (and dump memory, see M9_DUMP)
     M9_STOP_AT_HALT=1  with M9_MAX_INSNS: also stop as soon as the program is in "halt: jump halt"
                        (the unit tests end that way; without this they spin up to the limit)
     M9_FAST_DIV=1      compute the firmware's __udivsi3 directly (updates check their file faster)
     M9_PC_SAMPLE=n     print the PC every n instructions
     M9_DUMP=path       on stop, write the 64 MB of DDR to path
     M9_QUIET_SLOTS=1   do not log stub calls (console output is always printed)
     M9_TRACE_PCS=a,b   print registers and call chain when these addresses (hex) are reached
     M9_WATCH=lo-hi     print every CPU load/store in [lo, hi) (hex) with pc and call chain
     M9_SPI_LOG=1       print every SPI transfer
     M9_MSG_LOG=1       print every message one task sends another
     M9_QUIET_MMR=1     do not log first accesses to registers no device answers
     M9_STRICT=1        let such accesses fault as on real hardware
     M9_GPIO=A15=1,...  fixed input pin levels (see m9_gpio_read)
     M9_KEYS=menu@3000  press buttons at simulated times in ms (see m9_keys)
     M9_SHOTS=2000,...  save the UI framebuffer at simulated times in ms (see m9_shot)
     M9_FB=a M9_OFF_PC=a  where the program keeps its screen and where it switches off (hex)
     M9_SD=card.img     put an SD card in the slot: a raw disk image (emu/mksd.py makes one)
     M9_SD_LOG=1        print the SD card commands and data transfers
     M9_MCU_LOG=1       print the commands sent to the top-cover controller (SPI0)
     M9_MCU_SEND=t:hex  the controller sends a message at a simulated time (see m9_events_init)
     M9_NVRAM=path      keep the controller's non-volatile memory (camera settings) in a file
     M9_RTC=path        keep the clock offset the camera sets in a file (see m9_rtc_read)
     M9_FIS=path        flash partition directory (emu/mkflash.py; see m9_fis_op)
     M9_FIS_HIDE=a,b    partitions the program must not see (run.sh: bf.ar)
     M9_PROM=path       the sensor board's serial flash, 256 KB (emu/mkflash.py; see m9_prom_byte)
     M9_BODY=path       where the controller's bootloader keeps a program the camera sends it
     M9_KEY_LOG=1       print pin interrupt and port state with key presses and screenshots
     M9_LIVE_IN/OUT=fd  interactive mode for emu/live.py (see m9_tick)
     M9_PCLOG=from:n    print the pc (and IPEND) of n instructions starting at instruction from
     M9_SCENE=photo.dng pressing the release takes this picture (see m9cap.c)
     M9_COVER=path      record which instruction addresses ran (see m9_cov_save); tools/cover.py reads it  */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <errno.h>
#include <time.h>
#include "devices.h"                     /* hw_port_event */

static void m9_live_send (char type, const void *p, unsigned n);
static void m9_fg_exposed (SIM_DESC sd);        /* the controller's part after an exposure, see m9_fg_release */
static int m9_fg_busy;                         /* it is taking a picture for the finger of the live command h */
static void m9_cap_init (SIM_CPU *cpu);         /* m9cap.c */
static void m9_cap_quit (void);
static int m9_power_off;
static bu32 m9_fb_addr = 0x9fe400, m9_off_pc = 0x72b02;      /* firmware 1.216 of the M9; M9_FB, M9_OFF_PC (hex) for another program: emu/run.sh */
static double m9_power_off_at;

#define M9_VV_TABLE   0x03ffff00u  /* RedBoot call table, 64 slots */
#define M9_VV_SLOTS   64
/* Stub addresses are only ever jumped to, never fetched: m9_hle() answers them first. They sit
   in the flash area RedBoot occupies on the camera (0x20000000-0x2031ffff, below the first
   partition), because the program's CPLB setup only lets code run from DDR 0-8 MB and the first
   4 MB of flash; a stub in high DDR would be an instruction CPLB miss.  */
#define M9_STUBS      0x202ff000u  /* one stub address per table slot */
#define M9_COMM_STUBS 0x202ff200u  /* stubs for the 8 comm procs */
#define M9_COMM       0x03fffb00u  /* console "comm procs" struct the console slots point to */
#define M9_DDR_SIZE   0x04000000u

static int m9_inited;
static void m9_trace_init (void);
static void m9_watch_init (void);
static void m9_fis_load (void);
static unsigned long long m9_insns, m9_max, m9_sample;
static int m9_quiet, m9_msg_log, m9_stop_halt, m9_fast_div;
#define M9_UDIV_CODE 0xe0a36900u     /* first word of __udivsi3 at 0xb4a4c */
static bu32 m9_last_pc = 1;
static unsigned long long m9_pclog_from, m9_pclog_n;
static SIM_DESC m9_sd;
static void m9_events_init (SIM_CPU *cpu);
static double m9_now_ms (SIM_CPU *cpu);
static int m9_gpt_group (bu32 addr, int write, bu32 *val);

/* M9_COVER=path: a bitmap with one bit per halfword for 0-2 MB of DDR (where the program runs)
   followed by one for the 128 KB of L1 instruction SRAM at 0xffa00000. Bits are OR-ed into the
   file, so several runs accumulate; it is written every 2^26 instructions and at exit.  */
#define M9_COV_DDR (0x200000u >> 1)
#define M9_COV_L1  (0x20000u >> 1)
#define M9_COV_BYTES ((M9_COV_DDR + M9_COV_L1) / 8)
static unsigned char *m9_cov;
static const char *m9_cov_path;

static void
m9_cov_save (void)
{
  unsigned char *old;
  FILE *f;
  size_t i;

  if (!m9_cov || !(old = calloc (M9_COV_BYTES, 1)))
    return;
  if ((f = fopen (m9_cov_path, "rb")))
    {
      if (fread (old, 1, M9_COV_BYTES, f) != M9_COV_BYTES)
        memset (old, 0, M9_COV_BYTES);
      fclose (f);
    }
  for (i = 0; i < M9_COV_BYTES; i++)
    old[i] |= m9_cov[i];
  if ((f = fopen (m9_cov_path, "wb")))
    {
      fwrite (old, 1, M9_COV_BYTES, f);
      fclose (f);
    }
  free (old);
}

static inline void
m9_cov_mark (bu32 pc)
{
  bu32 i;

  if (pc < 0x200000u)
    i = pc >> 1;
  else if (pc - 0xffa00000u < 0x20000u)
    i = M9_COV_DDR + ((pc - 0xffa00000u) >> 1);
  else
    return;
  m9_cov[i >> 3] |= 1 << (i & 7);
}

static void
m9_init (SIM_CPU *cpu)
{
  const char *s;
  int i;

  m9_inited = 1;
  m9_sd = CPU_STATE (cpu);
  cec_m9_redboot_handoff (cpu);
  m9_fast_div = getenv ("M9_FAST_DIV") != NULL;
  if ((s = getenv ("M9_FB"))) m9_fb_addr = strtoul (s, NULL, 16);
  if ((s = getenv ("M9_OFF_PC"))) m9_off_pc = strtoul (s, NULL, 16);
  m9_stop_halt = getenv ("M9_STOP_AT_HALT") != NULL;
  m9_max = (s = getenv ("M9_MAX_INSNS")) ? strtoull (s, NULL, 0) : 0;
  m9_sample = (s = getenv ("M9_PC_SAMPLE")) ? strtoull (s, NULL, 0) : 0;
  m9_quiet = getenv ("M9_QUIET_SLOTS") != NULL;
  m9_trace_init ();
  m9_watch_init ();
  m9_fis_load ();
  m9_msg_log = getenv ("M9_MSG_LOG") != NULL;
  m9_cap_init (cpu);
  atexit (m9_cap_quit);
  m9_events_init (cpu);
  if ((s = getenv ("M9_PCLOG")))
    sscanf (s, "%llu:%llu", &m9_pclog_from, &m9_pclog_n);
  if ((m9_cov_path = getenv ("M9_COVER")) && (m9_cov = calloc (M9_COV_BYTES, 1)))
    atexit (m9_cov_save);

  for (i = 0; i < M9_VV_SLOTS; i++)
    PUT_LONG (M9_VV_TABLE + 4 * i, M9_STUBS + 4 * i);
  /* data slots: console and debug channel point at a comm-procs struct
     {ch_data, write, read, putc, getc, control, dbg_isr, getc_timeout} */
  PUT_LONG (M9_VV_TABLE + 0x14, M9_COMM);
  PUT_LONG (M9_VV_TABLE + 0x18, M9_COMM);
  PUT_LONG (M9_COMM, 0);
  for (i = 1; i < 8; i++)
    PUT_LONG (M9_COMM + 4 * i, M9_COMM_STUBS + 4 * i);
  /* slot 0x38 is read as a string (RedBoot version, "... - built <date>"): leave it empty */
  PUT_LONG (M9_VV_TABLE + 0x38, 0);
}

/* Debug reads that bypass the CPU's access checks (GET_LONG can raise an exception).  */
static bu32
m9_peek32 (SIM_CPU *cpu, bu32 addr)
{
  unsigned char b[4] = { 0, 0, 0, 0 };

  sim_read (CPU_STATE (cpu), addr, b, 4);
  return b[0] | (b[1] << 8) | (b[2] << 16) | ((bu32) b[3] << 24);
}

static void
m9_dump (SIM_CPU *cpu)
{
  SIM_DESC sd = CPU_STATE (cpu);
  const char *path = getenv ("M9_DUMP");
  unsigned char *buf;
  FILE *f;
  int i;

  fprintf (stderr, "\n[m9] stop at pc %08x after %llu insns (%.0f ms simulated); R0-R7:", PCREG,
           m9_insns, m9_now_ms (cpu));
  for (i = 0; i < 8; i++)
    fprintf (stderr, " %08x", DREG (i));
  fprintf (stderr, "\n[m9] P0-P5 SP FP:");
  for (i = 0; i < 8; i++)
    fprintf (stderr, " %08x", PREG (i));
  fprintf (stderr, "  RETS %08x\n", RETSREG);
  fprintf (stderr, "[m9] IMASK %08x IPEND %08x ILAT %08x  TCNTL %08x TCOUNT %08x  SIC_IMASK %08x %08x %08x\n",
           m9_peek32 (cpu, 0xffe02104), m9_peek32 (cpu, 0xffe02108), m9_peek32 (cpu, 0xffe0210c),
           m9_peek32 (cpu, 0xffe03000), m9_peek32 (cpu, 0xffe0300c),
           m9_peek32 (cpu, 0xffc0010c), m9_peek32 (cpu, 0xffc00110), m9_peek32 (cpu, 0xffc00114));
  if (!path)
    return;
  buf = malloc (M9_DDR_SIZE);
  if (!buf)
    return;
  sim_read (sd, 0, buf, M9_DDR_SIZE);
  if ((f = fopen (path, "wb")))
    {
      fwrite (buf, 1, M9_DDR_SIZE, f);
      fclose (f);
      fprintf (stderr, "[m9] DDR written to %s\n", path);
    }
  free (buf);
}

/* Accesses that hit no simulated device or memory. The BF547 model leaves some on-chip
   registers out (e.g. the timer group enable at 0xffc01680), and the camera's own chips on the
   external bus (FPGA, ...) are not there at all. Inside these windows we act as plain memory
   and log the first access to each address, so the program keeps running and we learn which
   hardware it talks to. Anything else still faults like on real hardware.  */
#define M9_SOFT_SLOTS 65536
static struct { bu32 addr; unsigned char val, used; } m9_soft[M9_SOFT_SLOTS];

static int
m9_soft_window (bu32 addr)
{
  return (addr >= 0xffc00000u && addr < 0xffe00000u)   /* system + core MMRs */
      || (addr >= 0x24000000u && addr < 0x30000000u);  /* async banks 1-3 */
}

static unsigned char *
m9_soft_byte (bu32 addr, int *fresh)
{
  unsigned i = (addr * 2654435761u) % M9_SOFT_SLOTS, n;
  for (n = 0; n < M9_SOFT_SLOTS; n++, i = (i + 1) % M9_SOFT_SLOTS)
    {
      if (m9_soft[i].used && m9_soft[i].addr == addr)
        return *fresh = 0, &m9_soft[i].val;
      if (!m9_soft[i].used)
        {
          m9_soft[i].used = 1;
          m9_soft[i].addr = addr;
          m9_soft[i].val = 0;
          return *fresh = 1, &m9_soft[i].val;
        }
    }
  abort ();
}

/* called from the memory access macros in bfin-sim.h when nothing answered */
int
m9_unmapped (SIM_CPU *cpu, bu32 addr, int write, int bytes, bu32 *val)
{
  int i, fresh = 0, f;
  bu32 v = 0;

  if (!m9_soft_window (addr) || getenv ("M9_STRICT"))
    return 0;
  if (m9_gpt_group (addr, write, val))
    return 1;
  for (i = 0; i < bytes; i++)
    {
      unsigned char *b = m9_soft_byte (addr + i, &f);
      fresh |= f;
      if (write)
        *b = (*val >> (8 * i)) & 0xff;
      else
        v |= (bu32) *b << (8 * i);
    }
  if (!write)
    *val = v;
  if (fresh && !getenv ("M9_QUIET_MMR"))
    fprintf (stderr, "[m9] no device: %s%d @%08x %s %08x  (pc %08x)\n", write ? "write" : "read",
             bytes * 8, addr, write ? "=" : "->", *val, PCREG);
  return 1;
}

/* M9_TRACE_PCS=a,b,...: when execution reaches one of these addresses, print the registers
   and the call chain (LINK frames: [FP] = caller's FP, [FP+4] = return address).  */
#define M9_MAX_TRACE_PCS 32
static bu32 m9_trace_pcs[M9_MAX_TRACE_PCS];
static int m9_ntrace_pcs;

static void
m9_trace_init (void)
{
  const char *s = getenv ("M9_TRACE_PCS");
  char *end;

  while (s && *s && m9_ntrace_pcs < M9_MAX_TRACE_PCS)
    {
      m9_trace_pcs[m9_ntrace_pcs++] = strtoul (s, &end, 16);
      s = *end ? end + 1 : end;
    }
}

static void
m9_trace_hit (SIM_CPU *cpu, bu32 pc)
{
  bu32 fp = FPREG, i;

  fprintf (stderr, "[m9] reached %08x after %llu insns; R0-R3 %08x %08x %08x %08x RETS %08x SP %08x\n",
           pc, m9_insns, DREG (0), DREG (1), DREG (2), DREG (3), RETSREG, SPREG);
  if (DREG (1) < M9_DDR_SIZE && !(DREG (1) & 3))
    fprintf (stderr, "[m9]   [R1]: %08x %08x %08x %08x %08x %08x\n", m9_peek32 (cpu, DREG (1)),
             m9_peek32 (cpu, DREG (1) + 4), m9_peek32 (cpu, DREG (1) + 8), m9_peek32 (cpu, DREG (1) + 12),
             m9_peek32 (cpu, DREG (1) + 16), m9_peek32 (cpu, DREG (1) + 20));
  fprintf (stderr, "[m9]   call chain:");
  for (i = 0; i < 12 && fp >= 0x1000 && fp < M9_DDR_SIZE && !(fp & 3); i++)
    {
      fprintf (stderr, " %08x", m9_peek32 (cpu, fp + 4));
      fp = m9_peek32 (cpu, fp);
    }
  fprintf (stderr, "\n");
}

/* M9_WATCH=lo-hi (hex, hi exclusive): log CPU loads and stores in that range. The check sits
   in the memory access macros (patched bfin-sim.h).  */
bu32 m9_watch_lo, m9_watch_hi;

static void
m9_watch_init (void)
{
  const char *s = getenv ("M9_WATCH");
  char *end;

  if (!s)
    return;
  m9_watch_lo = strtoul (s, &end, 16);
  m9_watch_hi = *end ? strtoul (end + 1, NULL, 16) : m9_watch_lo + 4;
}

void
m9_watch_hit (SIM_CPU *cpu, bu32 addr, int write, int bytes, bu32 val)
{
  bu32 fp = FPREG, i;

  fprintf (stderr, "[m9] %s%d @%08x %s %08x  pc %08x  @%llu  chain", write ? "store" : "load",
           bytes * 8, addr, write ? "=" : "->", val, PCREG, m9_insns);
  for (i = 0; i < 6 && fp >= 0x1000 && fp < M9_DDR_SIZE && !(fp & 3); i++)
    {
      fprintf (stderr, " %08x", m9_peek32 (cpu, fp + 4));
      fp = m9_peek32 (cpu, fp);
    }
  fprintf (stderr, "\n");
}

static void
m9_return (SIM_CPU *cpu, bu32 r0)
{
  SET_DREG (0, r0);
  SET_PCREG (RETSREG);
  BFIN_CPU_STATE.did_jump = true;
}

/* RedBoot's flash partition directory (FIS), call table slot 0x5c = eCos FLASH_FIS_OP2:
   int fis_op2 (int op, unsigned index, struct fis_table_entry *e), the entry being
   {char name[16]; u32 flash_base, mem_base, size, entry_point, data_length, desc_cksum,
   file_cksum} (44 bytes). The program finds its partitions by name ("gui.ar", "luts.ar",
   "bf.ar", "fpga", "body", "app": loop 0xb9234) and the updater rewrites entries through
   START_UPDATE / MODIFY_ENTRY / FINISH_UPDATE (0xb9300). Ops: 0 version (1), 1 init (1 = flash
   ready), 2 number of directory slots (unused ones start with 0xff), 3 read entry, 4 start
   update, 5 finish update, 6 modify entry.
   M9_FIS=path is the directory file emu/mkflash.py writes; changes are written back to it on
   FINISH_UPDATE. Without it every call fails, the program finds no partitions and runs with
   its built-in English text and font only.
   M9_FIS_HIDE=name,... answers "empty slot" for those entries (the file keeps them). With
   "bf.ar" visible the program boots the image processor BF561 over SPORT2 (0x6e0f4, commands
   "bfcmd0"...), which is not emulated, and waits for it forever; hidden, it skips the BF561
   exactly as it did with no directory at all. So that a firmware update still ends with the
   directory the camera would have, a hidden entry is moved out of the way when the program
   writes its (apparently free) slot, and is dropped when the program creates a new entry of
   the same name (the updater deletes the old one first, which it could not see here).  */
#define M9_FIS_N   64
#define M9_FIS_ENT 44
static unsigned char m9_fis[M9_FIS_N * M9_FIS_ENT];
static int m9_fis_loaded;

static void
m9_fis_load (void)
{
  const char *path = getenv ("M9_FIS");
  FILE *f;

  if (!path || !(f = fopen (path, "rb")))
    return;
  m9_fis_loaded = fread (m9_fis, 1, sizeof m9_fis, f) == sizeof m9_fis;
  fclose (f);
  if (!m9_fis_loaded)
    fprintf (stderr, "[m9] %s: not a directory from emu/mkflash.py\n", path);
}

static void
m9_fis_save (void)
{
  const char *path = getenv ("M9_FIS");
  FILE *f;

  if (path && (f = fopen (path, "wb")))
    {
      fwrite (m9_fis, 1, sizeof m9_fis, f);
      fclose (f);
    }
}

static int
m9_fis_hidden (const char *name)
{
  const char *h = getenv ("M9_FIS_HIDE");
  size_t n = strnlen (name, 16);

  while (h && *h)
    {
      size_t k = strcspn (h, ",");
      if (k == n && !memcmp (h, name, n))
        return 1;
      h += k + (h[k] == ',');
    }
  return 0;
}

static void
m9_fis_op (SIM_CPU *cpu)
{
  SIM_DESC sd = CPU_STATE (cpu);
  bu32 op = DREG (0), idx = DREG (1), e = DREG (2), r = 0;
  unsigned char *ent = m9_fis + M9_FIS_ENT * (idx < M9_FIS_N ? idx : 0);

  if (!m9_fis_loaded)
    r = op == 2 ? 0 : (bu32) -1;
  else
    switch (op)
      {
      case 0: r = 1; break;
      case 1: r = 1; break;
      case 2: r = M9_FIS_N; break;
      case 3:
        if (idx >= M9_FIS_N)
          r = (bu32) -1;
        else if (m9_fis_hidden ((const char *) ent))
          {
            unsigned char empty[M9_FIS_ENT];
            memset (empty, 0xff, sizeof empty);
            sim_write (sd, e, empty, M9_FIS_ENT);
          }
        else
          sim_write (sd, e, ent, M9_FIS_ENT);
        break;
      case 4: break;
      case 5:
        m9_fis_save ();
        fprintf (stderr, "[m9] flash directory updated\n");
        break;
      case 6:
        if (idx >= M9_FIS_N)
          r = (bu32) -1;
        else
          {
            unsigned j;

            /* The program sees a hidden entry's slot as free and may put a new entry there:
               move the hidden entry to a free slot first.  */
            if (m9_fis_hidden ((const char *) ent))
              {
                for (j = 0; j < M9_FIS_N && m9_fis[M9_FIS_ENT * j] != 0xff; j++)
                  ;
                if (j < M9_FIS_N)
                  memcpy (m9_fis + M9_FIS_ENT * j, ent, M9_FIS_ENT);
                else
                  fprintf (stderr, "[m9] flash directory full: hidden entry %.16s lost\n", ent);
              }
            sim_read (sd, e, ent, M9_FIS_ENT);
            /* A new entry with a hidden name replaces the hidden one: the updater deletes the
               old entry before it creates the new one, but could not see it.  */
            if (m9_fis_hidden ((const char *) ent))
              for (j = 0; j < M9_FIS_N; j++)
                if (j != idx && !strncmp ((const char *) m9_fis + M9_FIS_ENT * j,
                                          (const char *) ent, 16))
                  memset (m9_fis + M9_FIS_ENT * j, 0xff, M9_FIS_ENT);
            fprintf (stderr, "[m9] flash directory entry %u: %.16s at %02x%02x%02x%02x, %u bytes\n",
                     idx, ent, ent[19], ent[18], ent[17], ent[16],
                     ent[32] | ent[33] << 8 | ent[34] << 16 | (unsigned) ent[35] << 24);
          }
        break;
      default: r = (bu32) -1;
      }
  if (!m9_quiet)
    fprintf (stderr, "[m9] fis op %u (%u, %08x) -> %d\n", op, idx, e, (int) r);
  m9_return (cpu, r);
}

#include "m9cap.c"                        /* M9_SCENE: taking pictures */

/* returns 1 when the instruction at pc was handled here */
static int
m9_hle (SIM_CPU *cpu, bu32 pc)
{
  if (!m9_inited)
    m9_init (cpu);
  m9_insns++;
  if (m9_cov)
    {
      m9_cov_mark (pc);
      if ((m9_insns & ((1ull << 26) - 1)) == 0)
        m9_cov_save ();
    }
  if (m9_sample && m9_insns % m9_sample == 0)
    fprintf (stderr, "[m9] pc %08x  insns %llu\n", pc, m9_insns);
  if (m9_pclog_n && m9_insns >= m9_pclog_from && m9_insns < m9_pclog_from + m9_pclog_n)
    fprintf (stderr, "[m9] pc %08x  IPEND %04x  R0 %08x P0 %08x  @%llu\n", pc,
             m9_peek32 (cpu, 0xffe02108) & 0xffff, DREG (0), PREG (0), m9_insns);
  if (m9_max && (m9_insns >= m9_max || (m9_stop_halt && pc == m9_last_pc && GET_WORD (pc) == 0x2000)))
    {
      m9_dump (cpu);
      sim_engine_halt (CPU_STATE (cpu), cpu, NULL, pc, sim_exited, 0);
    }

  m9_last_pc = pc;

  /* M9_FAST_DIV=1 (tools/upgradetest.py): answer the firmware's own unsigned division __udivsi3 (R0 / R1) here.
     The check of an update file spends 4/5 of its time in it.  __umodsi3 (0xb4a6c) calls it and takes the
     remainder from R3.  Divisors 0 and above 0x7fffffff run the real code.  */
  if (pc == 0xb4a4c && m9_fast_div && DREG (1) && DREG (1) < 0x80000000u && m9_peek32 (cpu, pc) == M9_UDIV_CODE)
    {
      SET_DREG (3, DREG (0) % DREG (1));
      m9_return (cpu, DREG (0) / DREG (1));
      return 1;
    }

  if (m9_cap_scene && pc >= 0x3b538 && pc <= 0xafffa && m9_cap_hle (cpu, pc))
    return 1;

  if (pc == m9_off_pc && !m9_power_off)   /* releases the power-hold line PB2 (see m9_tick) */
    m9_power_off = 1;

  if (m9_ntrace_pcs)
    {
      int i;
      for (i = 0; i < m9_ntrace_pcs; i++)
        if (pc == m9_trace_pcs[i])
          m9_trace_hit (cpu, pc);
    }

  /* M9_MSG_LOG=1: inter-task messages (firmware 1.216 addresses). 0x80c38 posts and 0x80b5c
     sends and waits; R0 = target mailbox, R1 = message, whose first word is the message id.  */
  if ((pc == 0x80c38 || pc == 0x80b5c) && m9_msg_log)
    {
      bu32 m = DREG (1);
      fprintf (stderr, "[m9] msg %s to %08x id %04x (%u)  %08x %08x %08x %08x  from %08x  @%llu\n",
               pc == 0x80c38 ? "post" : "send", DREG (0), m9_peek32 (cpu, m), m9_peek32 (cpu, m),
               m9_peek32 (cpu, m + 4), m9_peek32 (cpu, m + 8), m9_peek32 (cpu, m + 12), m9_peek32 (cpu, m + 16),
               RETSREG, m9_insns);
    }

  if (pc >= M9_COMM_STUBS && pc < M9_COMM_STUBS + 0x20)
    {
      int proc = (pc - M9_COMM_STUBS) / 4;
      if (proc == 1)            /* write (ch, buf, len) */
        {
          bu32 i, buf = DREG (1), len = DREG (2);
          for (i = 0; i < len && i < 4096; i++)
            fputc (GET_BYTE (buf + i), stdout);
          fflush (stdout);
          m9_return (cpu, 0);
        }
      else if (proc == 3)       /* putc (ch, c) */
        {
          fputc (DREG (1) & 0xff, stdout);
          fflush (stdout);
          m9_return (cpu, 0);
        }
      else if (proc == 4 || proc == 7)   /* getc / getc_timeout: nothing typed */
        m9_return (cpu, proc == 7 ? 0 : 0x0d);
      else
        {
          if (!m9_quiet)
            fprintf (stderr, "[m9] comm proc %d (%08x, %08x, %08x) from %08x\n",
                     proc, DREG (0), DREG (1), DREG (2), RETSREG);
          m9_return (cpu, 0);
        }
      return 1;
    }

  if (pc == M9_STUBS + 0x5c)
    {
      m9_fis_op (cpu);
      return 1;
    }
  if (pc >= M9_STUBS && pc < M9_STUBS + 4 * M9_VV_SLOTS)
    {
      int slot = (pc - M9_STUBS) / 4;
      if (!m9_quiet)
        fprintf (stderr, "[m9] call table +0x%02x (%08x, %08x, %08x) from %08x -> 0\n",
                 slot * 4, DREG (0), DREG (1), DREG (2), RETSREG);
      m9_return (cpu, 0);
      return 1;
    }
  return 0;
}

/* Top-cover controller (a microcontroller on SPI0, firmware 1.216 driver 0x6d774-0x6dd00,
   protocol object 0x254c00). Every step of an exchange waits for the controller to pulse its
   "ready" line PE10 (rising edge, PINT3); chip select is PJ10. As seen from the camera CPU:
     command:  AA, len, len bytes, XOR of those bytes   then FF, reading back a status (0 = ok)
     answer:   55, then 01 reading the length n, then n bytes and their XOR;   then an ack byte
   The answer's first byte must repeat the command's first byte (the command id).
   The controller pulses PE10 after AA, after the length, after the checksum, after the status
   byte (an acknowledge, which this protocol object waits for) and again when its answer is
   ready, after 55, and after the answer's checksum. The firmware's wait flag stays set until
   the next wait takes it, so a pulse may come before the wait starts but not two at once.
   M9_MCU_LOG=1 prints the commands and answers.

   Answers are [command id, status (0 = ok), data...]; see m9_mcu_command for the data.

   The controller also sends messages of its own (button and switch events, status). It raises
   its attention line PG12 (interrupt DSR 0x6d828 posts a semaphore for the thread 0x3e490); the
   camera then reads the message exactly like an answer (55 ...), looks it up in the handler
   list at manager+0x4310 by its first byte and length, waits for one more ready pulse and sends
   a 2-byte reply [message id, result] as a command. Handlers (firmware 1.216):
     90 (2-4 bytes) control event: low nibble of byte 1 selects (jump table 0xe50f0)
          0/1 key 'e' up/down, 6/7 key 'S' down/up, 3/8 key 'a' down/up, 2/4/5 other events
     91 (27-30 bytes) status: exposure values, modes (handler 0x3f55c)
     a0 a1 c0 c1 c2 c3 d0 d1 e0 e1 e2 ff: other handlers, see the list.  */
static int m9_mcu_ready, m9_mcu_attn;
static void m9_gpio_refresh_all (void);

static void
m9_mcu_pulse_fire (SIM_DESC sd, void *data)
{
  m9_mcu_ready = 1;
  m9_gpio_refresh_all ();
  m9_mcu_ready = 0;
  m9_gpio_refresh_all ();
}

/* one ready pulse, delay in simulator time units (480 per microsecond) */
static void
m9_mcu_pulse (int delay)
{
  if (m9_sd)
    sim_events_schedule (m9_sd, delay, m9_mcu_pulse_fire, NULL);
}

enum { MCU_IDLE, MCU_W_LEN, MCU_W_DATA, MCU_W_STATUS, MCU_R_LEN, MCU_R_DATA, MCU_R_ACK };
static struct
{
  int state, len, cnt, extra;
  unsigned char cmd[260], resp[260];
  int resp_len, resp_cnt;
  int answer_pending;   /* a command's answer has not been fetched yet */
  int own;              /* the answer being read is one of the controller's own messages */
} m9_mcu;

/* the controller's own messages waiting to be fetched */
#define M9_MCU_QMAX 64
static struct { unsigned char b[64]; int n; } m9_mcu_q[M9_MCU_QMAX];
static int m9_mcu_qhead, m9_mcu_qlen;

static void
m9_mcu_attn_fire (SIM_DESC sd, void *data)
{
  int on = data != NULL;
  if (on && (!m9_mcu_qlen || m9_mcu.state != MCU_IDLE || m9_mcu.answer_pending))
    {
      if (m9_mcu_qlen)          /* busy with a command: try again in 1 ms */
        sim_events_schedule (sd, 480000, m9_mcu_attn_fire, (void *) 1);
      return;
    }
  if (m9_mcu_attn != on)
    {
      m9_mcu_attn = on;
      m9_gpio_refresh_all ();
    }
}

static void
m9_mcu_attn_set (int on, int delay)
{
  if (m9_sd)
    sim_events_schedule (m9_sd, delay, m9_mcu_attn_fire, on ? (void *) 1 : NULL);
}

static void
m9_mcu_post (const unsigned char *b, int n)
{
  int i;
  if (m9_mcu_qlen == M9_MCU_QMAX || n < 1 || n > 64)
    return;
  i = (m9_mcu_qhead + m9_mcu_qlen++) % M9_MCU_QMAX;
  memcpy (m9_mcu_q[i].b, b, n);
  m9_mcu_q[i].n = n;
  m9_mcu_attn_set (1, 9600);
}

static unsigned char
m9_xor (const unsigned char *b, int n)
{
  unsigned char x = 0;
  while (n-- > 0)
    x ^= *b++;
  return x;
}

static int m9_mcu_log = -1;

static void
m9_mcu_dump (const char *what, const unsigned char *b, int n)
{
  int i;
  fprintf (stderr, "[m9] mcu %s", what);
  for (i = 0; i < n && i < 32; i++)
    fprintf (stderr, " %02x", b[i]);
  fprintf (stderr, "%s  @%llu\n", n > 32 ? " ..." : "", m9_insns);
}

/* The camera's commands seen so far (callers of the wrapper 0x3e194) and their answers:
     13 n                    -> [id, status]                 camera state (00 at start, 05 when
                                                             it shuts down)
     19 ...                  -> [id, status]                 tables (sent at start)
     23 idx lo hi            -> [id, status]                 write a parameter (0x3fd40)
     28 lo hi + 32 bytes     -> [id, status]                 write the controller's non-volatile
                                                             memory (all of 0x000-0x8ff, at
                                                             shutdown)
     29 lo hi n              -> [id, status, n bytes]        read it (0x000-0xbff, at start; 0x3f048)
     33                      -> [id, status, 27 bytes]       version/info block (0x3eebc)
     12                      -> [id, status]                 release request, see m9_mcu_release
     32 lo hi lo2 hi2 n      -> [id, status, n bytes]        read the controller's memory at the 32-bit
                                                             address (its handler 0xca2c6); m9-plus step 96
                                                             reads port P0 (0x3e0): bit 1 low = S, bit 2 low = C,
                                                             bit 0 low = self-timer (controller 0xca46a). Here
                                                             port P0 answers (live command "b") and the shutter
                                                             speed dial ("d", see m9_mcu_peek), the rest is 0
     06                      -> [id, status]                 restart into the bootloader (firmware
                                                             update; see m9_boot_reply)
   Ids 0x80 and up are the camera's replies to the controller's own messages: no answer.
   M9_NVRAM=path keeps the non-volatile memory in a file, so the camera's settings survive a
   power cycle as on the real camera.  */
#define M9_NVRAM_SIZE 0x1000
static unsigned char m9_mcu_mem[0x10000];
static unsigned short m9_mcu_par[256];
static unsigned char m9_mcu_p0 = 0xfd;        /* controller port P0: main switch at S (bit 1 low) */
static int m9_mcu_dial = 0, m9_mcu_tv = 0;    /* its shutter speed dial: 0 A, 1 a speed, 2 B; Tv in 1/256 EV (1/30 = 0x500) */
static int m9_mcu_norel;                      /* live command "x 1": it refuses command 12, as with a low battery */
static int m9_nvram_fd = -2;
static unsigned m9_nvram_writes;              /* number of blocks stored so far (see m9_tick) */

static void
m9_nvram_open (void)
{
  const char *path = getenv ("M9_NVRAM");
  m9_nvram_fd = -1;
  if (!path || !*path)
    return;
  m9_nvram_fd = open (path, O_RDWR | O_CREAT, 0644);
  if (m9_nvram_fd < 0)
    fprintf (stderr, "[m9] M9_NVRAM: cannot open %s\n", path);
  else if (pread (m9_nvram_fd, m9_mcu_mem, M9_NVRAM_SIZE, 0) > 0)
    fprintf (stderr, "[m9] controller memory loaded from %s\n", path);
}

/* The controller's bootloader. A firmware update ends with the controller's own program
   ("update body", 0x3d9a0): the camera sends 06, the controller restarts into its bootloader,
   and the bootloader pulls the program out of the camera's "body" flash partition with
   messages of its own (camera handlers 0x3e58c, 0x3e370, 0x3e13c):
     e0                   camera: [e0, 0, length (4 bytes)]   ([e0, 4] without the partition)
     e1 offset(4) n       camera: [e1, 0, n bytes of the program from that offset]
     e2 status            camera: [e2, 0, x]   status 0: programmed (otherwise the camera's
                                               update reports -10103)
   The camera allows 6 s for all of it (0x3e0f0; -10104 when it runs out). The program is text,
   Motorola S-records. This model checks every record's checksum and answers e2 with status 1
   when one is wrong, as a bootloader would refuse it; a good program is kept in M9_BODY. The
   controller model itself stays as it is: it does not run the controller's program.  */
#define M9_BOOT_CHUNK 240
static struct { int active; unsigned len, off; unsigned char *buf; } m9_boot;

static int
m9_hex2 (const unsigned char *p)
{
  int i, v = 0;
  for (i = 0; i < 2; i++)
    {
      int c = p[i];
      v = v << 4 | (c >= '0' && c <= '9' ? c - '0' : c >= 'A' && c <= 'F' ? c - 'A' + 10
                    : c >= 'a' && c <= 'f' ? c - 'a' + 10 : -256);
    }
  return v < 0 ? -1 : v;
}

/* number of S-records, or -1 at the first malformed one (its offset in *bad) */
static int
m9_srec_check (const unsigned char *b, unsigned n, unsigned *bad)
{
  unsigned i = 0, j;
  int records = 0;

  while (i < n)
    {
      int cnt, sum = 0, v;
      if (b[i] == '\r' || b[i] == '\n' || b[i] == 0 || b[i] == 0x1a || b[i] == 0xff)
        {
          i++;
          continue;
        }
      *bad = i;
      if (b[i] != 'S' || i + 4 > n || (cnt = m9_hex2 (b + i + 2)) < 0
          || i + 4 + 2 * (unsigned) cnt > n)
        return -1;
      for (j = 0; j <= (unsigned) cnt; j++)
        {
          if ((v = m9_hex2 (b + i + 2 + 2 * j)) < 0)
            return -1;
          sum += v;
        }
      if ((sum & 0xff) != 0xff)
        return -1;
      i += 4 + 2 * cnt;
      records++;
    }
  return records;
}

static void
m9_boot_request (void)
{
  unsigned n = m9_boot.len - m9_boot.off, o = m9_boot.off;
  unsigned char m[6] = { 0xe1, o, o >> 8, o >> 16, o >> 24, 0 };

  m[5] = n > M9_BOOT_CHUNK ? M9_BOOT_CHUNK : n;
  m9_mcu_post (m, 6);
}

static void
m9_boot_end (int status)
{
  unsigned char m[2] = { 0xe2, status };
  m9_mcu_post (m, 2);
}

/* the camera's replies to the bootloader's messages */
static void
m9_boot_reply (const unsigned char *c, unsigned n)
{
  const char *path;
  unsigned k, bad = 0;
  int records;
  FILE *f;

  switch (c[0])
    {
    case 0xe0:
      if (n < 6 || c[1])
        {
          fprintf (stderr, "[m9] controller bootloader: the camera has no program for it (%02x)\n",
                   n > 1 ? c[1] : 0xff);
          m9_boot.active = 0;
          return;
        }
      m9_boot.len = c[2] | c[3] << 8 | c[4] << 16 | (unsigned) c[5] << 24;
      m9_boot.off = 0;
      free (m9_boot.buf);
      m9_boot.buf = m9_boot.len && m9_boot.len <= 0x100000 ? malloc (m9_boot.len) : NULL;
      if (!m9_boot.buf)
        {
          fprintf (stderr, "[m9] controller bootloader: bad program length %u\n", m9_boot.len);
          m9_boot_end (1);
          return;
        }
      fprintf (stderr, "[m9] controller bootloader: loading a %u-byte program\n", m9_boot.len);
      m9_boot_request ();
      break;
    case 0xe1:
      k = n >= 2 ? n - 2 : 0;
      if (k > m9_boot.len - m9_boot.off)
        k = m9_boot.len - m9_boot.off;
      if (n < 2 || c[1] || !k || !m9_boot.buf)
        {
          fprintf (stderr, "[m9] controller bootloader: no data at offset %u\n", m9_boot.off);
          m9_boot_end (1);
          return;
        }
      memcpy (m9_boot.buf + m9_boot.off, c + 2, k);
      m9_boot.off += k;
      if (m9_boot.off < m9_boot.len)
        {
          m9_boot_request ();
          return;
        }
      records = m9_srec_check (m9_boot.buf, m9_boot.len, &bad);
      if (records <= 0)
        {
          fprintf (stderr, "[m9] controller bootloader: the program is not valid S-records "
                   "(offset %u): refused\n", bad);
          m9_boot_end (1);
          return;
        }
      fprintf (stderr, "[m9] controller bootloader: %d S-records, checksums good\n", records);
      if ((path = getenv ("M9_BODY")) && *path && (f = fopen (path, "wb")))
        {
          fwrite (m9_boot.buf, 1, m9_boot.len, f);
          fclose (f);
          fprintf (stderr, "[m9] controller program written to %s\n", path);
        }
      m9_boot_end (0);
      break;
    case 0xe2:
      m9_boot.active = 0;
      fprintf (stderr, "[m9] controller bootloader: finished\n");
      break;
    }
}

/* Command 12 = release request (controller 0xcab80 -> 0xc7bb6): the same way as the release button, so the camera gets the
   messages of a normal picture; "half press let go" follows because nobody holds the button.  */
static void
m9_mcu_release (SIM_DESC sd, void *data)
{
  static const unsigned char s[] = { 1, 3, 0 };
  int k = (int) (intptr_t) data;
  unsigned char m[4] = { 0x90, s[k], 0, 0 };
  m9_mcu_post (m, sizeof m);
  if (k < 2)
    sim_events_schedule (sd, m9_ms_to_time (k ? 200 : 30), m9_mcu_release, (void *) (intptr_t) (k + 1));
}

/* Live command "h <0|1|2>": a finger on the release as the controller's own program sees it (0 off, 1 half, 2 down; with soft
   release, parameter 0x0f bit 8, the half press takes the picture), for the
   question who takes the next picture (step 139). The program (work/body/body.lst): a press down, or a half press, is told with
   90 01 and letting go with 90 00 (0xc799e, flag 0x1d96 bit 0); a release (0xc7bb6) is refused while the word 0x1dcc is not 0,
   otherwise it opens the shutter (90 03). After the exposure (message 91) the controller winds the shutter and locks itself (0x1dcc
   bit 0x200, 0xc7ab2). Command 13 state 0 (0xcaec1) takes the lock off and, with the switch at C and the release still down, takes
   the next picture (0xcae56); states 1-6 take it off too but block with bits of their own; state 8 locks. The end of the winding
   (0xc9780) also starts the next picture at C, if nothing is locked. The buttons of the page (op "release") keep their simple model.  */
#define M9_MCU_WIND 300                        /* ms, a guess: the real time is not known */
static int m9_fg, m9_fg_told, m9_fg_shots, m9_fg_drop;
static unsigned m9_fg_lock;                    /* the word 0x1dcc */

static void
m9_fg_msg (int code)
{
  unsigned char m[4] = { 0x90, code, 0, 0 };
  if (m9_fg_drop && !code)                     /* live command "h 9": the next "let go" gets lost */
    {
      m9_fg_drop = 0;
      fprintf (stderr, "[m9] finger: \"let go\" lost\n");
      return;
    }
  m9_mcu_post (m, sizeof m);
}

static void
m9_fg_release (const char *why)
{
  if (m9_fg_lock || m9_fg_busy)
    {
      fprintf (stderr, "[m9] finger: release refused (%s, lock %x, busy %d)\n", why, m9_fg_lock, m9_fg_busy);
      return;
    }
  if (!m9_fg_told)
    m9_fg_msg (1);
  m9_fg_told = m9_fg_busy = 1;
  fprintf (stderr, "[m9] finger: picture %d (%s)\n", ++m9_fg_shots, why);
  m9_fg_msg (3);
}

static int m9_fg_down (int v) { return v == 2 || (v == 1 && m9_mcu_par[0x0f] >> 8 & 1); }
static int m9_fg_again (void) { return m9_fg_down (m9_fg) && !(m9_mcu_p0 & 4); }

static void
m9_fg_wound (SIM_DESC sd, void *data)
{
  if (m9_fg_again ())
    m9_fg_release ("wound, still pressed at C");
}

static void
m9_fg_set (int v)
{
  int was = m9_fg;
  if (v == 9)
    {
      m9_fg_drop = 1;
      return;
    }
  m9_fg = v;
  if (v && !m9_fg_told)
    {
      m9_fg_told = 1;
      m9_fg_msg (1);
    }
  if (m9_fg_down (v) && !m9_fg_down (was))
    m9_fg_release ("pressed");
  if (!v && m9_fg_told)
    {
      m9_fg_told = 0;
      m9_fg_msg (0);
    }
}

/* the exposure has been reported (message 91) */
static void
m9_fg_exposed (SIM_DESC sd)
{
  if (!m9_fg_busy)
    return;
  m9_fg_busy = 0;
  m9_fg_lock |= 0x200;
  sim_events_schedule (sd, m9_ms_to_time (M9_MCU_WIND), m9_fg_wound, NULL);
}

/* command 13: the camera's state */
static void
m9_fg_state (int n)
{
  static const unsigned short set[] = { 0, 1, 0, 8, 4, 2, 0 }, keep[] = { 0xfdf0, 0xfdf1, 0xfdf0, 0xfdf8, 0xfdf4, 0xfdf2, 0xfdf0 };
  unsigned was = m9_fg_lock;
  if (n == 8)
    m9_fg_lock |= 0x200;
  else if (n <= 6)
    m9_fg_lock = (m9_fg_lock | set[n]) & keep[n];
  if (n == 7 && m9_fg_busy)                    /* "expose now" (0xcaf00 -> 0xc7d44); m9_cap_command33 leaves it to us */
    m9_cap_open ();
  if ((n == 0 || n == 6) && (was & 0x20e) && m9_fg_again ())
    m9_fg_release ("camera ready, still pressed at C");
}

/* what command 32 finds in the controller's memory: port P0, the dial (0x3d2e, 0x1dbe) and the release (0x1d95, 0x1d96, 0x1d99) */
static unsigned char
m9_mcu_peek (unsigned a)
{
  if (a == 0x1d95)
    return m9_fg == 2 ? 6 : m9_fg ? 4 : 0;
  if (a == 0x1d96)
    return m9_fg_told;
  if (a == 0x1d99)
    return (m9_mcu_par[0x0f] >> 8 & 1) << 6 | (m9_mcu_par[0x0f] & 1) << 5;
  return a == 0x3e0 ? m9_mcu_p0 : a == 0x3d2e ? m9_mcu_dial : a == 0x1dbe ? m9_mcu_tv & 0xff : a == 0x1dbf ? m9_mcu_tv >> 8 & 0xff : 0;
}

static void
m9_mcu_command (void)
{
  unsigned char id = m9_mcu.cmd[0];

  if (m9_mcu_log < 0)
    m9_mcu_log = getenv ("M9_MCU_LOG") != NULL;
  if (m9_mcu_log)
    m9_mcu_dump (id >= 0x80 ? "reply  " : "command", m9_mcu.cmd, m9_mcu.len);
  if (id >= 0xe0 && id <= 0xe2 && m9_boot.active)
    m9_boot_reply (m9_mcu.cmd, m9_mcu.len);
  if (id >= 0x80)
    return;
  m9_live_send ('C', m9_mcu.cmd, m9_mcu.len);
  if (m9_nvram_fd == -2)
    m9_nvram_open ();

  m9_mcu.resp[0] = id;
  m9_mcu.resp[1] = 0;
  m9_mcu.resp_len = 2;
  if (id == 0x29 && m9_mcu.len >= 4)
    {
      unsigned a = m9_mcu.cmd[1] | m9_mcu.cmd[2] << 8, n = m9_mcu.cmd[3], i;
      for (i = 0; i < n && i < 250; i++)
        m9_mcu.resp[2 + i] = m9_mcu_mem[(a + i) & 0xffff];
      m9_mcu.resp_len = 2 + i;
    }
  else if (id == 0x13 && m9_mcu.len >= 2)
    m9_fg_state (m9_mcu.cmd[1]);
  else if (id == 0x23 && m9_mcu.len >= 4)
    m9_mcu_par[m9_mcu.cmd[1]] = m9_mcu.cmd[2] | m9_mcu.cmd[3] << 8;
  else if (id == 0x28 && m9_mcu.len >= 3)
    {
      unsigned a = m9_mcu.cmd[1] | m9_mcu.cmd[2] << 8, n = m9_mcu.len - 3;
      if (a + n <= M9_NVRAM_SIZE)
        {
          memcpy (m9_mcu_mem + a, m9_mcu.cmd + 3, n);
          m9_nvram_writes++;
          if (m9_nvram_fd >= 0 && pwrite (m9_nvram_fd, m9_mcu.cmd + 3, n, a) != (ssize_t) n)
            fprintf (stderr, "[m9] M9_NVRAM: write failed\n");
        }
    }
  else if (id == 0x32 && m9_mcu.len >= 6)
    {
      unsigned a = m9_mcu.cmd[1] | m9_mcu.cmd[2] << 8 | m9_mcu.cmd[3] << 16 | (unsigned) m9_mcu.cmd[4] << 24;
      unsigned n = m9_mcu.cmd[5], i;
      for (i = 0; i < n && i < 250; i++)
        m9_mcu.resp[2 + i] = m9_mcu_peek (a + i);
      m9_mcu.resp_len = 2 + i;
    }
  else if (id == 0x12)
    {
      if (m9_mcu_norel || (m9_mcu_p0 & 6) == 6)
        fprintf (stderr, "[m9] controller: release request refused\n");
      else if (m9_sd)
        sim_events_schedule (m9_sd, m9_ms_to_time (30), m9_mcu_release, NULL);
    }
  else if (id == 0x33)
    {
      memset (m9_mcu.resp + 2, 0, 27);
      /* byte 0xe: the main switch as 0xca46a reports it: 1 S, 3 C, 2 self-timer, 4 off */
      m9_mcu.resp[0xe] = !(m9_mcu_p0 & 2) ? 1 : !(m9_mcu_p0 & 4) ? 3 : !(m9_mcu_p0 & 1) ? 2 : 4;
      m9_mcu.resp_len = 29;
      m9_cap_command33 ();
    }
  else if (id == 0x06)
    {
      /* restart into the bootloader, which starts by asking for the program's length */
      unsigned char m = 0xe0;
      fprintf (stderr, "[m9] controller: restarting into its bootloader\n");
      m9_boot.active = 1;
      m9_mcu_post (&m, 1);
    }
  m9_mcu.answer_pending = 1;
  if (m9_mcu_log)
    m9_mcu_dump ("  answer", m9_mcu.resp, m9_mcu.resp_len);
}

static unsigned char
m9_mcu_byte (unsigned char t)
{
  unsigned char r = 0xff;

  switch (m9_mcu.state)
    {
    case MCU_IDLE:
      if (t == 0xaa)
        m9_mcu.state = MCU_W_LEN;
      else if (t == 0x55)
        {
          m9_mcu.state = MCU_R_LEN;
          m9_mcu.own = 0;
          if (m9_mcu.answer_pending)
            m9_mcu.answer_pending = 0;
          else if (m9_mcu_qlen)       /* fetching one of our own messages */
            {
              memcpy (m9_mcu.resp, m9_mcu_q[m9_mcu_qhead].b, m9_mcu_q[m9_mcu_qhead].n);
              m9_mcu.resp_len = m9_mcu_q[m9_mcu_qhead].n;
              m9_mcu_qhead = (m9_mcu_qhead + 1) % M9_MCU_QMAX;
              m9_mcu_qlen--;
              m9_mcu.own = 1;
              m9_mcu_attn_set (0, 1);
              if (m9_mcu_log)
                m9_mcu_dump ("message", m9_mcu.resp, m9_mcu.resp_len);
            }
        }
      else
        m9_mcu.extra++;         /* bulk data after a command: pulse per transfer, below */
      if (t == 0xaa || t == 0x55)
        m9_mcu_pulse (9600);
      break;
    case MCU_W_LEN:
      m9_mcu.len = t;
      m9_mcu.cnt = 0;
      m9_mcu.state = MCU_W_DATA;
      m9_mcu_pulse (9600);
      break;
    case MCU_W_DATA:
      m9_mcu.cmd[m9_mcu.cnt++] = t;
      if (m9_mcu.cnt == m9_mcu.len + 1)
        {
          m9_mcu.state = MCU_W_STATUS;
          m9_mcu_pulse (9600);
        }
      break;
    case MCU_W_STATUS:
      r = m9_xor (m9_mcu.cmd, m9_mcu.len + 1);
      m9_mcu.extra = 0;
      m9_mcu_command ();
      m9_mcu.state = MCU_IDLE;
      m9_mcu_pulse (9600);              /* acknowledge, 20 us */
      if (m9_mcu.cmd[0] < 0x80)
        m9_mcu_pulse (480000);          /* answer ready, 1 ms */
      else if (m9_mcu_qlen)
        m9_mcu_attn_set (1, 480000);    /* next message of ours */
      break;
    case MCU_R_LEN:
      r = m9_mcu.resp_len;
      m9_mcu.resp_cnt = 0;
      m9_mcu.state = MCU_R_DATA;
      break;
    case MCU_R_DATA:
      r = m9_mcu.resp_cnt < m9_mcu.resp_len ? m9_mcu.resp[m9_mcu.resp_cnt]
                                            : m9_xor (m9_mcu.resp, m9_mcu.resp_len);
      if (++m9_mcu.resp_cnt == m9_mcu.resp_len + 1)
        {
          m9_mcu.state = MCU_R_ACK;
          m9_mcu_pulse (9600);
        }
      break;
    case MCU_R_ACK:
      m9_mcu.state = MCU_IDLE;
      if (m9_mcu.own)
        {
          m9_mcu_pulse (9600);          /* acknowledge (the receive routine waits for it) */
          m9_mcu_pulse (480000);        /* ready for the camera's reply */
        }
      break;
    }
  return r;
}

/* Real-time clock on SPI2 (driver 0x6baa0-0x6bf08; SPI_CTL 0x5521, clock polarity 0). Its chip
   select is PJ8, driven high around each transfer (0x6baa0 sets it, 0x6ba70 clears it); the
   clock only listens while it is high. Another device on SPI2 is fed 4096-byte DMA blocks
   (SPI_CTL 0x5123) whose words look like clock writes, so without the chip select the clock
   was "set" thousands of times a minute to random times. Every transfer is one 16-bit word,
   sent high byte first:
     read   (reg << 12) | 0xcaa      the clock answers the register in the low byte
     write  (reg << 12) | 0x800 | v
   Registers are BCD: 0 seconds, 1 minutes, 2 hours (24 h), 3 weekday, 4 day, 5 month, 6 year
   (from 2000); 0xe and 0xf are control registers (the driver writes 0x20 to both after setting
   the time). Without a model every read was 0xff and the menu showed the date 165.85.2165.
   Here the clock runs on the host's local time plus the offset the camera sets;
   M9_RTC=path keeps that offset in a file.  */
static long m9_rtc_offset;
static int m9_rtc_loaded, m9_rtc_ctl[16] = { [0xe] = 0x20, [0xf] = 0x20 }, m9_rtc_setting, m9_rtc_cs;
static struct tm m9_rtc_set;

static int m9_bcd (int v) { return (v / 10) << 4 | v % 10; }
static int m9_unbcd (int b) { return (b >> 4) * 10 + (b & 15); }

static void
m9_rtc_now (struct tm *tm)
{
  time_t t;
  if (!m9_rtc_loaded)
    {
      const char *path = getenv ("M9_RTC");
      FILE *f = path ? fopen (path, "r") : NULL;
      m9_rtc_loaded = 1;
      if (f)
        {
          if (fscanf (f, "%ld", &m9_rtc_offset) != 1)
            m9_rtc_offset = 0;
          fclose (f);
        }
    }
  t = time (NULL) + m9_rtc_offset;
  localtime_r (&t, tm);
}

static int
m9_rtc_read (int reg)
{
  struct tm tm;
  m9_rtc_now (&tm);
  switch (reg)
    {
    case 0: return m9_bcd (tm.tm_sec > 59 ? 59 : tm.tm_sec);
    case 1: return m9_bcd (tm.tm_min);
    case 2: return m9_bcd (tm.tm_hour);
    case 3: return tm.tm_wday;
    case 4: return m9_bcd (tm.tm_mday);
    case 5: return m9_bcd (tm.tm_mon + 1);
    case 6: return m9_bcd (tm.tm_year % 100);
    default: return m9_rtc_ctl[reg];
    }
}

static void
m9_rtc_write (int reg, int v)
{
  if (reg > 6)
    {
      m9_rtc_ctl[reg] = v;
      return;
    }
  if (!m9_rtc_setting)                /* the driver writes day, month, year, hours, minutes, seconds */
    {
      m9_rtc_now (&m9_rtc_set);
      m9_rtc_setting = 1;
    }
  switch (reg)
    {
    case 0: m9_rtc_set.tm_sec = m9_unbcd (v & 0x7f); break;
    case 1: m9_rtc_set.tm_min = m9_unbcd (v & 0x7f); break;
    case 2: m9_rtc_set.tm_hour = m9_unbcd (v & 0x3f); break;
    case 3: break;
    case 4: m9_rtc_set.tm_mday = m9_unbcd (v & 0x3f); break;
    case 5: m9_rtc_set.tm_mon = m9_unbcd (v & 0x1f) - 1; break;
    case 6: m9_rtc_set.tm_year = 100 + m9_unbcd (v); break;
    }
  if (reg == 0)                       /* seconds come last: the new time is complete */
    {
      const char *path = getenv ("M9_RTC");
      FILE *f;
      m9_rtc_set.tm_isdst = -1;
      m9_rtc_offset = (long) (mktime (&m9_rtc_set) - time (NULL));
      m9_rtc_setting = 0;
      fprintf (stderr, "[m9] clock set to %04d-%02d-%02d %02d:%02d:%02d\n", m9_rtc_set.tm_year + 1900,
               m9_rtc_set.tm_mon + 1, m9_rtc_set.tm_mday, m9_rtc_set.tm_hour, m9_rtc_set.tm_min,
               m9_rtc_set.tm_sec);
      if (path && (f = fopen (path, "w")))
        {
          fprintf (f, "%ld\n", m9_rtc_offset);
          fclose (f);
        }
    }
}

/* The sensor board's serial flash ("prom" in the program): 256 KB, an M25P20-type chip on SPI1
   with its chip select on port A pin 9 (driver 0x6e2cc-0x6e6e4, firmware 1.216). It holds the
   board's factory data: serial numbers, hardware IDs and sensor calibration as a PWAD archive
   whose last word is a CRC-32 (table 0xfb570, start value 0) of everything before it. At start-up
   the program compares that word with the copy in the "ccddata" flash partition and copies the
   chip into the partition when they differ (0x71d34); the updater reads the hardware IDs from
   there. M9_PROM=path is the chip's content (emu/mkflash.py writes one); erases and programs
   are written back to it. Without it the chip reads as erased.  */
#define M9_PROM_SIZE 0x40000u
static struct
{
  unsigned char mem[M9_PROM_SIZE];
  int loaded, selected, dirty;
  unsigned n, addr;
  unsigned char cmd, wel, sleep;
} m9_prom;

static void
m9_prom_load (void)
{
  const char *path = getenv ("M9_PROM");
  FILE *f;

  memset (m9_prom.mem, 0xff, sizeof m9_prom.mem);
  m9_prom.loaded = 1;
  if (path && (f = fopen (path, "rb")))
    {
      if (fread (m9_prom.mem, 1, sizeof m9_prom.mem, f) != sizeof m9_prom.mem)
        fprintf (stderr, "[m9] %s: short serial flash image\n", path);
      fclose (f);
    }
}

static void
m9_prom_save (void)
{
  const char *path = getenv ("M9_PROM");
  FILE *f;

  m9_prom.dirty = 0;
  if (!path || !(f = fopen (path, "wb")))
    return;
  fwrite (m9_prom.mem, 1, sizeof m9_prom.mem, f);
  fclose (f);
  fprintf (stderr, "[m9] sensor board serial flash written\n");
}

/* One byte while the chip is selected. Commands: 06 write enable, 04 write disable, 05 status,
   9f identification, ab wake up / signature (0x11), b9 deep power-down, 03 read, 0b fast read,
   02 page program, d8 sector (64 KB) erase, c7 bulk erase.  */
static unsigned char
m9_prom_byte (unsigned char tx)
{
  unsigned i = m9_prom.n++;
  unsigned char r;

  if (i == 0)
    {
      m9_prom.cmd = tx;
      m9_prom.addr = 0;
      if (tx == 0xab)
        m9_prom.sleep = 0;
      else if (!m9_prom.sleep && tx == 0x06)
        m9_prom.wel = 1;
      else if (!m9_prom.sleep && tx == 0x04)
        m9_prom.wel = 0;
      return 0xff;
    }
  if (m9_prom.sleep && m9_prom.cmd != 0xab)
    return 0xff;
  switch (m9_prom.cmd)
    {
    case 0x05:
      return m9_prom.wel ? 0x02 : 0x00;
    case 0x9f:
      return i == 1 ? 0x20 : i == 2 ? 0x20 : i == 3 ? 0x12 : 0x00;
    case 0xab:
      return i >= 4 ? 0x11 : 0xff;
    case 0x03: case 0x0b: case 0x02: case 0xd8:
      if (i <= 3)
        {
          m9_prom.addr = ((m9_prom.addr << 8) | tx) & (M9_PROM_SIZE - 1);
          return 0xff;
        }
      if (m9_prom.cmd == 0x0b && i == 4)
        return 0xff;
      if (m9_prom.cmd == 0x03 || m9_prom.cmd == 0x0b)
        {
          r = m9_prom.mem[m9_prom.addr];
          m9_prom.addr = (m9_prom.addr + 1) & (M9_PROM_SIZE - 1);
          return r;
        }
      if (m9_prom.cmd == 0x02 && m9_prom.wel)
        {
          /* programming only clears bits; the address wraps inside the 256-byte page */
          m9_prom.mem[m9_prom.addr] &= tx;
          m9_prom.addr = (m9_prom.addr & ~0xffu) | ((m9_prom.addr + 1) & 0xffu);
          m9_prom.dirty = 1;
        }
      return 0xff;
    }
  return 0xff;
}

/* Chip select: a command starts when it goes low and takes effect when it goes high.  */
static void
m9_prom_select (int on)
{
  if (on == m9_prom.selected)
    return;
  m9_prom.selected = on;
  if (on)
    {
      if (!m9_prom.loaded)
        m9_prom_load ();
      m9_prom.n = 0;
      return;
    }
  if (m9_prom.n == 0 || m9_prom.sleep)
    return;
  if (m9_prom.cmd == 0xb9)
    m9_prom.sleep = 1;
  else if (m9_prom.cmd == 0xd8 && m9_prom.n >= 4 && m9_prom.wel)
    {
      memset (m9_prom.mem + (m9_prom.addr & ~0xffffu), 0xff, 0x10000);
      m9_prom.dirty = 1;
    }
  else if (m9_prom.cmd == 0xc7 && m9_prom.wel)
    {
      memset (m9_prom.mem, 0xff, sizeof m9_prom.mem);
      m9_prom.dirty = 1;
    }
  if (m9_prom.cmd == 0x02 || m9_prom.cmd == 0xd8 || m9_prom.cmd == 0xc7 || m9_prom.cmd == 0x01)
    m9_prom.wel = 0;
  if (m9_prom.dirty)
    m9_prom_save ();
}

/* Beeper (task 0x68da4 queues {frequency, duration, volume}; 0x68a74 starts a tone, 0x68a50
   stops it). Timer 0 runs in PWM mode with PERIOD = 96 MHz / frequency - 1 and a 50 % duty
   cycle; the tone reaches the speaker while PB8 is switched to its timer function (port B FER
   bit 8), and stops when it is switched back. PE8 picks the volume: high for the setting
   "Low" (1), low for "High" (2). The key click is 2860 Hz; other signals use 2011 Hz and
   675 Hz. In live mode every change goes to the front end as a 'B' record "t freq loud"
   (simulated ms, Hz or 0 when silent, 0/1).  */
static struct { int fer, loud, on, enabled, sent_loud, pending; unsigned config, period, freq; } m9_beep;

/* The firmware switches PB8 over before it writes the new period and the volume pin after
   it, so a change is reported 20 microseconds later, once the tone is fully set up.  */
static void
m9_beep_report (SIM_DESC sd, void *data)
{
  int on = m9_beep.fer && m9_beep.enabled && (m9_beep.config & 3) == 1 && m9_beep.period > 1;
  unsigned freq = on ? (unsigned) (96000000.0 / (m9_beep.period + 1) + 0.5) : 0;
  char rec[64];

  (void) data;
  m9_beep.pending = 0;
  if (on == m9_beep.on && freq == m9_beep.freq && (!on || m9_beep.loud == m9_beep.sent_loud))
    return;
  m9_beep.on = on;
  m9_beep.freq = freq;
  m9_beep.sent_loud = m9_beep.loud;
  if (getenv ("M9_BEEP_LOG"))
    {
      if (on)
        fprintf (stderr, "[m9] beep %u Hz, %s volume\n", freq, m9_beep.loud ? "high" : "low");
      else
        fprintf (stderr, "[m9] beep off\n");
    }
  snprintf (rec, sizeof rec, "%.1f %u %d", m9_now_ms (STATE_CPU (sd, 0)), freq, m9_beep.loud);
  m9_live_send ('B', rec, strlen (rec));
}

static void
m9_beep_update (void)
{
  if (m9_sd && !m9_beep.pending)
    {
      m9_beep.pending = 1;
      sim_events_schedule (m9_sd, 9600, m9_beep_report, NULL);
    }
}

/* General-purpose timers. The simulator's timer devices only stored their registers and the
   BF547 model has no timer group registers, so no timer ever ran. The firmware times things
   with them: its timer driver (0x900f8, interrupt handler 0x90234) starts a timer in PWM mode
   with its interrupt enabled and waits for the interrupt. The beeper waits like that for the
   end of every tone, so before this the beeper task hung after its first beep.
   Modelled: in PWM_OUT mode with IRQ_ENA a timer raises its interrupt at the end of every
   period (PERIOD cycles of SCLK, 96 MHz) until it is disabled. PERIOD written while a timer
   runs takes effect from the period after the current one, as on the chip (the driver's
   counting depends on that). The group registers at 0xffc01680 (timers 0-7) and 0xffc00640
   (timers 8-10) are ENABLE (write 1s to start), DISABLE (write 1s to stop; both read as the
   running timers) and STATUS (TIMILn and TRUNn; write 1 to TIMILn to clear it), with the bit
   layout the firmware uses (table 0xf05a4): timers 0-3 TIMIL bits 0-3 and TRUN 12-15,
   timers 4-7 TIMIL 16-19 and TRUN 28-31, timers 8-10 like 0-2. Other modes count without
   interrupts. Each timer's interrupt goes out on its device's "stat" port, which the BF54x
   model already wires to the SIC.  */
#define M9_NTIMERS 11
static struct m9_gptimer
{
  struct hw *dev;
  unsigned config, period, width;
  int enabled, irq;
  sim_event *ev;
} m9_gpt[M9_NTIMERS];

static int
m9_gpt_index (bu32 base)
{
  if (base >= 0xffc01600u && base < 0xffc01680u && !(base & 15))
    return (base - 0xffc01600u) / 16;
  if (base >= 0xffc00600u && base < 0xffc00630u && !(base & 15))
    return 8 + (base - 0xffc00600u) / 16;
  return -1;
}

static unsigned
m9_gpt_timil (int i)
{
  int j = i < 8 ? i : i - 8;
  return j < 4 ? 1u << j : 1u << (16 + j - 4);
}

static unsigned
m9_gpt_trun (int i)
{
  int j = i < 8 ? i : i - 8;
  return j < 4 ? 1u << (12 + j) : 1u << (28 + j - 4);
}

/* Called from the patched dv-bfin_gptimer.c when a timer device is created.  */
void
m9_timer_register (struct hw *me, bu32 base)
{
  int i = m9_gpt_index (base);
  if (i >= 0)
    m9_gpt[i].dev = me;
}

static void
m9_gpt_line (int i)
{
  if (m9_gpt[i].dev)
    hw_port_event (m9_gpt[i].dev, 0, m9_gpt[i].irq);
}

static void m9_gpt_schedule (int i);

static void
m9_gpt_fire (SIM_DESC sd, void *data)
{
  int i = (int) (intptr_t) data;
  struct m9_gptimer *t = &m9_gpt[i];

  (void) sd;
  t->ev = NULL;
  if (!t->enabled)
    return;
  if (t->config & 0x10)                 /* IRQ_ENA */
    {
      t->irq = 1;
      m9_gpt_line (i);
    }
  m9_gpt_schedule (i);
}

static void
m9_gpt_schedule (int i)
{
  struct m9_gptimer *t = &m9_gpt[i];

  if (t->ev)
    {
      sim_events_deschedule (m9_sd, t->ev);
      t->ev = NULL;
    }
  if (!m9_sd || !t->enabled || (t->config & 3) != 1 || !(t->config & 0x10) || t->period < 2)
    return;
  t->ev = sim_events_schedule (m9_sd, (int64_t) t->period * 5, m9_gpt_fire, (void *) (intptr_t) i);
}

/* TIMER_ENABLE/DISABLE/STATUS of either group; returns 0 for any other address.  */
static int
m9_gpt_group (bu32 addr, int write, bu32 *val)
{
  int first, n, i;
  bu32 off, v = 0;

  if (addr >= 0xffc01680u && addr < 0xffc0168cu)
    first = 0, n = 8, off = addr - 0xffc01680u;
  else if (addr >= 0xffc00640u && addr < 0xffc0064cu)
    first = 8, n = 3, off = addr - 0xffc00640u;
  else
    return 0;
  if (off & 3)
    return 0;
  for (i = 0; i < n; i++)
    {
      int k = first + i;
      struct m9_gptimer *t = &m9_gpt[k];
      if (!write)
        v |= off < 8 ? (t->enabled ? 1u << i : 0)
                     : (t->irq ? m9_gpt_timil (k) : 0) | (t->enabled ? m9_gpt_trun (k) : 0);
      else if (off == 0 && (*val & (1u << i)) && !t->enabled)
        {
          t->enabled = 1;
          m9_gpt_schedule (k);
        }
      else if (off == 4 && (*val & (1u << i)) && t->enabled)
        {
          t->enabled = 0;
          m9_gpt_schedule (k);
        }
      else if (off == 8 && (*val & m9_gpt_timil (k)) && t->irq)
        {
          t->irq = 0;
          m9_gpt_line (k);
        }
    }
  if (!write)
    *val = v;
  else if (first == 0 && off < 8 && m9_beep.enabled != m9_gpt[0].enabled)
    {
      m9_beep.enabled = m9_gpt[0].enabled;     /* timer 0 makes the beeper's tone */
      m9_beep_update ();
    }
  return 1;
}

/* Called from the patched dv-bfin_gptimer.c after every write to a timer's registers.  */
void
m9_timer_written (bu32 base, bu16 config, bu32 period, bu32 width)
{
  int i = m9_gpt_index (base), mode_changed;
  struct m9_gptimer *t;

  if (i < 0)
    return;
  t = &m9_gpt[i];
  mode_changed = ((t->config ^ config) & 0x13) != 0;
  t->config = config;
  t->period = period;
  t->width = width;
  if (t->enabled && (mode_changed || !t->ev))
    m9_gpt_schedule (i);
  if (i == 0)
    {
      m9_beep.config = config;
      m9_beep.period = period;
      m9_beep_update ();
    }
}

/* Called from the patched dv-bfin_gpio2.c after a write to a port's function enable register.  */
void
m9_gpio_fer (bu32 base, bu16 fer)
{
  if (base == 0xffc014e0u)              /* PB8: timer 0 output to the speaker */
    {
      m9_beep.fer = !!(fer & (1u << 8));
      m9_beep_update ();
    }
}

/* Called from the patched dv-bfin_gpio2.c after every write to a port's registers.  */
void
m9_gpio_written (bu32 base, bu16 latch, bu16 dir)
{
  if (base == 0xffc01540u && (dir & (1u << 8)))         /* PE8: beeper volume */
    m9_beep.loud = !(latch & (1u << 8));
  if (base == 0xffc014c0u && (dir & (1u << 9)))
    m9_prom_select (!(latch & (1u << 9)));
  if (base == 0xffc015e0u && (dir & (1u << 8)))         /* PJ8: real-time clock, active high */
    m9_rtc_cs = !!(latch & (1u << 8));
}

/* LCD panel controller on SPI2: 16-bit words with clock polarity 1 (SPI_CTL 0x5d21), high byte
   = register, low byte = value, sent LSB first so the firmware bit-reverses every field. The
   firmware's own decoder (0xb2760) names them: register 0 "Brightness (0..35h)", the 6-bit
   value B shifting black and white levels together (V-Black = 1310 - 20 B mV, V-White =
   4810 - 20 B mV); register 4 bits 4-7 "Contrast" C (VBlack - VWhite = 1700 + 120 C mV).
   "Monitor brightness" Low ... High writes B = 27, 18, 9, 4, 0 and C = 8, 10, 13, 14, 15
   (tables at 0xf16c1 and 0xf16bc), live while the cursor moves. In live mode changes go to the
   front end as a 'P' record "B C", which dims or brightens the screen accordingly.  */
static struct { unsigned char reg[256]; int b, c; } m9_panel = { .b = -1, .c = -1 };

static unsigned
m9_bitrev (unsigned v, int bits)
{
  unsigned r = 0;
  while (bits--)
    r = r << 1 | (v & 1), v >>= 1;
  return r;
}

static void
m9_panel_write (unsigned reg, unsigned v)
{
  int b, c;
  char rec[32];

  m9_panel.reg[reg & 0xff] = v;
  b = m9_bitrev (m9_panel.reg[0] & 0x3f, 6);
  c = m9_bitrev (m9_panel.reg[4] >> 4, 4);
  if ((reg != 0 && reg != 4) || (b == m9_panel.b && c == m9_panel.c))
    return;
  m9_panel.b = b;
  m9_panel.c = c;
  fprintf (stderr, "[m9] LCD panel: brightness %d (V-Black %d mV, V-White %d mV), contrast %d (%d mV)\n",
           b, 1310 - 20 * b, 4810 - 20 * b, c, 1700 + 120 * c);
  snprintf (rec, sizeof rec, "%d %d", b, c);
  m9_live_send ('P', rec, strlen (rec));
}

/* SPI buses (called from the patched dv-bfin_spi.c for every transfer). base tells the bus:
   0xffc00500 SPI0, 0xffc02300 SPI1, 0xffc02400 SPI2. SPI0 is answered by the top-cover
   controller model above, SPI1 by the sensor board's serial flash while it is selected, SPI2 by
   the real-time clock; otherwise nothing answers, MISO floats high and every byte read is 0xff. M9_SPI_LOG=1 prints each transfer (first 16 bytes).  */
void
m9_spi_xfer (unsigned base, unsigned flg, unsigned ctl, const unsigned char *tx,
             unsigned char *rx, unsigned n)
{
  static int log = -1;
  unsigned i;
  int bus = base == 0xffc00500u ? 0 : base == 0xffc02300u ? 1 : base == 0xffc02400u ? 2 : -1;

  if (rx)
    memset (rx, 0xff, n);
  if (bus == 0)
    {
      int extra = m9_mcu.extra;
      for (i = 0; i < n; i++)
        {
          unsigned char r = m9_mcu_byte (tx ? tx[i] : 0);
          if (rx)
            rx[i] = r;
        }
      if (m9_mcu.extra > extra)
        m9_mcu_pulse (9600);
    }
  if (bus == 1 && m9_prom.selected)
    for (i = 0; i < n; i++)
      {
        unsigned char r = m9_prom_byte (tx ? tx[i] : 0xff);
        if (rx)
          rx[i] = r;
      }
  if (bus == 2 && tx && !m9_rtc_cs && (ctl & 0x900) == 0x900)
    for (i = 0; i + 1 < n; i += 2)
      m9_panel_write (tx[i + 1], tx[i]);
  /* 16-bit words while PJ8 selects the real-time clock.  */
  if (bus == 2 && tx && m9_rtc_cs && (ctl & 0x100))
    for (i = 0; i + 1 < n; i += 2)
      {
        unsigned w = tx[i] | tx[i + 1] << 8;
        if ((w & 0xc00) == 0xc00)
          {
            if (rx)
              {
                rx[i] = m9_rtc_read (w >> 12);
                rx[i + 1] = 0;
              }
          }
        else if (w & 0x800)
          m9_rtc_write (w >> 12, w & 0xff);
      }
  if (log < 0)
    log = getenv ("M9_SPI_LOG") != NULL;
  if (!log)
    return;
  fprintf (stderr, "[m9] spi%d flg %04x ctl %04x n %u tx", bus, flg, ctl, n);
  for (i = 0; i < n && i < 16; i++)
    fprintf (stderr, tx ? " %02x" : " --", tx ? tx[i] : 0);
  fprintf (stderr, "%s rx", n > 16 ? " ..." : "");
  for (i = 0; i < n && i < 16; i++)
    fprintf (stderr, rx ? " %02x" : " --", rx ? rx[i] : 0);
  fprintf (stderr, "\n");
}

/* GPIO input pins and the camera's buttons (firmware 1.216).

   m9_gpio_read() is called from the patched dv-bfin_gpio2.c whenever the program reads a port,
   and whenever input levels are recomputed for the pin interrupt units. Ports A-J are at
   0xffc014c0 + 0x20 * n. For an input pin (direction in, input enabled) it returns the level
   modelled here; other pins read back the output latch as before.

   Fixed inputs:
     PA15  bottom plate present (1 = on; 0 shows "Attention / Bottom cover removed")
     PH2   SD card detect (0 = card inserted; 0x38464): inserted when M9_SD names an image
     PH0   SD card write protect (0x38498): 0, not protected
   M9_GPIO=A15=0,G3=1 overrides or adds fixed pins for experiments.

   Buttons. The keypad driver (0x6a5d8-0x6af68) reads two groups; the codes are what it hands
   to the GUI (0x40770 press, 0x407b8 release, 0x401d4 auto-repeat):
     - a 2x3 matrix on port E: rows PE6 (row 0) and PE4 (row 1) are driven low, columns PE3,
       PE5, PE7 are inputs that fall when a key is pressed. To find the key the driver releases
       one row at a time, so a key it calls (row r, column c) joins column c to the other row.
         row 0: col 0 'i', col 1 's'      row 1: col 0 't', col 1 'x', col 2 'v'
     - five direct inputs PJ2-PJ6, high while pressed: 'r' 'u' 'm' 'l' 'd'
     - the thumbwheel is the rotary counter (0xffc04200, device bfin_counter in emu/dv-m9.c),
       which the driver turns into 'w' and 'c'. wheel_cw / wheel_ccw turn it one detent (cw
       counts up and moves a menu selection down; which way that is on the camera is a guess).
   Every input above raises a pin interrupt (PINT3), after which the driver scans.

   M9_KEYS=menu@3000,up@4500+300 presses a button at a simulated time in ms (after reset) and
   holds it 150 ms or the given number of ms. Names are below; a single code letter also works.  */
static struct { int port, bit, level; } m9_pins[64] = {
  { 0, 15, 1 },
  { 7, 2, 1 },
};
static int m9_npins = 2, m9_pins_inited;

struct m9_key { const char *name; char code; int matrix_row, matrix_col, pj_bit, wheel; };
static const struct m9_key m9_keys[] = {
  { "wheel_cw",  0, -1, -1, -1, 1 },        /* counter up: menu selection moves down */
  { "wheel_ccw", 0, -1, -1, -1, -1 },       /* counter down: selection moves up */
  { "info",   'i', 0, 0, -1 },
  { "set",    's', 0, 1, -1 },
  { "key_t",  't', 1, 0, -1 },
  { "key_x",  'x', 1, 1, -1 },
  { "key_v",  'v', 1, 2, -1 },
  { "right",  'r', -1, -1, 2 },
  { "up",     'u', -1, -1, 3 },
  { "menu",   'm', -1, -1, 4 },
  { "left",   'l', -1, -1, 5 },
  { "down",   'd', -1, -1, 6 },
};
#define M9_NKEYS (int) (sizeof m9_keys / sizeof m9_keys[0])
static const int m9_row_pin[2] = { 6, 4 };       /* PE6, PE4 */
static const int m9_col_pin[3] = { 3, 5, 7 };    /* PE3, PE5, PE7 */
static int m9_key_down[M9_NKEYS];

extern int m9_sd_present (void);        /* emu/dv-m9.c */
extern void m9_cnt_turn (int steps);
extern int m9_sd_inserted;

static void
m9_gpio_init (void)
{
  const char *s = getenv ("M9_GPIO");
  int i;

  m9_pins_inited = 1;
  if (m9_sd_present ())
    {
      m9_pins[1].level = 0;                       /* PH2: card in */
      m9_pins[m9_npins].port = 7;                 /* PH0: not write protected */
      m9_pins[m9_npins].bit = 0;
      m9_pins[m9_npins++].level = 0;
    }
  while (s && *s)
    {
      char p;
      int bit, level, n = 0;

      if (sscanf (s, "%c%d=%d%n", &p, &bit, &level, &n) != 3 || p < 'A' || p > 'J')
        {
          fprintf (stderr, "[m9] M9_GPIO: cannot parse \"%s\" (want e.g. A15=1,G3=0)\n", s);
          break;
        }
      for (i = 0; i < m9_npins; i++)
        if (m9_pins[i].port == p - 'A' && m9_pins[i].bit == bit)
          break;
      if (i == m9_npins && m9_npins < 64)
        m9_npins++;
      m9_pins[i].port = p - 'A';
      m9_pins[i].bit = bit;
      m9_pins[i].level = level;
      s += n;
      if (*s == ',')
        s++;
    }
}

static void
m9_pin_set (int port, int bit, int level)
{
  int i;
  if (!m9_pins_inited)
    m9_gpio_init ();
  for (i = 0; i < m9_npins; i++)
    if (m9_pins[i].port == port && m9_pins[i].bit == bit)
      break;
  if (i == m9_npins)
    {
      if (m9_npins == 64)
        return;
      m9_npins++;
    }
  m9_pins[i].port = port;
  m9_pins[i].bit = bit;
  m9_pins[i].level = level;
}

bu16
m9_gpio_read (bu32 base, bu16 latch, bu16 dir, bu16 inen)
{
  int i, port = (int) (base - 0xffc014c0u) / 0x20;
  bu16 v = latch, in = ~dir & inen;

  if (!m9_pins_inited)
    m9_gpio_init ();

  if (port == 4)          /* keypad matrix: columns pulled up, pulled low through a pressed key */
    for (i = 0; i < 3; i++)
      {
        bu16 bit = 1 << m9_col_pin[i];
        int k, low = 0;

        if (!(in & bit))
          continue;
        for (k = 0; k < M9_NKEYS; k++)
          {
            bu16 row;
            if (!m9_key_down[k] || m9_keys[k].matrix_col != i)
              continue;
            row = 1 << m9_row_pin[1 - m9_keys[k].matrix_row];
            if ((dir & row) && !(latch & row))
              low = 1;
          }
        v = low ? (v & ~bit) : (v | bit);
      }
  if (port == 4 && (in & (1 << 10)))      /* PE10: top-cover controller ready pulse */
    v = m9_mcu_ready ? (v | (1 << 10)) : (v & ~(1 << 10));
  if (port == 6 && (in & (1 << 12)))      /* PG12: top-cover controller attention (PINT2, rising edge) */
    v = m9_mcu_attn ? (v | (1 << 12)) : (v & ~(1 << 12));
  if (port == 9)          /* direct buttons, high while pressed */
    for (i = 0; i < M9_NKEYS; i++)
      if (m9_keys[i].pj_bit >= 0 && (in & (1 << m9_keys[i].pj_bit)))
        v = m9_key_down[i] ? (v | (1 << m9_keys[i].pj_bit)) : (v & ~(1 << m9_keys[i].pj_bit));

  for (i = 0; i < m9_npins; i++)
    {
      bu16 bit = 1 << m9_pins[i].bit;
      if (m9_pins[i].port != port || !(in & bit))
        continue;
      v = m9_pins[i].level ? (v | bit) : (v & ~bit);
    }
  return v;
}

/* GPIO port devices, so input changes can be pushed to the pin interrupt units.  */
extern void bfin_gpio_m9_refresh (struct hw *me);
static struct hw *m9_gpio_devs[16];
static int m9_ngpio;

void
m9_gpio_register (struct hw *me)
{
  if (m9_ngpio < 16)
    m9_gpio_devs[m9_ngpio++] = me;
}

static void
m9_gpio_refresh_all (void)
{
  int i;
  for (i = 0; i < m9_ngpio; i++)
    bfin_gpio_m9_refresh (m9_gpio_devs[i]);
}

/* Simulated time. The core timer patch (M9_TIMER_DIV) makes one OS tick (10 ms on the camera,
   4.8M cycles at 480 MHz) last 4.8M / div simulator time units.  */
static unsigned long long
m9_ms_to_time (unsigned long long ms)
{
  const char *s = getenv ("M9_TIMER_DIV");
  unsigned long long div = s && atoi (s) > 0 ? (unsigned long long) atoi (s) : 1;
  return ms * 480000ull / div;
}

static double
m9_now_ms (SIM_CPU *cpu)
{
  return (double) sim_events_time (CPU_STATE (cpu)) / (double) m9_ms_to_time (1);
}

/* Timed events: button presses/releases (M9_KEYS) and screenshots (M9_SHOTS).  */
#define M9_MAX_EVENTS 128
static struct m9_event { unsigned long long at; int key, down; unsigned ms; } m9_events[M9_MAX_EVENTS];
static int m9_nevents;
static struct { unsigned char b[64]; int n; } m9_mcu_msgs[M9_MAX_EVENTS];
static int m9_nmcu_msgs;

static int
m9_event_cmp (const void *a, const void *b)
{
  const struct m9_event *x = a, *y = b;
  return x->at < y->at ? -1 : x->at > y->at;
}

static void
m9_events_add (unsigned ms, int key, int down)
{
  if (m9_nevents == M9_MAX_EVENTS)
    return;
  m9_events[m9_nevents].at = m9_ms_to_time (ms);
  m9_events[m9_nevents].key = key;
  m9_events[m9_nevents].down = down;
  m9_events[m9_nevents].ms = ms;
  m9_nevents++;
}

static void m9_event_fire (SIM_DESC sd, void *data);
static void m9_live_init (SIM_DESC sd);

static void
m9_events_init (SIM_CPU *cpu)
{
  SIM_DESC sd = CPU_STATE (cpu);
  const char *s;
  char name[32];
  int i;

  for (s = getenv ("M9_KEYS"); s && *s; )
    {
      unsigned at, hold = 150;
      int k, n = 0;

      if (sscanf (s, "%31[a-z_]@%u%n", name, &at, &n) != 2)
        {
          fprintf (stderr, "[m9] M9_KEYS: cannot parse \"%s\" (want e.g. menu@3000,up@4500+300)\n", s);
          break;
        }
      s += n;
      if (*s == '+')
        hold = strtoul (s + 1, (char **) &s, 10);
      for (k = 0; k < M9_NKEYS; k++)
        if (!strcmp (name, m9_keys[k].name) || (!name[1] && name[0] == m9_keys[k].code))
          break;
      if (k == M9_NKEYS)
        fprintf (stderr, "[m9] M9_KEYS: no button \"%s\"\n", name);
      else
        {
          m9_events_add (at, k, 1);
          m9_events_add (at + hold, k, 0);
        }
      if (*s == ',')
        s++;
    }
  for (s = getenv ("M9_SHOTS"); s && *s; )
    {
      char *end;
      unsigned at = strtoul (s, &end, 10);
      if (end == s)
        break;
      m9_events_add (at, -1, 0);
      s = *end == ',' ? end + 1 : end;
    }
  /* M9_MCU_SEND=3000:9001,3200:9008 makes the top-cover controller send a message of its own
     (hex bytes) at a simulated time in ms.  */
  for (s = getenv ("M9_MCU_SEND"); s && *s && m9_nmcu_msgs < M9_MAX_EVENTS; )
    {
      char *end;
      unsigned at = strtoul (s, &end, 10), n = 0;
      if (end == s || *end != ':')
        {
          fprintf (stderr, "[m9] M9_MCU_SEND: cannot parse \"%s\" (want e.g. 3000:9001)\n", s);
          break;
        }
      for (s = end + 1; isxdigit ((unsigned char) s[0]) && isxdigit ((unsigned char) s[1]) && n < 64; s += 2)
        {
          char h[3] = { s[0], s[1], 0 };
          m9_mcu_msgs[m9_nmcu_msgs].b[n++] = strtoul (h, NULL, 16);
        }
      m9_mcu_msgs[m9_nmcu_msgs].n = n;
      m9_events_add (at, -2 - m9_nmcu_msgs, 0);
      m9_nmcu_msgs++;
      if (*s == ',')
        s++;
    }
  m9_live_init (sd);
  qsort (m9_events, m9_nevents, sizeof m9_events[0], m9_event_cmp);
  /* Through the simulator's event queue, so an interrupt a button raises is taken between
     instructions like any device's (raising it from m9_hle() lost the jump to the vector).  */
  for (i = 0; i < m9_nevents; i++)
    {
      unsigned long long now = sim_events_time (sd);
      sim_events_schedule (sd, m9_events[i].at > now ? (int64_t) (m9_events[i].at - now) : 1,
                           m9_event_fire, &m9_events[i]);
    }
}

/* M9_SHOTS=2000,5000 writes the UI framebuffer (320x240 RGB at 0x9fe400, or M9_FB) at those
   simulated times to M9_SHOT_DIR (default emu/work/shots) as shot_<ms>.rgb; convert with
   emu/fb2png.py shot.rgb shot.png --addr 0.  */
static void
m9_shot (SIM_DESC sd, unsigned ms)
{
  const char *dir = getenv ("M9_SHOT_DIR");
  static unsigned char buf[320 * 240 * 3];
  char path[512];
  FILE *f;

  snprintf (path, sizeof path, "%s/shot_%05u.rgb", dir ? dir : "emu/work/shots", ms);
  sim_read (sd, m9_fb_addr, buf, sizeof buf);
  if ((f = fopen (path, "wb")))
    {
      fwrite (buf, 1, sizeof buf, f);
      fclose (f);
      fprintf (stderr, "[m9] %u ms: framebuffer written to %s\n", ms, path);
    }
  else
    fprintf (stderr, "[m9] %u ms: cannot write %s\n", ms, path);
}

static void
m9_event_fire (SIM_DESC sd, void *data)
{
  struct m9_event *e = data;
  SIM_CPU *cpu = STATE_CPU (sd, 0);

  if (e->key <= -2)
    {
      int i = -2 - e->key;
      fprintf (stderr, "[m9] %u ms: controller message", e->ms);
      for (int j = 0; j < m9_mcu_msgs[i].n; j++)
        fprintf (stderr, " %02x", m9_mcu_msgs[i].b[j]);
      fprintf (stderr, "\n");
      m9_mcu_post (m9_mcu_msgs[i].b, m9_mcu_msgs[i].n);
      return;
    }
  if (e->key < 0)
    {
      if (getenv ("M9_KEY_LOG"))
        {
          int p;
          for (p = 0; p < 4; p++)
            {
              bu32 b = 0xffc01400 + 0x30 * p;
              fprintf (stderr, "[m9]   PINT%d mask %08x assign %08x edge %08x invert %08x pins %08x latch %08x\n",
                       p, m9_peek32 (cpu, b), m9_peek32 (cpu, b + 0xc), m9_peek32 (cpu, b + 0x10),
                       m9_peek32 (cpu, b + 0x18), m9_peek32 (cpu, b + 0x20), m9_peek32 (cpu, b + 0x24));
            }
          for (p = 0; p < 10; p++)
            {
              bu32 b = 0xffc014c0 + 0x20 * p;
              unsigned char d[2], dir[2], ie[2];
              sim_read (sd, b + 0x04, d, 2);
              sim_read (sd, b + 0x10, dir, 2);
              sim_read (sd, b + 0x18, ie, 2);
              fprintf (stderr, "[m9]   port %c data %04x dir %04x inen %04x\n", 'A' + p,
                       d[0] | d[1] << 8, dir[0] | dir[1] << 8, ie[0] | ie[1] << 8);
            }
        }
      m9_shot (sd, e->ms);
      return;
    }
  if (m9_keys[e->key].wheel)
    {
      if (e->down)
        {
          fprintf (stderr, "[m9] %u ms: %s  @%llu insns\n", e->ms, m9_keys[e->key].name, m9_insns);
          m9_cnt_turn (m9_keys[e->key].wheel);
        }
      return;
    }
  m9_key_down[e->key] = e->down;
  fprintf (stderr, "[m9] %u ms: %s %s  @%llu insns\n", e->ms, m9_keys[e->key].name,
           e->down ? "pressed" : "released", m9_insns);
  m9_gpio_refresh_all ();
  if (getenv ("M9_KEY_LOG"))
    fprintf (stderr, "[m9]   PINT3 mask %08x latch %08x  SIC_ISR2 %08x  CEC IMASK %08x IPEND %08x ILAT %08x  pc %08x\n",
             m9_peek32 (cpu, 0xffc01490), m9_peek32 (cpu, 0xffc014b4), m9_peek32 (cpu, 0xffc00120),
             m9_peek32 (cpu, 0xffe02104), m9_peek32 (cpu, 0xffe02108), m9_peek32 (cpu, 0xffe0210c), PCREG);
}

/* Power and live mode.

   The program holds its own supply on with PB2 (set by the boot loader, which is not run here)
   and lets go of it to switch off: 0x72b02 writes PORTB_CLEAR = 4 at the end of a shutdown that
   the controller's message a0 (main switch to OFF) or the auto power-off timer starts. Reaching
   that address stops the simulation ("power off") at the next 10 ms monitor tick.

   M9_LIVE_IN=fd M9_LIVE_OUT=fd (emu/live.py sets them) make the simulator interactive:
     - simulated time is held to wall-clock time (M9_LIVE_SPEED=2 runs twice as fast);
     - the UI framebuffer is sent whenever it changes (at most every 40 ms);
     - commands are read from M9_LIVE_IN, one per line:
         k <button> 1|0    press / release a button (names as for M9_KEYS)
         w <n>             turn the thumbwheel n detents (negative: the other way)
         m <hex>           the top-cover controller sends a message, e.g. "m c30a0001"
         p <port><bit> 0|1 set an input pin, e.g. "p A15 0" (bottom plate off)
         c 0|1             take the SD card out / put it back
         b <hex>           the top-cover controller's port P0 (main switch lines, see command 32)
         h <0|1|2|9>       a finger on the release: off, half, down (see m9_fg_release); 9: the next "let go" gets lost
         r <hex>           print the 32-bit word at that address (debugging)
         s <x>             run at x times real time from now on (0: as fast as possible)
         f                 send the framebuffer again
         q                 stop
     - M9_LIVE_OUT carries records [type, 4-byte little-endian length, data]:
         F  the framebuffer, 320x240 RGB
         C  a command the camera sent the top-cover controller
         T  text: "off" when the camera switched itself off
         P  text "B C": the LCD panel's brightness and contrast registers (see m9_panel_write)
         B  text "t freq loud": the beeper started (freq in Hz) or stopped (0) (see m9_beep)  */
static int m9_live_in = -1, m9_live_out = -1;
static double m9_live_speed = 1, m9_live_wall0, m9_live_sim0, m9_live_next_frame;
static unsigned char m9_live_fb[320 * 240 * 3];
static int m9_live_fb_sent;
static char m9_live_line[512];
static int m9_live_line_len;

static double
m9_wall_ms (void)
{
  struct timespec t;
  clock_gettime (CLOCK_MONOTONIC, &t);
  return t.tv_sec * 1e3 + t.tv_nsec / 1e6;
}

static void
m9_live_send (char type, const void *p, unsigned n)
{
  unsigned char h[5] = { type, n & 0xff, (n >> 8) & 0xff, (n >> 16) & 0xff, n >> 24 };
  const unsigned char *b = p;
  unsigned done = 0;

  if (m9_live_out < 0)
    return;
  if (write (m9_live_out, h, 5) != 5)
    goto broken;
  while (done < n)
    {
      ssize_t w = write (m9_live_out, b + done, n - done);
      if (w <= 0 && errno != EINTR)
        goto broken;
      if (w > 0)
        done += w;
    }
  return;
 broken:
  fprintf (stderr, "[m9] live: front end gone, stopping\n");
  exit (0);
}

static void
m9_live_command (SIM_DESC sd, char *l)
{
  char name[32];
  int a, b, k;

  if (sscanf (l, "k %31s %d", name, &a) == 2)
    {
      for (k = 0; k < M9_NKEYS; k++)
        if (!strcmp (name, m9_keys[k].name) || (!name[1] && name[0] == m9_keys[k].code))
          break;
      if (k == M9_NKEYS)
        fprintf (stderr, "[m9] live: no button \"%s\"\n", name);
      else if (m9_keys[k].wheel)
        {
          if (a)
            m9_cnt_turn (m9_keys[k].wheel);
        }
      else
        {
          m9_key_down[k] = a != 0;
          m9_gpio_refresh_all ();
        }
    }
  else if (sscanf (l, "w %d", &a) == 1)
    m9_cnt_turn (a);
  else if (l[0] == 'm' && l[1] == ' ')
    {
      unsigned char m[64];
      int n = 0;
      for (l += 2; isxdigit ((unsigned char) l[0]) && isxdigit ((unsigned char) l[1]) && n < 64; l += 2)
        {
          char h[3] = { l[0], l[1], 0 };
          m[n++] = strtoul (h, NULL, 16);
        }
      if (n)
        m9_mcu_post (m, n);
    }
  else if (sscanf (l, "p %c%d %d", &name[0], &a, &b) == 3 && name[0] >= 'A' && name[0] <= 'J')
    {
      m9_pin_set (name[0] - 'A', a, b);
      m9_gpio_refresh_all ();
    }
  else if (sscanf (l, "c %d", &a) == 1)
    {
      m9_sd_inserted = a != 0;
      m9_pin_set (7, 2, !a);                      /* PH2 card detect, low when in */
      m9_gpio_refresh_all ();
    }
  else if (l[0] == 'b' && l[1] == ' ')
    m9_mcu_p0 = strtoul (l + 2, NULL, 16);
  else if (sscanf (l, "d %d %d", &a, &b) == 2)
    {
      m9_mcu_dial = a;
      m9_mcu_tv = b;
    }
  else if (sscanf (l, "x %d", &a) == 1)
    m9_mcu_norel = a;
  else if (sscanf (l, "h %d", &a) == 1)
    m9_fg_set (a);
  else if (l[0] == 'r' && l[1] == ' ')
    {
      bu32 a = strtoul (l + 2, NULL, 16);
      fprintf (stderr, "[m9] peek %08x = %08x\n", a, m9_peek32 (STATE_CPU (sd, 0), a));
    }
  else if (l[0] == 's' && l[1] == ' ')
    {
      m9_live_speed = atof (l + 2);
      m9_live_wall0 = m9_wall_ms ();
      m9_live_sim0 = m9_now_ms (STATE_CPU (sd, 0));
    }
  else if (l[0] == 'f')
    m9_live_fb_sent = 0;
  else if (l[0] == 'q')
    {
      SIM_CPU *cpu = STATE_CPU (sd, 0);
      sim_engine_halt (sd, cpu, NULL, PCREG, sim_exited, 0);
    }
  else if (l[0])
    fprintf (stderr, "[m9] live: cannot parse \"%s\"\n", l);
}

static void
m9_tick (SIM_DESC sd, void *data)
{
  SIM_CPU *cpu = STATE_CPU (sd, 0);
  double now = m9_now_ms (cpu);

  /* The program releases the power-hold line PB2 (0x72b02) and THEN runs power_final_halt
     (0x73060), which stores the settings to the body controller with one 32-byte message per
     changed block.  On the camera the supply stays up long enough for that; here the program
     keeps running for M9_POWEROFF_MS simulated ms (default 1500) after the release, and then
     until no block has come for 500 ms (10 s at most): a new camera stores every block, about
     70 of them, which takes longer than 1500 ms.  */
  if (m9_power_off == 1)
    {
      const char *g = getenv ("M9_POWEROFF_MS");
      m9_power_off_at = now + (g ? atof (g) : 1500.0);
      m9_power_off = 2;
      fprintf (stderr, "[m9] %.0f ms: the program released PB2; running until %.0f ms for the shutdown save  @%llu insns\n",
               now, m9_power_off_at, m9_insns);
    }
  if (m9_power_off == 2)
    {
      static unsigned seen;
      static double last, start;
      if (!start)
        start = now;
      if (m9_nvram_writes != seen)
        {
          seen = m9_nvram_writes;
          last = now;
        }
      if (last && now < last + 500 && m9_power_off_at < last + 500 && now < start + 10000)
        m9_power_off_at = last + 500;
    }
  if (m9_power_off == 2 && now >= m9_power_off_at)
    {
      fprintf (stderr, "[m9] %.0f ms: power off  @%llu insns\n", now, m9_insns);
      m9_live_send ('T', "off", 3);
      sim_engine_halt (sd, cpu, NULL, PCREG, sim_exited, 0);
    }

  if (m9_live_out >= 0 && now >= m9_live_next_frame)
    {
      static unsigned char fb[sizeof m9_live_fb];
      sim_read (sd, m9_fb_addr, fb, sizeof fb);
      if (!m9_live_fb_sent || memcmp (fb, m9_live_fb, sizeof fb))
        {
          memcpy (m9_live_fb, fb, sizeof fb);
          m9_live_send ('F', fb, sizeof fb);
          m9_live_fb_sent = 1;
        }
      m9_live_next_frame = now + 40;
      {
        char t[24];                                  /* simulated time, for tests (tools/emudrive.py) */
        m9_live_send ('N', t, snprintf (t, sizeof t, "%.0f", now));
      }
    }

  if (m9_live_in >= 0)
    for (;;)
      {
        char c;
        ssize_t r = read (m9_live_in, &c, 1);
        if (r == 0)
          {
            fprintf (stderr, "[m9] live: input closed, stopping\n");
            exit (0);
          }
        if (r < 0)
          break;
        if (c == '\n' || m9_live_line_len == (int) sizeof m9_live_line - 1)
          {
            m9_live_line[m9_live_line_len] = 0;
            m9_live_line_len = 0;
            m9_live_command (sd, m9_live_line);
          }
        else
          m9_live_line[m9_live_line_len++] = c;
      }

  if (m9_live_out >= 0 && m9_live_speed > 0)
    {
      /* hold simulated time to the wall clock; when the simulator falls behind (busy), do not
         let it race later to catch up by more than 200 ms */
      double ahead = (now - m9_live_sim0) / m9_live_speed - (m9_wall_ms () - m9_live_wall0);
      if (ahead > 1)
        usleep ((useconds_t) ((ahead > 100 ? 100 : ahead) * 1000));
      else if (ahead < -200)
        m9_live_wall0 -= -ahead - 200;
    }

  sim_events_schedule (sd, m9_ms_to_time (10), m9_tick, NULL);
}

static void
m9_live_init (SIM_DESC sd)
{
  const char *in = getenv ("M9_LIVE_IN"), *out = getenv ("M9_LIVE_OUT"), *sp = getenv ("M9_LIVE_SPEED");

  if (in && out)
    {
      m9_live_in = atoi (in);
      m9_live_out = atoi (out);
      fcntl (m9_live_in, F_SETFL, fcntl (m9_live_in, F_GETFL) | O_NONBLOCK);
      if (sp && atof (sp) > 0)
        m9_live_speed = atof (sp);
      m9_live_wall0 = m9_wall_ms ();
      m9_live_sim0 = m9_now_ms (STATE_CPU (sd, 0));
      fprintf (stderr, "[m9] live mode: commands on fd %d, frames on fd %d, speed %g\n",
               m9_live_in, m9_live_out, m9_live_speed);
    }
  sim_events_schedule (sd, m9_ms_to_time (10), m9_tick, NULL);
}
