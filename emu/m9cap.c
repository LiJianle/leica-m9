/* Taking pictures in the emulator: stand-ins for the sensor board (FPGA) and the two image chips (BF561).
   Included by m9hle.c, active only with M9_SCENE=photo.dng (set for emu/live.py; tools/captest.py).

   The camera program runs unchanged, from the release to the files on the SD card: exposure record, metering grid, AWB,
   二次测光, dynamic range level, looks, small picture, JPEG encoder, DNG writer. What it normally asks its other chips for is
   answered here at the entry of the driver functions (firmware 1.216; each address is checked against the stock code first):

     0x3cc14  thumb_fpga_dma_setup   the small picture 320 x 214 RGB and the 30 x 20 metering grid, from the DNG
     0x3ce20  thumbproc_wait_done    waits for the small picture, which comes with the readout
     0x6bf5c  bfif_wait_event        "the image chips are running"
     0x694b0  bfcmd_transact         commands to the image chips; command 4 brings the settings of a job (WB gains, tone table,
                                     matrix, resolution ...), emu/capture.py then computes the picture the chips would send
     0x3b6e4  bf2x_start_dma         the next 16 lines of it (DNG: u16 lines; JPG: 2 rows of 4:2:2 MCUs)
     0x3b590  bf2x_wait_dma_done     done
     0x68488  fpga_setup_readout     runs; interrupt reason 0 (sensor ready) follows
     0x685ac  fpga_set_reg13_bit8    runs (the exposure is over); then reason 9, the small picture, reason 5 (all read out)
     0x69d38  fpga_reg_read          register 0x0b, the reason of the FPGA's interrupt (pin PG11, PINT2 bit 11)
   and the top-cover controller sends message 0x91 (exposure values) after command 0x33.

   Not simulated: noise reduction, sharpening, the factory's list of bad pixels, lens shading of the image chips (the DNG has the last two in it).
   坏点屏蔽 is: capture.py repairs the points of the table when the settings of the picture say so.  */

#include <math.h>

static const char *m9_cap_scene;                 /* M9_SCENE */
static char m9_cap_dir[256];
static unsigned char *m9_cap_data;               /* the picture the chips send */
static size_t m9_cap_len, m9_cap_pos;
static unsigned char m9_cap_job[8][37];          /* settings of the jobs the chips still have to deliver, in order */
static int m9_cap_jobs;
static int m9_cap_irq;                           /* pending FPGA interrupt reasons */
static SIM_DESC m9_cap_sd;
static int m9_cap_preview;                       /* the small picture has arrived */
static unsigned char m9_cap_small[320 * 214 * 12 + 3712];   /* capture.py's small picture (i32) and metering grid (u16) */
static bu32 m9_cap_waiter, m9_cap_waiting;       /* thumbproc's return address and object while it waits */

/* places in the program */
enum { AT_THUMB, AT_THUMB_WAIT, AT_CHIPS, AT_COMMAND, AT_LINES, AT_LINES_DONE, AT_FPGA_REG, AT_READOUT, AT_EXPOSED, AT_SHADE1, AT_SHADE2, AT_N };
static const struct m9_cap_at
{
  struct { bu32 pc, code; } at[AT_N];           /* entry and the code there: a changed or different program is left alone */
  bu32 delay, buffers, bfif;                    /* cyg_thread_delay; pointers to the picture buffers and to the image chip interface */
  unsigned char luts[8];                        /* header words 2 and 3 of the LUTS archive */
} m9_cap_m9 = {
  {
    { 0x3cc14, 0xe14105edu }, { 0x3ce20, 0x322805fdu }, { 0x6bf5c, 0x0c020560u }, { 0x694b0, 0x322805e3u }, { 0x3b6e4, 0x05ed3210u },
    { 0x3b590, 0xe14a05f5u }, { 0x69d38, 0x322005fbu }, { 0x68488, 0x322905edu }, { 0x685ac, 0x0003e800u },
    { 0xaffa8, 0x0000e801u }, { 0xafffa, 0x0000e801u },
  }, 0xc0030, 0xe30cc, 0xe2f94, { 0x44, 0x0b, 0, 0, 0xd0, 0x0c, 0, 0 }
}, *m9_cap_p = &m9_cap_m9;

static void m9_mcu_post (const unsigned char *b, int n);
static void m9_pin_set (int port, int bit, int level);
static void m9_gpio_refresh_all (void);
static unsigned long long m9_ms_to_time (unsigned long long ms);

static void
m9_cap_init (SIM_CPU *cpu)
{
  const char *t = getenv ("TMPDIR");
  m9_cap_scene = getenv ("M9_SCENE");
  if (m9_cap_scene && !*m9_cap_scene)
    m9_cap_scene = NULL;
  if (!m9_cap_scene)
    return;
  m9_cap_sd = CPU_STATE (cpu);
  snprintf (m9_cap_dir, sizeof m9_cap_dir, "%s/m9cap.XXXXXX", t && *t ? t : "/tmp");
  if (!mkdtemp (m9_cap_dir))
    {
      fprintf (stderr, "[m9] capture: no temporary folder\n");
      m9_cap_scene = NULL;
    }
  else
    fprintf (stderr, "[m9] capture: pictures come from %s\n", m9_cap_scene);
}

static void
m9_cap_quit (void)
{
  char p[400];
  static const char *n[] = { "preview", "message", "image", "luts", NULL };
  int i;
  if (!m9_cap_scene)
    return;
  for (i = 0; n[i]; i++)
    {
      snprintf (p, sizeof p, "%s/%s", m9_cap_dir, n[i]);
      unlink (p);
    }
  rmdir (m9_cap_dir);
}

/* run emu/capture.py WHAT and read its answer into m9_cap_data */
static int
m9_cap_make (const char *what, const char *arg)
{
  char cmd[2400], p[400], here[1024], *s;
  FILE *f;
  long n;

  snprintf (here, sizeof here, "%s", __FILE__);
  if ((s = strrchr (here, '/')))
    *s = 0;
  snprintf (cmd, sizeof cmd, "python3 '%s/capture.py' %s '%s' '%s' %s 1>&2", here, what, m9_cap_scene, m9_cap_dir, arg);
  snprintf (p, sizeof p, "%s/%s", m9_cap_dir, what);
  unlink (p);
  if (system (cmd) != 0 || !(f = fopen (p, "rb")))
    {
      fprintf (stderr, "[m9] capture: %s failed\n", what);
      return 0;
    }
  fseek (f, 0, SEEK_END);
  n = ftell (f);
  rewind (f);
  free (m9_cap_data);
  m9_cap_data = malloc (n);
  m9_cap_len = fread (m9_cap_data, 1, n, f);
  m9_cap_pos = 0;
  fclose (f);
  return 1;
}

static void
m9_cap_irq_fire (SIM_DESC sd, void *data)
{
  if (data)
    {
      m9_cap_irq |= (int) (intptr_t) data;
      m9_pin_set (6, 11, 1);
      m9_gpio_refresh_all ();
      if (m9_cap_irq & 0x20)
        fprintf (stderr, "[m9] capture: readout finished\n");
    }
}

static void
m9_cap_preview_in (SIM_DESC sd, void *data)
{
  m9_cap_preview = 1;
}

static void
m9_cap_exposure (SIM_DESC sd, void *data)
{
  /* message 0x91: 2/3 aperture estimate, 4/5 focal length, 0xa/0xb Tv, 0x11/0x12 ... in 1/256 EV; from capture.py's "preview" run */
  unsigned char m[27];
  char p[400];
  FILE *f;
  memset (m, 0, sizeof m);
  snprintf (p, sizeof p, "%s/message", m9_cap_dir);
  if ((f = fopen (p, "rb")))
    {
      if (fread (m, 1, sizeof m, f) != sizeof m)
        fprintf (stderr, "[m9] capture: short message file\n");
      fclose (f);
      unlink (p);
    }
  m[0] = 0x91;
  m[1] = 0;
  m9_mcu_post (m, sizeof m);
  m9_fg_exposed (sd);
}

/* the controller got command 0x33: it opens the shutter, then reports the exposure */
static void
m9_cap_open (void)
{
  if (m9_cap_scene && m9_cap_sd)
    sim_events_schedule (m9_cap_sd, m9_ms_to_time (120), m9_cap_exposure, NULL);
}

static void
m9_cap_command33 (void)
{
  if (!m9_fg_busy)
    m9_cap_open ();
}

static void
m9_cap_put16 (unsigned char *p, unsigned v)
{
  p[0] = v & 0xff;
  p[1] = v >> 8 & 0xff;
}

/* thumb_shading_setup (0xaff60) has filled its table (30 x 20 x RGB, Q14): the sensor board delivers black included and lens
   shading not corrected, so take out what the camera program is going to put in */
static void
m9_cap_sensor (SIM_CPU *cpu, bu32 obj)
{
  SIM_DESC sd = CPU_STATE (cpu);
  static unsigned char out[320 * 214 * 6];
  unsigned char t[3600], *g = m9_cap_small + 320 * 214 * 12;
  bu32 rec = m9_peek32 (cpu, obj + 0x4200), slot = m9_peek32 (cpu, rec + 0x35c), base = m9_peek32 (cpu, m9_cap_p->buffers);
  int black = m9_peek32 (cpu, rec + 0x4c) & 0xffff, x, y, c, i;
#define SHADE(j, i, c) ((double) (t[6 * ((j) * 30 + (i)) + 2 * (c)] | t[6 * ((j) * 30 + (i)) + 2 * (c) + 1] << 8) / 16384)
  sim_read (sd, obj + 0x50e8, t, sizeof t);
  for (i = 0; i < 1800; i++)
    {
      double s = SHADE (0, 0, i), v = g[2 * i] | g[2 * i + 1] << 8;
      m9_cap_put16 (out + 2 * i, s > 0 ? (unsigned) fmin (ceil (v / s) + black, 65535) : 0);
    }
  sim_write (sd, base + 0x2be300 + slot * 0xe80, out, 3600);
  for (y = 0; y < 214; y++)
    for (x = 0; x < 320; x++)
      {
        /* sensor pixel of this point (see capture.py) -> place in the grid (cells of 174 pixels around 2635, 1758) */
        double u = ((x + .5) * 16.5 - 32.5 - 2635) / 174 + 14.5, w = ((y + .5) * 16.4 - 19.7 - 1758) / 174 + 9.5;
        int p = u < 0 ? 0 : u >= 29 ? 28 : (int) u, q = w < 0 ? 0 : w >= 19 ? 18 : (int) w;
        u = fmax (0, fmin (1, u - p));
        w = fmax (0, fmin (1, w - q));
        for (c = 0; c < 3; c++)
          {
            unsigned char *a = m9_cap_small + 4 * (3 * (320 * y + x) + c);
            int v = (int) (a[0] | a[1] << 8 | a[2] << 16 | (bu32) a[3] << 24);
            double s = (1 - w) * ((1 - u) * SHADE (q, p, c) + u * SHADE (q, p + 1, c)) + w * ((1 - u) * SHADE (q + 1, p, c) + u * SHADE (q + 1, p + 1, c));
            v = (int) (v / (s > 0 ? s : 1) + 4 * black + .5);
            m9_cap_put16 (out + 2 * (3 * (320 * y + x) + c), v < 0 ? 0 : v > 65535 ? 65535 : v);
          }
      }
  sim_write (sd, base + slot * 0x64500, out, sizeof out);
#undef SHADE
}

/* the size block (23 of the 39 bytes): width, height, 16 lines, bytes per line, stripe widths; as GetImageDimensions 0xffa12796 */
static void
m9_cap_size (unsigned char *a, const unsigned char *s, int dp2)
{
  static const unsigned short out[5] = { 1456, 1056, 720, 480, 352 }, in[5] = { 1152, 864, 576, 384, 288 }, h[5] = { 3472, 2592, 1728, 1152, 864 };
  int fmt = s[4], r = fmt == 3 && s[5] < 5 ? s[5] : 0, w = dp2 ? out[r] : in[r];
  m9_cap_put16 (a, 2 * (out[r] + in[r]));
  m9_cap_put16 (a + 2, h[r]);
  m9_cap_put16 (a + 4, 16);
  m9_cap_put16 (a + (dp2 ? 8 : 6), 4 * w);
  m9_cap_put16 (a + (dp2 ? 0x12 : 0xe), w);
  m9_cap_put16 (a + (dp2 ? 0x14 : 0x10), w);
  a[0x16] = fmt == 3 ? 3 : 0;
}

/* tone tables, matrices and look tables: the LUTS archive as the running program holds it in memory */
static void
m9_cap_luts (SIM_CPU *cpu)
{
  static unsigned char b[0x400000];        /* the PROCESS archive, loaded from the flash at start (0x73b24) */
  char p[400];
  FILE *f;
  size_t i, n;
  sim_read (CPU_STATE (cpu), 0x5abe80, b, sizeof b);
  for (i = 0; i + 0x20000 < sizeof b && memcmp (b + i + 8, m9_cap_p->luts, 8); i += 4)
    ;
  snprintf (p, sizeof p, "%s/luts", m9_cap_dir);
  if ((f = fopen (p, "wb")))
    {
      fwrite (b + i, 1, sizeof b - i, f);
      fclose (f);
    }
  /* the table of bad pixels: entry 2 of the archive, {offset, size, "GAINMAP"} (tools/pixfix.py) */
  snprintf (p, sizeof p, "%s/points", m9_cap_dir);
  unlink (p);
  i = b[0x2c] | b[0x2d] << 8 | b[0x2e] << 16 | (size_t) b[0x2f] << 24;
  n = b[0x30] | b[0x31] << 8 | b[0x32] << 16 | (size_t) b[0x33] << 24;
  if (!memcmp (b + 0x34, "GAINMAP", 8) && i < sizeof b && n < sizeof b - i && (f = fopen (p, "wb")))
    {
      fwrite (b + i, 1, n, f);
      fclose (f);
    }
}

static int
m9_cap_hle (SIM_CPU *cpu, bu32 pc)
{
  SIM_DESC sd = CPU_STATE (cpu);
  bu32 a, b, n;
  unsigned char z[64], s[80];
  int i;
  for (i = 0; i < AT_N; i++)
    if (m9_cap_p->at[i].pc == pc)
      break;
  if (i == AT_N || m9_peek32 (cpu, pc) != m9_cap_p->at[i].code)
    return 0;
  switch (i)
    {
    case AT_THUMB:
      a = m9_peek32 (cpu, m9_peek32 (cpu, DREG (0) + 0x4234) + 0x35c);
      b = m9_peek32 (cpu, m9_cap_p->buffers);
      {
        unsigned char *data = m9_cap_data;                /* with the release held at C the picture before may still be on its way */
        size_t len = m9_cap_len, pos = m9_cap_pos;
        m9_cap_data = NULL;
        if (m9_cap_make ("preview", "") && m9_cap_len == sizeof m9_cap_small)
          {
            memcpy (m9_cap_small, m9_cap_data, sizeof m9_cap_small);
            sim_write (sd, b + 0x2be300 + a * 0xe80, m9_cap_small + 320 * 214 * 12, 3712);
            fprintf (stderr, "[m9] capture: small picture and metering grid in slot %u\n", a);
          }
        free (m9_cap_data);
        m9_cap_data = data;
        m9_cap_len = len;
        m9_cap_pos = pos;
      }
      m9_cap_preview = 0;
      m9_return (cpu, 0);
      return 1;
    case AT_SHADE1:
      m9_cap_sensor (cpu, PREG (5));
      return 0;
    case AT_SHADE2:
      m9_cap_sensor (cpu, PREG (5));
      return 0;
    /* two functions that run as they are; the FPGA answers a little later */
    case AT_READOUT:
      sim_events_schedule (sd, m9_ms_to_time (10), m9_cap_irq_fire, (void *) (intptr_t) 1);
      return 0;
    case AT_EXPOSED:
      sim_events_schedule (sd, m9_ms_to_time (5), m9_cap_irq_fire, (void *) (intptr_t) 0x200);
      sim_events_schedule (sd, m9_ms_to_time (150), m9_cap_preview_in, NULL);
      sim_events_schedule (sd, m9_ms_to_time (300), m9_cap_irq_fire, (void *) (intptr_t) 0x20);
      return 0;
    case AT_THUMB_WAIT:
      if (RETSREG != pc)
        {
          m9_cap_waiter = RETSREG;
          m9_cap_waiting = DREG (0);
        }
      sim_read (sd, m9_cap_waiting + 0x423c, s, 1);
      if (!m9_cap_preview && !s[0])
        {
          SET_RETSREG (pc);                     /* cyg_thread_delay (1), then here again */
          SET_DREG (0, 1);                      /* a 64-bit number of ticks */
          SET_DREG (1, 0);
          SET_PCREG (m9_cap_p->delay);
          BFIN_CPU_STATE.did_jump = true;
          return 1;
        }
      SET_RETSREG (m9_cap_waiter);
      m9_return (cpu, s[0] ? (bu32) -0x50dd : 0);
      return 1;
    case AT_CHIPS:
      if (DREG (1) != 3)
        break;
      m9_return (cpu, 0);
      return 1;
    case AT_COMMAND:
      n = m9_peek32 (cpu, SPREG + 0x10);
      b = m9_peek32 (cpu, SPREG + 0x14);
      memset (z, 0, sizeof z);
      if (DREG (1) == 4)
        {
          int dp2 = DREG (0) - m9_peek32 (cpu, m9_cap_p->bfif) == 0x43c8;
          sim_read (sd, m9_peek32 (cpu, SPREG + 0xc), s, 37);
          m9_cap_size (z, s, dp2);
          if (s[6] == 0 && !dp2 && m9_cap_jobs < 8)
            memcpy (m9_cap_job[m9_cap_jobs++], s, 37);
        }
      if (DREG (1) != 5 && DREG (1) != 6)
        {
          fprintf (stderr, "[m9] capture: image chip command %u:", DREG (1));
          for (i = 0, a = m9_peek32 (cpu, SPREG + 0xc); a && i < (int) DREG (2) && i < 40; i++)
            {
              sim_read (sd, a + i, s, 1);
              fprintf (stderr, " %02x", s[0]);
            }
          fprintf (stderr, "\n");
        }
      if (DREG (1) == 5 && DREG (0) - m9_peek32 (cpu, m9_cap_p->bfif) == 0x433c)
        {
          char hex[80] = "";
          for (i = 0; i < 37 && m9_cap_jobs; i++)
            sprintf (hex + 2 * i, "%02x", m9_cap_job[0][i]);
          if (m9_cap_jobs)
            memmove (m9_cap_job[0], m9_cap_job[1], 37 * --m9_cap_jobs);
          m9_cap_luts (cpu);
          if (!*hex || !m9_cap_make ("image", hex))
            {
              fprintf (stderr, "[m9] capture: error, no picture to send\n");
              m9_cap_len = 0;
            }
        }
      if (b && n && n <= sizeof z)
        sim_write (sd, b, z, n);
      m9_return (cpu, n <= sizeof z ? n : 0);
      return 1;
    case AT_LINES:
      n = DREG (2);
      if (m9_cap_len && m9_cap_pos == m9_cap_len)       /* the JPEG encoder starts one block more than there are */
        {
          m9_return (cpu, 0);
          return 1;
        }
      if (m9_cap_pos + n > m9_cap_len)
        {
          fprintf (stderr, "[m9] capture: error, %u bytes asked at %zu of %zu\n", n, m9_cap_pos, m9_cap_len);
          m9_return (cpu, (bu32) -1);
          return 1;
        }
      sim_write (sd, DREG (1), m9_cap_data + m9_cap_pos, n);
      m9_cap_pos += n;
      m9_return (cpu, 0);
      return 1;
    case AT_LINES_DONE:
      if (m9_peek32 (cpu, DREG (0) + 0x426c) != DREG (1))
        {
          m9_return (cpu, 0);
          return 1;
        }
      a = m9_peek32 (cpu, m9_peek32 (cpu, DREG (0)) + 0x50);      /* as 0x3b696 does: tail call of method +0x50 with 1 */
      SET_DREG (1, 1);
      SET_PCREG (a);
      BFIN_CPU_STATE.did_jump = true;
      return 1;
    case AT_FPGA_REG:
      if (DREG (1) != 0xb)
        break;
      s[0] = m9_cap_irq & 0xff;
      s[1] = m9_cap_irq >> 8 & 0xff;
      m9_cap_irq = 0;
      m9_pin_set (6, 11, 0);
      m9_gpio_refresh_all ();
      sim_write (sd, DREG (2), s, 2);
      m9_return (cpu, 0);
      return 1;
    }
  return 0;
}
