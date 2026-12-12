/* M9: simulator devices the BF547 model lacks. Included into dv-bfin_nfc.c by emu/patch-sim.sh,
   which registers them as two more device types next to "bfin_nfc" (so the generated device
   table needs no change) and adds them to the BF547's device list:
     bfin_sdh       SD host controller (0xFFC03900) with an SDHC card behind it
     bfin_counter   rotary counter (0xFFC04200): the camera's thumbwheel
   The SIC table already has their interrupt lines ("mask0"/"mask1", "stat") and the DMA
   controller already names "sdh" as the peripheral of channel 22.

   SD host

   The card is a raw disk image given by M9_SD=path (FAT32 inside an MBR partition, as a
   camera formats it). Without M9_SD the slot is empty and every command times out.
   M9_SD_LOG=1 prints the commands and data transfers.

   What the firmware 1.216 driver (0x6ec00-0x70a00) does, and what this models:
     - commands: ARGUMENT, then COMMAND with CMD_E; it polls STATUS for CMD_SENT,
       CMD_RESP_END, CMD_TIME_OUT or CMD_CRC_FAIL, reads RESP_CMD/RESPONSE0-3 and clears
       STATUS with STATUS_CLR.
     - data: before the command it writes DATA_CTL (block size, direction), programs DMA22
       (32-bit words, enabled) and DATA_LGTH; after the response it sets DATA_CTL DTX_E|DMA_E
       and MASK1, waits for the SDH data interrupt (vector 0x57, from MASK1) and then requires
       STATUS to read exactly DAT_END|DAT_BLK_END (0x500).
   Data moves through the simulator's DMA engine, which calls this device's dma read/write
   functions; they return 0 (the engine retries) until the transfer is enabled.  */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/stat.h>

#define SDH_CMD_CRC_FAIL   0x001
#define SDH_DAT_CRC_FAIL   0x002
#define SDH_CMD_TIME_OUT   0x004
#define SDH_DAT_TIME_OUT   0x008
#define SDH_CMD_RESP_END   0x040
#define SDH_CMD_SENT       0x080
#define SDH_DAT_END        0x100
#define SDH_DAT_BLK_END    0x400

enum { SD_IDLE, SD_READY, SD_IDENT, SD_STBY, SD_TRAN, SD_DATA, SD_RCV, SD_PRG };
enum { X_NONE, X_READ, X_READBUF, X_WRITE };

struct bfin_m9_sdh
{
  /* This top portion matches common dv_bfin struct.  */
  bu32 base;
  struct hw *dma_master;
  bool acked;

  bu32 pwr_ctl, clk_ctl, argument, command, resp_cmd, resp[4], data_timer, data_lgth,
       data_ctl, status, mask0, mask1, e_status, e_mask, cfg, rd_wait_en;
  int irq0, irq1;

  /* card */
  int fd, log;
  unsigned long long blocks;          /* 512-byte blocks */
  int state, app, rca, blklen;
  int xfer;                           /* pending data phase of the last command */
  int multi;                          /* that command was READ/WRITE_MULTIPLE_BLOCK */
  unsigned long long xoff;            /* image offset of the data */
  unsigned xpos;                      /* bytes moved so far */
  unsigned char xbuf[64];             /* data of register reads (SCR, SD status, switch) */
  unsigned xbuf_len;
};

static void
m9_sdh_irq (struct hw *me, struct bfin_m9_sdh *s)
{
  int l0 = (s->status & s->mask0) != 0, l1 = (s->status & s->mask1) != 0;
  if (l0 != s->irq0)
    hw_port_event (me, 0, s->irq0 = l0);
  if (l1 != s->irq1)
    hw_port_event (me, 1, s->irq1 = l1);
}

static bu32
m9_sdh_card_status (struct bfin_m9_sdh *s)
{
  return (s->state << 9) | 0x100 | (s->app ? 0x20 : 0);
}

static void
m9_sdh_be32 (bu32 *r, const unsigned char *b)
{
  int i;
  for (i = 0; i < 4; i++)
    r[i] = (bu32) b[4 * i] << 24 | b[4 * i + 1] << 16 | b[4 * i + 2] << 8 | b[4 * i + 3];
}

/* returns 1 when the card answers, 0 for no response (timeout) */
static int
m9_sdh_card_command (struct bfin_m9_sdh *s, int idx, bu32 arg)
{
  int app = s->app;
  bu32 *r = s->resp;

  s->app = 0;
  r[0] = r[1] = r[2] = r[3] = 0;
  s->resp_cmd = idx;
  if (app)
    switch (idx)
      {
      case 6:                           /* SET_BUS_WIDTH */
      case 23:                          /* SET_WR_BLK_ERASE_COUNT */
      case 42:                          /* SET_CLR_CARD_DETECT */
        r[0] = m9_sdh_card_status (s);
        return 1;
      case 13:                          /* SD_STATUS: 64 bytes */
        memset (s->xbuf, 0, 64);
        s->xbuf[0] = 0x80 * 0;          /* 1-bit/4-bit set by ACMD6; not tracked */
        s->xbuf[8] = 0x02;              /* speed class 4 */
        s->xbuf_len = 64;
        s->xfer = X_READBUF;
        r[0] = m9_sdh_card_status (s);
        return 1;
      case 41:                          /* SD_SEND_OP_COND: ready, SDHC, 2.7-3.6 V */
        if (s->state == SD_IDLE && (arg & 0x00ff8000))
          s->state = SD_READY;
        r[0] = 0xc0ff8000;
        s->resp_cmd = 0x3f;
        return 1;
      case 51:                          /* SEND_SCR: SD 2.0, 1/4-bit bus, SDHC security */
        memset (s->xbuf, 0, 8);
        s->xbuf[0] = 0x02;
        s->xbuf[1] = 0x35;
        s->xbuf[2] = 0x80;
        s->xbuf_len = 8;
        s->xfer = X_READBUF;
        r[0] = m9_sdh_card_status (s);
        return 1;
      }

  switch (idx)
    {
    case 0:                             /* GO_IDLE_STATE */
      s->state = SD_IDLE;
      s->xfer = X_NONE;
      return 1;
    case 2:                             /* ALL_SEND_CID */
    case 10:                            /* SEND_CID */
      {
        static const unsigned char cid[16] = {
          0x1d, 'L', 'C', 'M', '9', 'E', 'M', 'U', 0x10, 0x12, 0x34, 0x56, 0x78, 0x01, 0x6c, 0x01 };
        m9_sdh_be32 (r, cid);
        if (idx == 2)
          s->state = SD_IDENT;
        s->resp_cmd = 0x3f;
        return 1;
      }
    case 3:                             /* SEND_RELATIVE_ADDR */
      s->state = SD_STBY;
      r[0] = (bu32) s->rca << 16 | (SD_STBY << 9) | 0x100;
      return 1;
    case 6:                             /* SWITCH_FUNC: 64-byte status */
      memset (s->xbuf, 0, 64);
      s->xbuf[1] = 0x64;                /* 100 mA */
      s->xbuf[12] = 0x80;               /* group 1 supports default and high speed */
      s->xbuf[13] = 0x03;
      s->xbuf[16] = (arg & 0xf) == 1 ? 0x01 : 0x00;
      s->xbuf_len = 64;
      s->xfer = X_READBUF;
      r[0] = m9_sdh_card_status (s);
      return 1;
    case 7:                             /* SELECT/DESELECT_CARD */
      s->state = (arg >> 16) == (bu32) s->rca ? SD_TRAN : SD_STBY;
      r[0] = m9_sdh_card_status (s);
      return 1;
    case 8:                             /* SEND_IF_COND: echo voltage and check pattern */
      r[0] = arg & 0xfff;
      return 1;
    case 9:                             /* SEND_CSD: version 2.0 (SDHC) */
      {
        unsigned long long c = s->blocks / 1024 - 1;      /* C_SIZE: units of 512 KiB */
        unsigned char csd[16] = {
          0x40, 0x0e, 0x00, 0x32, 0x5b, 0x59, 0x00, 0, 0, 0, 0x7f, 0x80, 0x0a, 0x40, 0x00, 0x01 };
        csd[7] = (c >> 16) & 0x3f;
        csd[8] = (c >> 8) & 0xff;
        csd[9] = c & 0xff;
        m9_sdh_be32 (r, csd);
        s->resp_cmd = 0x3f;
        return 1;
      }
    case 12:                            /* STOP_TRANSMISSION */
      s->xfer = X_NONE;
      s->state = SD_TRAN;
      r[0] = m9_sdh_card_status (s);
      return 1;
    case 13:                            /* SEND_STATUS */
      r[0] = m9_sdh_card_status (s);
      return 1;
    case 16:                            /* SET_BLOCKLEN */
      s->blklen = arg;
      r[0] = m9_sdh_card_status (s);
      return 1;
    case 17:                            /* READ_SINGLE_BLOCK */
    case 18:                            /* READ_MULTIPLE_BLOCK */
    case 24:                            /* WRITE_BLOCK */
    case 25:                            /* WRITE_MULTIPLE_BLOCK */
      r[0] = m9_sdh_card_status (s);
      if (arg >= s->blocks)
        {
          r[0] |= 0x80000000;           /* OUT_OF_RANGE */
          s->xfer = X_NONE;
          return 1;
        }
      s->xfer = idx < 24 ? X_READ : X_WRITE;
      s->multi = idx == 18 || idx == 25;
      s->xoff = (unsigned long long) arg * 512;
      s->state = idx < 24 ? SD_DATA : SD_RCV;
      return 1;
    case 23:                            /* SET_BLOCK_COUNT */
    case 32: case 33: case 38:          /* erase */
      r[0] = m9_sdh_card_status (s);
      return 1;
    case 55:                            /* APP_CMD */
      s->app = 1;
      r[0] = m9_sdh_card_status (s);
      return 1;
    }
  return 0;
}

/* the card is in the slot (1), out (0), or as M9_SD says (-1); emu/m9hle.c's live mode
   changes it together with the card-detect pin */
int m9_sd_inserted = -1;

static void
m9_sdh_start (struct hw *me, struct bfin_m9_sdh *s)
{
  int idx = s->command & 0x3f, rsp = (s->command & 0x40) != 0, app = s->app, ok;

  if (s->fd < 0 || !m9_sd_inserted)
    ok = 0;
  else
    ok = m9_sdh_card_command (s, idx, s->argument);
  if (rsp)
    s->status |= ok ? SDH_CMD_RESP_END : SDH_CMD_TIME_OUT;
  else
    s->status |= SDH_CMD_SENT;
  if (s->log)
    fprintf (stderr, "[m9] SD %s%d arg %08x -> %s %08x %08x %08x %08x\n",
             app ? "ACMD" : "CMD", idx, s->argument,
             !rsp ? "sent" : ok ? "resp" : "timeout", s->resp[0], s->resp[1], s->resp[2], s->resp[3]);
  m9_sdh_irq (me, s);
}

/* a data phase is moving when the command set one up and the program enabled it */
static int
m9_sdh_data_ready (struct bfin_m9_sdh *s, int read)
{
  if (!(s->data_ctl & 1) || s->xfer == X_NONE || s->xpos >= s->data_lgth)
    return 0;
  return read ? (s->xfer == X_READ || s->xfer == X_READBUF) : s->xfer == X_WRITE;
}

static void
m9_sdh_data_done (struct hw *me, struct bfin_m9_sdh *s)
{
  if (s->xpos < s->data_lgth)
    return;
  s->status |= SDH_DAT_END | SDH_DAT_BLK_END;
  if (s->log)
    fprintf (stderr, "[m9] SD   %s %u bytes at %llu (block %llu)\n",
             s->xfer == X_WRITE ? "wrote" : "read", s->data_lgth, s->xoff, s->xoff / 512);
  if (s->xfer == X_READ || s->xfer == X_WRITE)
    s->xoff += s->data_lgth;            /* a multi-block command continues there */
  /* A single-block command (and a register read) is over once its data has moved. Left
     pending, the driver's next DATA_CTL write (DTX_E, before the next CMD17) let the DMA
     engine move the following block early; the real CMD17 then found its data gone and the
     driver waited for DAT_END for ever (the mount-time FAT scan hung at a timing-dependent
     sector).  On a card, data only ever follows its own command.  */
  if (s->xfer == X_READBUF || !s->multi)
    s->xfer = X_NONE;
  s->state = SD_TRAN;
  m9_sdh_irq (me, s);
}

static unsigned
m9_sdh_move (struct hw *me, struct bfin_m9_sdh *s, unsigned char *buf, unsigned n, int read)
{
  unsigned long long off;

  if (!m9_sdh_data_ready (s, read))
    return 0;
  if (n > s->data_lgth - s->xpos)
    n = s->data_lgth - s->xpos;
  off = s->xoff + s->xpos;
  if (s->xfer == X_READBUF)
    {
      unsigned i;
      for (i = 0; i < n; i++)
        buf[i] = s->xpos + i < s->xbuf_len ? s->xbuf[s->xpos + i] : 0;
    }
  else if (read)
    {
      ssize_t got = pread (s->fd, buf, n, off);
      if (got < (ssize_t) n)
        memset (buf + (got > 0 ? got : 0), 0, n - (got > 0 ? got : 0));
    }
  else if (pwrite (s->fd, buf, n, off) != (ssize_t) n)
    fprintf (stderr, "[m9] SD image write failed at %llu\n", off);
  s->xpos += n;
  m9_sdh_data_done (me, s);
  return n;
}

static unsigned
bfin_m9_sdh_io_write_buffer (struct hw *me, const void *source, int space,
                             address_word addr, unsigned nr_bytes)
{
  struct bfin_m9_sdh *s = hw_data (me);
  bu32 off = addr - s->base, v = nr_bytes == 4 ? dv_load_4 (source) : dv_load_2 (source);

  if (!dv_bfin_mmr_require_16_32 (me, addr, nr_bytes, true))
    return 0;
  switch (off)
    {
    case 0x00: s->pwr_ctl = v; break;
    case 0x04: s->clk_ctl = v; break;
    case 0x08: s->argument = v; break;
    case 0x0c:
      s->command = v;
      if (v & 0x400)
        m9_sdh_start (me, s);
      break;
    case 0x24: s->data_timer = v; break;
    case 0x28: s->data_lgth = v & 0xffff; break;
    case 0x2c:
      if ((v & 1) && !(s->data_ctl & 1))
        s->xpos = 0;                    /* a new data phase */
      s->data_ctl = v;
      break;
    case 0x38:
      s->status &= ~(v & 0x7ff);
      m9_sdh_irq (me, s);
      break;
    case 0x3c: s->mask0 = v; m9_sdh_irq (me, s); break;
    case 0x40: s->mask1 = v; m9_sdh_irq (me, s); break;
    case 0xc0: s->e_status &= ~v; break;
    case 0xc4: s->e_mask = v; break;
    case 0xc8: s->cfg = v; break;
    case 0xcc: s->rd_wait_en = v; break;
    default:
      if (off >= 0x80 && off < 0xc0)    /* FIFO, programmed I/O */
        {
          unsigned char b[4];
          dv_store_4 (b, v);
          m9_sdh_move (me, s, b, 4, 0);
        }
      break;
    }
  return nr_bytes;
}

static unsigned
bfin_m9_sdh_io_read_buffer (struct hw *me, void *dest, int space,
                            address_word addr, unsigned nr_bytes)
{
  struct bfin_m9_sdh *s = hw_data (me);
  bu32 off = addr - s->base, v = 0;

  if (!dv_bfin_mmr_require_16_32 (me, addr, nr_bytes, false))
    return 0;
  switch (off)
    {
    case 0x00: v = s->pwr_ctl; break;
    case 0x04: v = s->clk_ctl; break;
    case 0x08: v = s->argument; break;
    case 0x0c: v = s->command; break;
    case 0x10: v = s->resp_cmd; break;
    case 0x14: case 0x18: case 0x1c: case 0x20: v = s->resp[(off - 0x14) / 4]; break;
    case 0x24: v = s->data_timer; break;
    case 0x28: v = s->data_lgth; break;
    case 0x2c: v = s->data_ctl; break;
    case 0x30: v = s->xpos < s->data_lgth ? s->data_lgth - s->xpos : 0; break;
    case 0x34: v = s->status; break;
    case 0x3c: v = s->mask0; break;
    case 0x40: v = s->mask1; break;
    case 0x48: v = 0; break;
    case 0xc0: v = s->e_status; break;
    case 0xc4: v = s->e_mask; break;
    case 0xc8: v = s->cfg; break;
    case 0xcc: v = s->rd_wait_en; break;
    default:
      if (off >= 0x80 && off < 0xc0)
        {
          unsigned char b[4] = { 0, 0, 0, 0 };
          m9_sdh_move (me, s, b, 4, 1);
          v = dv_load_4 (b);
        }
      else if (off >= 0xd0)             /* peripheral id registers */
        v = 0;
      break;
    }
  if (nr_bytes == 4)
    dv_store_4 (dest, v);
  else
    dv_store_2 (dest, v);
  return nr_bytes;
}

/* DMA22 reads from the card (memory writes) */
static unsigned
bfin_m9_sdh_dma_read_buffer (struct hw *me, void *dest, int space,
                             unsigned_word addr, unsigned nr_bytes)
{
  return m9_sdh_move (me, hw_data (me), dest, nr_bytes, 1);
}

/* DMA22 writes to the card */
static unsigned
bfin_m9_sdh_dma_write_buffer (struct hw *me, const void *source, int space,
                              unsigned_word addr, unsigned nr_bytes,
                              int violate_read_only_section)
{
  return m9_sdh_move (me, hw_data (me), (unsigned char *) source, nr_bytes, 0);
}

static const struct hw_port_descriptor bfin_m9_sdh_ports[] =
{
  { "mask0", 0, 0, output_port, },
  { "mask1", 1, 0, output_port, },
  { NULL, 0, 0, 0, },
};

static void
bfin_m9_sdh_finish (struct hw *me)
{
  struct bfin_m9_sdh *s;
  reg_property_spec reg;
  address_word attach_address;
  int attach_space;
  unsigned attach_size;
  const char *img = getenv ("M9_SD");

  s = HW_ZALLOC (me, struct bfin_m9_sdh);
  set_hw_data (me, s);
  set_hw_io_read_buffer (me, bfin_m9_sdh_io_read_buffer);
  set_hw_io_write_buffer (me, bfin_m9_sdh_io_write_buffer);
  set_hw_dma_read_buffer (me, bfin_m9_sdh_dma_read_buffer);
  set_hw_dma_write_buffer (me, bfin_m9_sdh_dma_write_buffer);
  set_hw_ports (me, bfin_m9_sdh_ports);

  if (!hw_find_reg_array_property (me, "reg", 0, &reg))
    hw_abort (me, "\"reg\" property must contain three addr/size entries");
  hw_unit_address_to_attach_address (hw_parent (me), &reg.address, &attach_space,
                                     &attach_address, me);
  hw_unit_size_to_attach_size (hw_parent (me), &reg.size, &attach_size, me);
  hw_attach_address (hw_parent (me), 0, attach_space, attach_address, attach_size, me);
  s->base = attach_address;

  s->fd = -1;
  s->rca = 0x4d39;                      /* "M9" */
  s->blklen = 512;
  s->log = getenv ("M9_SD_LOG") != NULL;
  if (img && *img)
    {
      struct stat st;
      s->fd = open (img, O_RDWR);
      if (s->fd < 0 || fstat (s->fd, &st) != 0 || st.st_size < 64 * 1024 * 1024)
        {
          fprintf (stderr, "[m9] M9_SD: cannot use %s (need a raw image of at least 64 MB)\n", img);
          if (s->fd >= 0)
            close (s->fd);
          s->fd = -1;
        }
      else
        {
          s->blocks = (unsigned long long) st.st_size / 512 / 1024 * 1024;   /* whole 512 KiB */
          fprintf (stderr, "[m9] SD card: %s, %llu MB\n", img, s->blocks / 2048);
        }
    }
}

/* nonzero when a card image is in the slot (m9hle.c drives the card-detect pin from this) */
int m9_sd_present (void);
int
m9_sd_present (void)
{
  const char *img = getenv ("M9_SD");
  struct stat st;
  return img && *img && stat (img, &st) == 0 && st.st_size >= 64 * 1024 * 1024;
}

/* Rotary counter (CNT, 0xFFC04200): the thumbwheel. The firmware (0x6ac98) zeroes the counter,
   enables the up-count and down-count interrupts (IMASK 6) and, in its interrupt handler
   (0x6ac12), reads COUNTER and STATUS, clears STATUS and turns the change into the keys 'w' and
   'c'. A turn is injected with m9_cnt_turn(steps) (emu/m9hle.c, M9_KEYS wheel_cw / wheel_ccw).  */

struct bfin_m9_cnt
{
  /* This top portion matches common dv_bfin struct.  */
  bu32 base;
  struct hw *dma_master;
  bool acked;

  bu16 config, imask, status, command, debounce;
  bu32 counter, max, min;
  int irq;
};

static struct hw *m9_cnt_dev;

static void
m9_cnt_irq (struct hw *me, struct bfin_m9_cnt *c)
{
  int l = (c->status & c->imask) != 0;
  if (l != c->irq)
    hw_port_event (me, 0, c->irq = l);
}

static unsigned
bfin_m9_cnt_io_write_buffer (struct hw *me, const void *source, int space,
                             address_word addr, unsigned nr_bytes)
{
  struct bfin_m9_cnt *c = hw_data (me);
  bu32 off = addr - c->base, v = nr_bytes == 4 ? dv_load_4 (source) : dv_load_2 (source);

  if (!dv_bfin_mmr_require_16_32 (me, addr, nr_bytes, true))
    return 0;
  switch (off)
    {
    case 0x00: c->config = v; break;
    case 0x04: c->imask = v; m9_cnt_irq (me, c); break;
    case 0x08: c->status &= ~v; m9_cnt_irq (me, c); break;      /* write 1 to clear */
    case 0x0c:
      if (v & 0x001)                    /* W1LCNT_ZERO */
        c->counter = 0;
      if (v & 0x004)                    /* W1LCNT_MIN */
        c->counter = c->min;
      if (v & 0x008)                    /* W1LCNT_MAX */
        c->counter = c->max;
      break;
    case 0x10: c->debounce = v; break;
    case 0x14: c->counter = v; break;
    case 0x18: c->max = v; break;
    case 0x1c: c->min = v; break;
    }
  return nr_bytes;
}

static unsigned
bfin_m9_cnt_io_read_buffer (struct hw *me, void *dest, int space,
                            address_word addr, unsigned nr_bytes)
{
  struct bfin_m9_cnt *c = hw_data (me);
  bu32 off = addr - c->base, v = 0;

  if (!dv_bfin_mmr_require_16_32 (me, addr, nr_bytes, false))
    return 0;
  switch (off)
    {
    case 0x00: v = c->config; break;
    case 0x04: v = c->imask; break;
    case 0x08: v = c->status; break;
    case 0x0c: v = c->command; break;
    case 0x10: v = c->debounce; break;
    case 0x14: v = c->counter; break;
    case 0x18: v = c->max; break;
    case 0x1c: v = c->min; break;
    }
  if (nr_bytes == 4)
    dv_store_4 (dest, v);
  else
    dv_store_2 (dest, v);
  return nr_bytes;
}

/* the thumbwheel moved by steps detents (positive: counting up) */
void m9_cnt_turn (int steps);
void
m9_cnt_turn (int steps)
{
  struct bfin_m9_cnt *c;

  if (!m9_cnt_dev || !steps)
    return;
  c = hw_data (m9_cnt_dev);
  if (!(c->config & 1))                 /* CNTE: counter off */
    return;
  c->counter += steps;
  c->status |= steps > 0 ? 0x002 : 0x004;       /* UCII : DCII */
  m9_cnt_irq (m9_cnt_dev, c);
}

static const struct hw_port_descriptor bfin_m9_cnt_ports[] =
{
  { "stat", 0, 0, output_port, },
  { NULL, 0, 0, 0, },
};

static void
bfin_m9_cnt_finish (struct hw *me)
{
  struct bfin_m9_cnt *c;
  reg_property_spec reg;
  address_word attach_address;
  int attach_space;
  unsigned attach_size;

  c = HW_ZALLOC (me, struct bfin_m9_cnt);
  set_hw_data (me, c);
  set_hw_io_read_buffer (me, bfin_m9_cnt_io_read_buffer);
  set_hw_io_write_buffer (me, bfin_m9_cnt_io_write_buffer);
  set_hw_ports (me, bfin_m9_cnt_ports);

  if (!hw_find_reg_array_property (me, "reg", 0, &reg))
    hw_abort (me, "\"reg\" property must contain three addr/size entries");
  hw_unit_address_to_attach_address (hw_parent (me), &reg.address, &attach_space,
                                     &attach_address, me);
  hw_unit_size_to_attach_size (hw_parent (me), &reg.size, &attach_size, me);
  hw_attach_address (hw_parent (me), 0, attach_space, attach_address, attach_size, me);
  c->base = attach_address;
  m9_cnt_dev = me;
}
