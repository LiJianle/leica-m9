#!/usr/bin/env python3
"""Step 122 (the owner, 2026-12-24): 检测坏点 takes its three pictures by itself: 「让用户盖上镜头盖 盖好了点击 准备好了 就开始自动拍三张」.

The guide says: lens cap on, shutter dial at 1/30. Buttons 取消 / 准备好了 (准备好了 selected). Then the camera
- looks at the main switch (must be S) and the shutter speed dial (must be 1/30) in the controller's memory (command 32, as step 96):
  the slow frames of an "A" with the cap on (up to 32 s), a "B" or a self-timer never start; a wrong one is named in the guide;
- asks the controller for a picture with Leica's own request (command 12, stock wrapper 0x3f9c0, used by USB tethering and by the
  factory command "relb"): there it goes exactly the way of the release button (0xc7bb6), with all its refusals (battery, shutter
  fault, exposure going on). Shutter, sensor and power code are not touched. Three times, the next one when no picture is
  waiting to be written any more; before each one switch and dial are looked at again;
- then runs the detection of step 14 on the three newest DNGs, as after 「已拍好」 before.
The automatic review stays out of it: when its time is over it closes whatever is on the screen, the result too.
While it runs, a picture is taken as DNG with ISO 400 whatever the settings say; only the record of that picture is changed, the
settings are not touched, so nothing has to be put back when the battery is taken out in between. Exposure bracketing would
change the shutter speed: it must be off.
No picture within 8 s, or not written after 120 s: the guide's result box says so.

All of it runs in the main thread, driven by one timer (event 0x7c46): as long as the state is not 0 the timer is armed, so nothing the user does
meanwhile (the release, taking the card out) leaves the camera in the state 「ISO 400, DNG」.
Pieces (free dead code, tools/freespace.py): au_data, au_rd, au_chk, au_show, au_box, au_new, au_go, au_end, au_fire, au_arm, au_evt, au_poll,
au_busy, au_rev, au_iso, au_fmt. Hooks: the answer 准备好了 (step 14's guide, 0xd2b80 ..), a box opens (0xda80c), event 5 (0x48ed0), main thread message 0x4e20 (0x101f7c), the ISO (0x35392) and the file format (0x37888) of a new picture's record.

    python3 tools/autoshot122.py mods/m9-plus/mod-menu121.json mods/m9-plus/mod-menu122.json        test: tools/autoshot122test.py
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import menu119
import pixguide as pg
import sw96
from freespace import free
from infocells import call_target
from pixopts import ROOT, built_image, put
from swprof118 import Asm

BASE = 0x20000
STEP_NAME = '第 122 步：检测坏点自动拍三张'
EVT, TICKS, SHOW = 0x7c46, 20, 60                          # own event of the main thread; 0.2 s; how long 「第 1 张, 共 3 张」 is on the screen before the picture
START_MAX, DONE_MAX = 40, 600                              # x 0.2 s
SHOTS, ISO400, DNG = 3, 8, 3                               # index of ISO 400 (table 0xe99ec), of "DNG" (0xe30a8)
ACQ, IOCTL, RELEASE = 0xe2f68, 0x34e20, 1
REC, NREC, RSIZE, RSTATE = 0x1bcb0, 7, 0x57c, 0x574        # the picture records of the capture object; state 2, 3 taking, 4 waiting to be written
SETPTR, PROFILE, PSIZE, BRACKET = 0xe2fc8, 0x488, 0xac, 0xa4                  # settings object, active profile, size of one; 包围曝光 0 off / 1 on
UI = 0xe2f6c                                               # the main thread's object; its screen +0x4398
SW, DIAL, TV, TV30 = 0x3e0, 0x3d2e, 0x1dbe, 0x500           # controller memory: port P0, kind of the dial position (0 A, 1 speed, 2 B), its Tv in 1/256 EV
ISO_SITE, FMT_SITE, ENTER = 0x35392, 0x37888, 0xda80c
REV_SITE, REV_OUT = 0x48ed0, 0x48f72                       # stock 0x48e84 (events), event 5: P2 = 0xe2f84; its way out
GUIDE = 'Lens cap on, dial to 1/30 s\nReady: 3 shots by itself'
T = {'t_dial': ('Set the shutter dial\nto 1/30 s, then Ready', '快门转盘不在 1/30\n请转到 1/30\n再选准备好了', '快門轉盤不在 1/30\n請轉到 1/30\n再選準備好了'),
     't_sw': ('Set the main switch\nto S, then Ready', '主开关不在 S\n请拨到 S\n再选准备好了', '主開關不在 S\n請撥到 S\n再選準備好了'),
     't_bkt': ('Switch exposure bracketing\noff first', '包围曝光开着\n请先在 SET 里关闭', '包圍曝光開著\n請先在 SET 裡關閉'),
     't_fail': ('Failed: no picture\nCheck battery and SD card', '失败:没有拍成\n请检查电池和 SD 卡', '失敗:沒有拍成\n請檢查電池和 SD 卡')}
T_SHOT = 'Taking picture 1 of 3\nLeave the lens cap on'
TEXTS = {GUIDE: ('盖上镜头盖\n快门转盘转到 1/30\n相机会自动拍 3 张', '蓋上鏡頭蓋\n快門轉盤轉到 1/30\n相機會自動拍 3 張'),
         'Ready': ('准备好了', '準備好了'), 'Cancel': ('取消', '取消'),
         '\nCheck the lens cap, Retry': ('\n请盖紧镜头盖, 再检测一次', '\n請蓋緊鏡頭蓋, 再檢測一次'),
         **{T_SHOT.replace('1', str(k)): (f'正在自动拍摄\n第 {k} 张, 共 3 张\n请不要取下镜头盖', f'正在自動拍攝\n第 {k} 張, 共 3 張\n請不要取下鏡頭蓋') for k in (1, 2, 3)}, **{v[0]: v[1:] for v in T.values()}}
IN_PLACE = {menu119.GUIDE_EN: (GUIDE, 62), 'Go shoot': ('Cancel', 10), 'Done': ('Ready', 10), '\nCap on, ISO 400, 1/30: 3 DNG': ('\nCheck the lens cap, Retry', 31)}     # text in step 14's guide -> (new, room)
GONE = [menu119.GUIDE_EN, 'Go shoot', 'Done', '\nCap on, ISO 400, 1/30: 3 DNG', 'Cap on, ISO 400, 1/30: 3 DNG']
ST, CNT, TGT, TIM, INI, SEEN, TOBJ = 0, 4, 8, 12, 16, 20, 24          # au_data: 0 idle / 1..3 picture; pictures begun; wanted (0: not asked for yet); 0.2 s steps; timer made; box shown again; timer


def pieces(V):
    def au_data(a, G):
        a.label('au_data'); a.data(bytes(TOBJ + 0x50))

    def words(n, t):
        def f(a, G): a.label(n); b = t.encode() + b'\0'; a.data(b + bytes(-len(b) % 4))
        return f

    def au_rd(a, G):                                      # R0 address in the controller's memory, R1 bytes (1, 2) -> R0 the bytes, -1 error
        a.label('au_rd')
        a.push(7, 5); a.link(0x120)
        a.shl('R0', 8); a.li('R2', 0x32); a.or_('R0', 'R0', 'R2'); a.st32('FP', -8, 'R0'); a.mov('R7', 'R1'); a.shl('R1', 8); a.st32('FP', -4, 'R1')           # 32 lo hi 00 | 00 n
        a.li('R0', 0); a.st32('FP', -0xc, 'R0')
        a.mov('R0', 'FP'); a.li('R1', -0x10c); a.add('R0', 'R0', 'R1'); a.mov('P5', 'R0'); a.st32('SP', 0xc, 'R0'); a.st32('P5', 0, 'R1')
        a.mov('R0', 'FP'); a.add7('R0', -0xc); a.st32('SP', 0x10, 'R0')
        a.mov('R1', 'FP'); a.add7('R1', -8); a.li('R2', 6); a.li('R0', sw96.BODY); a.call(sw96.TRANSACT)
        a.cmp('R0', '<', 0); a.if_cc('r_bad')
        a.ld32('R0', 'FP', -0xc); a.add7('R7', 2); a.cmp('R0', '==', 'R7'); a.if_cc('r_bad', neg=True)
        a.ldw('R0', 'P5', 0); a.li('R1', 0x32); a.cmp('R0', '==', 'R1'); a.if_cc('r_bad', neg=True)                   # 32 00
        a.ldb('R0', 'P5', 2); a.cmp('R7', '==', 3); a.if_cc('r_r'); a.ldb('R1', 'P5', 3); a.shl('R1', 8); a.or_('R0', 'R0', 'R1'); a.jump_s('r_r')
        a.label('r_bad'); a.li('R0', -1)
        a.label('r_r'); a.unlink(); a.pop(7, 5); a.rts()

    def au_chk(a, G):                                     # -> R0 0 ready / the text that says what is not
        a.label('au_chk')
        a.link(0xc)
        a.li('P0', SETPTR); a.ld32('P0', 'P0', 0); a.ld32('R0', 'P0', PROFILE); a.li('R1', PSIZE); a.mul('R0', 'R1'); a.mov('P1', 'R0'); a.add('P0', 'P0', 'P1'); a.ld32('R1', 'P0', BRACKET)
        a.li('R0', G['t_bkt']); a.cmp('R1', '==', 0); a.if_cc('c_r', neg=True)
        a.li('R0', SW); a.li('R1', 1); a.call(G['au_rd']); a.btst('R0', 1); a.li('R0', G['t_sw']); a.if_cc('c_r')                 # an error is -1: not S
        a.li('R0', DIAL); a.li('R1', 1); a.call(G['au_rd']); a.cmp('R0', '==', 1); a.if_cc('c_no', neg=True)
        a.li('R0', TV); a.li('R1', 2); a.call(G['au_rd']); a.li('R1', TV30); a.cmp('R0', '==', 'R1'); a.li('R0', 0); a.if_cc('c_r')
        a.label('c_no'); a.li('R0', G['t_dial'])
        a.label('c_r'); a.unlink(); a.rts()

    def au_show(a, G):                                    # box R1 (0x3d..0x3f) on R0 with the text R2 and the auto-close time R3, this once
        a.label('au_show')
        a.push(7, 5); a.link(0x1c)
        a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1'); a.mov('R0', 'R1'); a.add7('R0', -pg.ID_GUIDE); a.li('R1', pg.DEF_SIZE); a.mul('R0', 'R1'); a.li('R1', V['defs']); a.add('R0', 'R0', 'R1'); a.mov('P5', 'R0')
        a.ld32('R7', 'P5', 0x24); a.ld32('R0', 'P5', 0x10); a.st32('FP', -0xc, 'R0'); a.st32('P5', 0x24, 'R2'); a.st32('P5', 0x10, 'R3')
        a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.li('R2', 0); a.li('R3', 0); a.st32('SP', 0xc, 'R3'); a.call(pg.MB_SHOW)
        a.st32('P5', 0x24, 'R7'); a.ld32('R0', 'FP', -0xc); a.st32('P5', 0x10, 'R0')
        a.li('R0', 0); a.unlink(); a.pop(7, 5); a.rts()

    def au_box(a, G):                                     # the box 「第 k 张, 共 3 张」, k = the state; it stays until something else is shown
        a.label('au_box')
        a.li('P0', G['au_data']); a.ld32('R1', 'P0', ST); a.add7('R1', ord('0')); a.li('P0', G['t_shot'] + T_SHOT.index('1')); a.stb('P0', 0, 'R1')
        a.li('P0', V['curbox']); a.ld32('R0', 'P0', 0); a.li('R1', pg.ID_BUSY); a.li('R2', G['t_shot']); a.li('R3', 0); a.jump_l(G['au_show'])

    def au_new(a, G):                                     # R0 the number of the next picture: its box, and the picture itself SHOW later
        a.label('au_new')
        a.link(0xc); a.li('P0', G['au_data']); a.st32('P0', ST, 'R0'); a.li('R1', 0); a.st32('P0', TGT, 'R1'); a.st32('P0', SEEN, 'R1')
        a.call(G['au_box']); a.li('R0', SHOW); a.call(G['au_arm']); a.li('R0', 0); a.unlink(); a.rts()

    def au_go(a, G):                                      # R0 box: the answer 准备好了, in place of the box 「正在检测」
        a.label('au_go')
        a.link(0x10); a.st32('FP', -4, 'R0'); a.call(G['au_chk']); a.mov('R2', 'R0'); a.ld32('R0', 'FP', -4); a.unlink()
        a.cmp('R2', '==', 0); a.if_cc('g_no', neg=True)
        a.li('P0', G['au_data']); a.li('R1', 0); a.st32('P0', CNT, 'R1'); a.li('R0', 1); a.jump_l(G['au_new'])
        a.label('g_no'); a.li('R1', pg.ID_GUIDE); a.li('R3', 0); a.jump_l(G['au_show'])

    def au_end(a, G):                                     # it stops here: box R1 with the text R2, closed by itself after R3 (0 never)
        a.label('au_end')
        a.li('P0', G['au_data']); a.li('R0', 0); a.st32('P0', ST, 'R0'); a.li('P0', V['curbox']); a.ld32('R0', 'P0', 0); a.jump_l(G['au_show'])

    def au_fire(a, G):                                    # one picture
        a.label('au_fire')
        a.push(None, 5); a.link(0x14); a.li('P5', G['au_data'])
        a.call(G['au_chk']); a.mov('R2', 'R0'); a.li('R1', pg.ID_GUIDE); a.cmp('R2', '==', 0); a.if_cc('f_no', neg=True)
        a.ld32('R0', 'P5', CNT); a.add7('R0', 1); a.st32('P5', TGT, 'R0'); a.li('R2', 0); a.st32('P5', TIM, 'R2')
        a.st32('SP', 0xc, 'R2'); a.st32('SP', 0x10, 'R2'); a.li('P0', ACQ); a.ld32('R0', 'P0', 0); a.li('R1', RELEASE); a.call(IOCTL)
        a.cmp('R0', '<', 0); a.if_cc('f_bad'); a.li('R0', TICKS); a.call(G['au_arm']); a.jump_s('f_r')
        a.label('f_bad'); a.li('R2', G['t_fail']); a.li('R1', pg.ID_RESULT)
        a.label('f_no'); a.li('R3', 0); a.call(G['au_end'])
        a.label('f_r'); a.li('R0', 0); a.unlink(); a.pop(None, 5); a.rts()

    def au_arm(a, G):                                     # au_poll in R0 ticks (10 ms)
        a.label('au_arm')
        a.push(7, 5); a.link(0x1c); a.li('P5', G['au_data']); a.mov('R7', 'R0')
        a.ld32('R0', 'P5', INI); a.cmp('R0', '==', 0); a.if_cc('a_go', neg=True); a.li('R0', 1); a.st32('P5', INI, 'R0')
        a.li('P2', sw96.UIROOT); a.ld32('R1', 'P2', 0); a.li('R2', sw96.ISO_TIMER + 0x3c); a.add('R1', 'R1', 'R2'); a.mov('P2', 'R1'); a.ld32('R1', 'P2', 0); a.li('R0', G['au_data'] + TOBJ); a.call(sw96.TIMER_INIT)
        a.label('a_go')
        a.li('R0', 1); a.st32('SP', 0xc, 'R0'); a.li('R0', EVT); a.st32('SP', 0x10, 'R0'); a.li('R0', 0); a.st32('SP', 0x14, 'R0'); a.st32('SP', 0x18, 'R0')
        a.li('R0', G['au_data'] + TOBJ); a.li('R1', sw96.EVT_MSG); a.mov('R2', 'R7'); a.call(sw96.TIMER_START)
        a.unlink(); a.pop(7, 5); a.rts()

    def au_evt(a, G):                                     # main thread message 0x4e20 (R0 object, R1 message)
        a.label('au_evt')
        a.mov('P0', 'R1'); a.ld32('R2', 'P0', 8); a.li('R3', EVT); a.cmp('R2', '==', 'R3'); a.if_far(V['prev_evt'], neg=True)
        a.link(0xc); a.li('P0', G['au_data']); a.ld32('R0', 'P0', ST); a.cmp('R0', '==', 0); a.if_cc('e_r')
        a.ld32('R0', 'P0', TGT); a.cmp('R0', '==', 0); a.if_cc('e_f'); a.call(G['au_poll']); a.jump_s('e_r')
        a.label('e_f'); a.call(G['au_fire'])
        a.label('e_r'); a.li('P0', UI); a.ld32('R0', 'P0', 0); a.li('R1', 0x4398); a.add('R0', 'R0', 'R1'); a.mov('P0', 'R0'); a.ld32('P0', 'P0', 0); a.ld32('P0', 'P0', 0x18); a.li('R1', 0); a.call_p('P0')        # draw it now, as stock does after a key: the detection keeps this thread busy
        a.li('R0', 0); a.unlink(); a.rts()

    def au_poll(a, G):                                    # is this picture taken and written? then the next one, or the detection. Every way out arms the timer or ends with au_end
        a.label('au_poll')
        a.push(7, 5); a.link(0xc); a.li('P5', G['au_data'])
        a.ld32('R7', 'P5', TIM); a.add7('R7', 1); a.st32('P5', TIM, 'R7')
        a.li('R1', START_MAX); a.ld32('R0', 'P5', CNT); a.ld32('R2', 'P5', TGT); a.cmp('R0', '<', 'R2'); a.if_cc('p_t')
        a.call(G['au_busy']); a.li('R1', DONE_MAX); a.cmp('R0', '==', 0); a.if_cc('p_t', neg=True)
        a.ld32('R0', 'P5', ST); a.cmp('R0', '==', SHOTS); a.if_cc('p_det'); a.add7('R0', 1); a.call(G['au_new']); a.jump_s('p_r')
        a.label('p_det'); a.li('R1', pg.ID_BUSY); a.li('R2', V['t_busy']); a.li('R3', pg.BUSY_TICKS); a.call(G['au_end']); a.jump_s('p_r')
        a.label('p_t'); a.cmp('R7', '<', 'R1'); a.if_cc('p_again')
        a.li('R1', pg.ID_RESULT); a.li('R2', G['t_fail']); a.li('R3', 0); a.call(G['au_end']); a.jump_s('p_r')
        a.label('p_again'); a.li('R0', TICKS); a.call(G['au_arm'])
        a.label('p_r'); a.unlink(); a.pop(7, 5); a.rts()

    def au_busy(a, G):                                    # -> R0 0 no picture is being taken or written; once it is only being written the box is back (the release darkened the screen)
        a.label('au_busy')
        a.li('P0', ACQ); a.ld32('R0', 'P0', 0); a.li('R1', REC + RSTATE); a.add('R0', 'R0', 'R1'); a.mov('P0', 'R0'); a.li('P1', RSIZE); a.li('R2', NREC); a.li('R3', 0)
        a.label('b_l'); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 2); a.if_cc('b_now'); a.cmp('R0', '==', 3); a.if_cc('b_now'); a.li('R1', 4); a.cmp('R0', '==', 'R1'); a.if_cc('b_n', neg=True); a.li('R3', 1)
        a.label('b_n'); a.add('P0', 'P0', 'P1'); a.add7('R2', -1); a.cmp('R2', '==', 0); a.if_cc('b_l', neg=True)
        a.mov('R0', 'R3'); a.cmp('R0', '==', 0); a.if_cc('b_r')
        a.li('P0', G['au_data']); a.ld32('R1', 'P0', SEEN); a.cmp('R1', '==', 0); a.if_cc('b_r', neg=True); a.st32('P0', SEEN, 'R0'); a.link(0xc); a.call(G['au_box']); a.unlink()
        a.label('b_now'); a.li('R0', 1)
        a.label('b_r'); a.rts()

    def au_rev(a, G):                                     # inside the stock handler of event 5 (a new picture can be shown): no automatic review of these three, its end would close our box
        a.label('au_rev')
        a.li('P2', G['au_data']); a.ld32('R0', 'P2', ST); a.cmp('R0', '==', 0); a.li('P2', 0xe2f84); a.if_far(REV_SITE + 8); a.jump_l(REV_OUT)

    def au_iso(a, G):                                     # capture thread, the exposure begins: R0 ISO index -> [P2 + 0x40] (P2 record); R1, P1 free
        a.label('au_iso')
        a.li('P1', G['au_data']); a.ld32('R1', 'P1', ST); a.cmp('R1', '==', 0); a.if_cc('i_r')
        a.li('R0', ISO400); a.ld32('R1', 'P1', CNT); a.add7('R1', 1); a.st32('P1', CNT, 'R1')
        a.label('i_r'); a.st32('P2', 0x40, 'R0'); a.rts()

    def au_fmt(a, G):                                     # capture thread, a new record: P1 = file format of the profile P2; R0, P0 free
        a.label('au_fmt')
        a.li('P0', G['au_data']); a.ld32('R0', 'P0', ST); a.ld32('P1', 'P2', 0x9c); a.cmp('R0', '==', 0); a.if_cc('m_r'); a.li('P1', DNG)
        a.label('m_r'); a.rts()
    return dict({n: words(n, t[0]) for n, t in T.items()}, t_shot=words('t_shot', T_SHOT), au_data=au_data, au_rd=au_rd, au_chk=au_chk, au_show=au_show, au_box=au_box, au_new=au_new, au_go=au_go, au_end=au_end, au_fire=au_fire, au_arm=au_arm, au_evt=au_evt, au_poll=au_poll, au_busy=au_busy, au_rev=au_rev, au_iso=au_iso, au_fmt=au_fmt)


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read(); img = built_image(m)
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k]); word = lambda x: struct.unpack_from('<I', img, x - BASE)[0]
    asm = lambda lo, f: (lambda a: (f(a), a.assemble(), a.verify())[1])(Asm(lo)); call = lambda x, t: asm(x, lambda a: a.call(t))
    lo, hi = pg.REGION; span = range(lo, hi)
    # ------------------------------------------------ step 14's guide as it is now
    text = lambda x: at(img, x, 90).split(b'\0')[0].decode()
    defs = [x for x in range(lo, hi - 3 * pg.DEF_SIZE) if x % 4 == 0 and [word(x + pg.DEF_SIZE * k) for k in range(3)] == [pg.ID_GUIDE, pg.ID_BUSY, pg.ID_RESULT]]; assert len(defs) == 1; defs = defs[0]
    t_guide, t_busy = word(defs + 0x24), word(defs + pg.DEF_SIZE + 0x24); assert text(t_guide) == menu119.GUIDE_EN and word(defs + pg.DEF_SIZE + 0x10) == pg.BUSY_TICKS
    for old, (new, room) in IN_PLACE.items():
        f = [x for x in span if at(img, x, len(old) + 1) == old.encode() + b'\0']; assert len(f) == 1, (old, f)
        assert not any(at(img, f[0] + len(old), room - len(old))) and len(new) < room, old
        put(m, f[0], at(img, f[0], room), new.encode() + bytes(room - len(new)), f'第 122 步：{old!r} → {new!r}')
    calls = lambda t: [x for x in range(lo, hi - 4, 2) if img[x + 1 - BASE] == 0xe3 and call_target(img, x) == t]
    li = lambda x, r, v: at(img, x, 8) == asm(x, lambda a: (a.lo(r, v & 0xffff), a.hi(r, v >> 16)))
    V = dict(defs=defs, t_busy=t_busy, prev_evt=word(sw96.EVT_WORD))
    cur = [x for x in range(lo, hi - 12, 2) if li(x, 'P2', word(x) >> 16 | word(x + 4) & 0xffff0000) and at(img, x + 8, 4) == asm(x + 8, lambda a: a.st32('P2', 0, 'R0'))]
    assert len({word(x) >> 16 | word(x + 4) & 0xffff0000 for x in cur}) <= 3; cb = [x for x in cur if at(img, x - 4, 4) == asm(x - 4, lambda a: a.ld32('R0', 'FP', -8))]; assert len(cb) == 1; V['curbox'] = word(cb[0]) >> 16 | word(cb[0] + 4) & 0xffff0000
    show = calls(pg.MB_SHOW); busy = [x for x in show if at(img, x - 0xe, 4) == asm(x - 0xe, lambda a: a.ld32('R0', 'FP', -4)) and at(img, x - 0xa, 2) == asm(x - 0xa, lambda a: a.li('R1', pg.ID_BUSY))]; assert len(busy) == 1; busy = busy[0]
    # ------------------------------------------------ the pieces
    P = pieces(V); room = sorted(free(base_mod, 8), key=lambda r: r[1] - r[0]); G = dict.fromkeys(P, 0x100000); size = {}
    for n, f in P.items(): a = Asm(0x100000); f(a, G); size[n] = len(a.assemble())
    for n in sorted(P, key=lambda n: -size[n]):
        i = next((i for i, r in enumerate(room) if r[1] - (r[0] + -r[0] % 4) >= size[n]), None); assert i is not None, f'{n}: {size[n]} bytes, largest free {room[-1]}'
        x, e = room.pop(i); x += -x % 4; G[n] = x; x += size[n] + -size[n] % 4
        if e - x >= 8: room.append((x, e)); room.sort(key=lambda r: r[1] - r[0])
    for n, f in P.items():
        a = Asm(G[n]); f(a, G); code = a.assemble(); a.verify(); x = G[n]; assert len(code) == size[n] and at(stock, x, size[n]) == at(img, x, size[n])
        m['patches'].append({'file': 'BF547', 'addr': hex(x), 'orig': at(stock, x, size[n]).hex(), 'new': code.hex(), 'note': f'第 122 步：{n}（{size[n]} 字节，没人调用的原厂代码，tools/freespace.py）'})
    # ------------------------------------------------ hooks
    put(m, busy, call(busy, pg.MB_SHOW), call(busy, G['au_go']), '第 122 步：选「准备好了」→ 自动拍三张（au_go）')
    # a box opens (stock 0xda80c, 20 bytes): the left button is selected; on the guide the right one
    enter = lambda a: (a.mov('P2', 'R0'), a.link(0), a.li('R0', 0), a.unlink(), a.stb('P2', 0x400, 'R0'), a.li('R0', 0), a.rts()); cc = at(stock, 0x37002, 2); assert cc == bytes.fromhex('0002')          # R0 = CC
    ours = lambda a: (a.mov('P2', 'R0'), a.ld32('R0', 'P2', 0x64), a.li('R1', pg.ID_GUIDE), a.cmp('R0', '==', 'R1'), a.data(cc, text='R0 = CC;'), a.stb('P2', 0x400, 'R0'), a.li('R0', 0), a.rts())
    old, new = asm(ENTER, enter), asm(ENTER, ours); assert at(img, ENTER, 20) == at(stock, ENTER, 20) == old and len(new) == 20, (old.hex(), new.hex())
    m['patches'].append({'file': 'BF547', 'addr': hex(ENTER), 'orig': old.hex(), 'new': new.hex(), 'note': '第 122 步：引导页一打开就选中「准备好了」，其他提示框照旧选中左边的按钮'})
    put(m, sw96.EVT_WORD, struct.pack('<I', V['prev_evt']), struct.pack('<I', G['au_evt']), '第 122 步：主线程消息 0x4e20 先经过 au_evt')
    old = asm(REV_SITE, lambda a: a.hi('P2', 0xe)); assert at(img, REV_SITE, 4) == at(stock, REV_SITE, 4) == old and at(img, REV_SITE + 4, 4) == asm(REV_SITE + 4, lambda a: a.lo('P2', 0x2f84)) and at(img, REV_OUT, 6) == asm(REV_OUT, lambda a: (a.unlink(), a.mov('R0', 'P4')))
    m['patches'].append({'file': 'BF547', 'addr': hex(REV_SITE), 'orig': old.hex(), 'new': asm(REV_SITE, lambda a: a.jump_l(G['au_rev'])).hex(), 'note': '第 122 步：自动拍的三张不自动回放（au_rev）'})
    for x, old, n, note in ((ISO_SITE, lambda a: a.st32('P2', 0x40, 'R0'), 'au_iso', '自动拍的三张用 ISO 400（只改这张照片的记录）'), (FMT_SITE, lambda a: a.ld32('P1', 'P2', 0x9c), 'au_fmt', '自动拍的三张只存 DNG（只改这张照片的记录）')):
        assert at(img, x, 4) == at(stock, x, 4) == asm(x, old), hex(x); m['patches'].append({'file': 'BF547', 'addr': hex(x), 'orig': at(stock, x, 4).hex(), 'new': call(x, G[n]).hex(), 'note': '第 122 步：' + note})
    for i, lang in enumerate(('zh_s', 'zh')):
        for k in GONE: del m['text_add'][lang][k]
        for k, v in TEXTS.items(): assert k not in m['text_add'][lang], k; m['text_add'][lang][k] = v[i]
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); menu119.fonts(m, base_mod, out_mod, (TEXTS,), 't122'); json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(sum(size.values()), 'bytes:', ', '.join(f'{n}@{G[n]:#x}/{size[n]}' for n in P))


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
