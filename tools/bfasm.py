#!/usr/bin/env python3
"""Tiny Blackfin assembler for BF547 patches (no Blackfin `as` is available on this machine).

Only the instruction forms the patches need. Each emitter also records the text objdump should
print for it, and `Asm.verify()` disassembles the result with Homebrew objdump (-m bfin) and checks
every instruction, so an encoding mistake can't slip through silently.

    a = Asm(org=0xe3000)
    a.label('f'); a.link(0x20); a.ld32('R0', 'P2', 8); a.call(0x88a58); a.unlink(); a.rts()
    code = a.assemble(); a.verify()
"""
import os
import re
import subprocess
import tempfile

OBJDUMP = os.environ.get('OBJDUMP', '/opt/homebrew/opt/binutils/bin/objdump')

def regnum(r):
    if r in ('SP', 'FP'):
        return 1, {'SP': 6, 'FP': 7}[r]
    return {'R': 0, 'P': 1}[r[0]], int(r[1:])


def s16(v):
    return v & 0xffff


class Asm:
    def __init__(self, org):
        self.org = org
        self.items = []          # (kind, payload)
        self.labels = {}

    # ------------------------------------------------------------------ plumbing
    def _emit(self, size, fn, text):
        self.items.append(('ins', (size, fn, text)))

    def label(self, name):
        self.items.append(('label', name))

    def data(self, bs, size=None, text='.data'):
        """raw bytes; or a function returning `size` bytes, called at assembly (may use labels)"""
        if callable(bs):
            self.items.append(('data', (bs, size)))
        else:
            self.items.append(('data', (bytes(bs), len(bs))))

    def align(self, n=4):
        self.items.append(('align', n))

    def _layout(self):
        pc = self.org
        out = []
        for kind, p in self.items:
            if kind == 'label':
                self.labels[p] = pc
            elif kind == 'align':
                pad = (-pc) % p
                if pad:
                    out.append(('pad', pc, pad)); pc += pad
            elif kind == 'data':
                out.append(('data', pc, p)); pc += p[1]
            else:
                out.append(('ins', pc, p)); pc += p[0]
        return out

    def addr(self, t):
        return self.labels[t] if isinstance(t, str) else t

    def assemble(self):
        self._layout()                 # first pass: labels
        lay = self._layout()
        code = bytearray()
        self.listing = []
        for kind, pc, p in lay:
            if kind == 'pad':
                code += b'\0' * p          # 0x0000 = NOP
            elif kind == 'data':
                b = p[0]() if callable(p[0]) else p[0]
                assert len(b) == p[1], ('data size', len(b), p[1])
                code += b
            else:
                size, fn, text = p
                words = fn(pc)
                b = b''.join(w.to_bytes(2, 'little') for w in words)
                assert len(b) == size, (text, len(b), size)
                code += b
                t = text(pc) if callable(text) else text
                self.listing.append((pc, b, t))
        self.code = bytes(code)
        return self.code

    def verify(self):
        with tempfile.NamedTemporaryFile(suffix='.bin') as f:
            f.write(self.code); f.flush()
            out = subprocess.run([OBJDUMP, '-D', '-b', 'binary', '-m', 'bfin', f'--adjust-vma={self.org:#x}', f.name],
                                 capture_output=True, text=True, check=True).stdout
        got = {}
        for line in out.splitlines():
            m = re.match(r'^\s*([0-9a-f]+):\t((?:[0-9a-f]{2} )+)\s*\t(.*?)(\t.*)?$', line)
            if m:
                got[int(m.group(1), 16)] = m.group(3).strip()
        bad = []
        for pc, b, t in self.listing:
            g = got.get(pc, '<none>')
            if g == '<none>' and b == b'\0\0' and t == 'NOP;' and pc + 2 == self.org + len(self.code):
                continue                   # objdump prints nothing for a trailing zero word
            if norm(g) != norm(t):
                bad.append(f'{pc:#x} {b.hex()}: want "{t}" got "{g}"')
        if bad:
            raise SystemExit('bfasm verify failed:\n' + '\n'.join(bad))
        return len(self.listing)

    # ------------------------------------------------------------------ control flow
    def nop(self):  self._emit(2, lambda pc: [0x0000], 'NOP;')
    def flush(self, p):
        """write the 32-byte data cache line at [p] back to memory"""
        g, n = regnum(p); assert g == 1
        self._emit(2, lambda pc: [0x0250 | n], f'FLUSH[{p}];')

    def ssync(self):
        self._emit(2, lambda pc: [0x0024], 'SSYNC;')

    def rts(self):  self._emit(2, lambda pc: [0x0010], 'RTS;')

    def link(self, n):
        assert n % 4 == 0 and 0 <= n < 0x40000
        self._emit(4, lambda pc: [0xe800, n >> 2], f'LINK {n:#x};')

    def unlink(self):
        self._emit(4, lambda pc: [0xe801, 0x0000], 'UNLINK;')

    def push(self, dr=None, pr=None):
        self._emit(2, lambda pc: [0x0440 | (0x100 if dr is not None else 0) | (0x80 if pr is not None else 0)
                                  | ((dr or 0) << 3) | (pr or 0)], 'PUSHM')
        self.items[-1] = ('ins', (2, self.items[-1][1][1], self._pm_text(dr, pr, True)))

    def pop(self, dr=None, pr=None):
        self._emit(2, lambda pc: [0x0400 | (0x100 if dr is not None else 0) | (0x80 if pr is not None else 0)
                                  | ((dr or 0) << 3) | (pr or 0)], 'POPM')
        self.items[-1] = ('ins', (2, self.items[-1][1][1], self._pm_text(dr, pr, False)))

    @staticmethod
    def _pm_text(dr, pr, push):
        regs = ', '.join(x for x in (f'R7:{dr}' if dr is not None else '', f'P5:{pr}' if pr is not None else '') if x)
        return f'[--SP] = ({regs});' if push else f'({regs}) = [SP++];'

    def _pcrel24(self, t, call):
        def enc(pc):
            off = (self.addr(t) - pc) >> 1
            assert -(1 << 23) <= off < (1 << 23)
            off &= 0xffffff
            return [(0xe300 if call else 0xe200) | (off >> 16), off & 0xffff]
        return enc

    def call(self, t):
        self._emit(4, self._pcrel24(t, True), lambda pc: f'CALL {self.addr(t):#x};')

    def jump_l(self, t):
        self._emit(4, self._pcrel24(t, False), lambda pc: f'JUMP.L {self.addr(t):#x};')

    def jump_s(self, t):
        def enc(pc):
            off = (self.addr(t) - pc) >> 1
            assert -2048 <= off < 2048, 'JUMP.S out of range'
            return [0x2000 | (off & 0xfff)]
        self._emit(2, enc, lambda pc: f'JUMP.S {self.addr(t):#x};')

    def if_cc(self, t, neg=False):
        def enc(pc):
            off = (self.addr(t) - pc) >> 1
            assert -512 <= off < 512, f'IF CC JUMP out of range to {t} ({off*2} bytes)'
            return [(0x1000 if neg else 0x1800) | (off & 0x3ff)]
        self._emit(2, enc, lambda pc: f'IF {"!" if neg else ""}CC JUMP {self.addr(t):#x};')

    def if_far(self, t, neg=False):
        """IF [!]CC JUMP far: inverted short branch over a JUMP.L (6 bytes)"""
        self._n = getattr(self, '_n', 0) + 1
        skip = f'__far{self._n}'
        self.if_cc(skip, neg=not neg)
        self.jump_l(t)
        self.label(skip)

    def call_p(self, p):
        g, n = regnum(p); assert g == 1
        self._emit(2, lambda pc: [0x0060 | n], f'CALL ({p});')

    # ------------------------------------------------------------------ moves / constants
    def mov(self, d, s):
        gd, nd = regnum(d); gs, ns = regnum(s)
        self._emit(2, lambda pc: [0x3000 | gd << 9 | gs << 6 | nd << 3 | ns], f'{d} = {s};')

    def movcc(self, d, s, neg=False):
        """IF [!]CC d = s"""
        gd, nd = regnum(d); gs, ns = regnum(s)
        self._emit(2, lambda pc: [(0x0600 if neg else 0x0700) | gd << 7 | gs << 6 | nd << 3 | ns],
                   f'IF {"!" if neg else ""}CC {d} = {s};')

    def li7(self, d, v):
        """d = signed 7-bit immediate"""
        g, n = regnum(d); assert -64 <= v < 64
        self._emit(2, lambda pc: [(0x6800 if g else 0x6000) | (v & 0x7f) << 3 | n], f'{d} = {hexs(v)} (X);')

    def add7(self, d, v):
        g, n = regnum(d); assert -64 <= v < 64
        self._emit(2, lambda pc: [(0x6c00 if g else 0x6400) | (v & 0x7f) << 3 | n], f'{d} += {hexs(v)};')

    def lo(self, d, v):
        g, n = regnum(d)
        self._emit(4, lambda pc: [0xe100 | g << 3 | n, v & 0xffff], f'{d}.L = {v & 0xffff:#x};')

    def hi(self, d, v):
        g, n = regnum(d)
        self._emit(4, lambda pc: [0xe140 | g << 3 | n, v & 0xffff], f'{d}.H = {v & 0xffff:#x};')

    def la(self, d, label):
        """d = address of label (always .L + .H, resolved at assembly)"""
        g, n = regnum(d)
        self._emit(4, lambda pc: [0xe100 | g << 3 | n, self.labels[label] & 0xffff],
                   lambda pc: f'{d}.L = {self.labels[label] & 0xffff:#x};')
        self._emit(4, lambda pc: [0xe140 | g << 3 | n, self.labels[label] >> 16],
                   lambda pc: f'{d}.H = {self.labels[label] >> 16:#x};')

    def li(self, d, v):
        """any 32-bit constant: one instruction if it fits, else .L + .H"""
        v &= 0xffffffff
        sv = v - (1 << 32) if v & 0x80000000 else v
        if -64 <= sv < 64:
            self.li7(d, sv)
        else:
            self.lo(d, v); self.hi(d, v >> 16)

    # ------------------------------------------------------------------ memory
    def _ldst32(self, op_w, sz_z, reg, ptr, off, scale):
        g, n = regnum(reg); gp, npr = regnum(ptr); assert gp == 1
        assert off % scale == 0
        o = off // scale; assert -32768 <= o < 32768
        return lambda pc: [0xe400 | op_w << 9 | sz_z | npr << 3 | n, o & 0xffff]

    def ld32(self, d, p, off=0):
        """d = [p + off]   (R or P destination)"""
        g, _ = regnum(d)
        self._emit(4, self._ldst32(0, 0x100 if g else 0, d, p, off, 4), f'{d} = [{p} + {hexs(off)}];')

    def st32(self, p, off, s):
        g, _ = regnum(s)
        self._emit(4, self._ldst32(1, 0x100 if g else 0, s, p, off, 4), f'[{p} + {hexs(off)}] = {s};')

    def ldw(self, d, p, off=0, signed=False):
        self._emit(4, self._ldst32(0, 0x40 | (0x100 if signed else 0), d, p, off, 2),
                   f'{d} = W[{p} + {hexs(off)}] ({"X" if signed else "Z"});')

    def ldb(self, d, p, off=0, signed=False):
        self._emit(4, self._ldst32(0, 0x80 | (0x100 if signed else 0), d, p, off, 1),
                   f'{d} = B[{p} + {hexs(off)}] ({"X" if signed else "Z"});')

    def stw(self, p, off, s):
        self._emit(4, self._ldst32(1, 0x40, s, p, off, 2), f'W[{p} + {hexs(off)}] = {s};')

    def stb(self, p, off, s):
        self._emit(4, self._ldst32(1, 0x80, s, p, off, 1), f'B[{p} + {hexs(off)}] = {s};')

    # ------------------------------------------------------------------ arithmetic
    def _comp3(self, opc, d, a, b, sym):
        gd, nd = regnum(d); ga, na = regnum(a); gb, nb = regnum(b)
        if gd == 0:
            assert ga == gb == 0
            self._emit(2, lambda pc: [0x5000 | opc << 9 | nd << 6 | nb << 3 | na], f'{d} = {a} {sym} {b};')
        else:
            assert opc == 0 and ga == gb == 1
            self._emit(2, lambda pc: [0x5a00 | nd << 6 | nb << 3 | na], f'{d} = {a} + {b};')

    def add(self, d, a, b): self._comp3(0, d, a, b, '+')
    def sub(self, d, a, b): self._comp3(1, d, a, b, '-')
    def and_(self, d, a, b): self._comp3(2, d, a, b, '&')
    def or_(self, d, a, b): self._comp3(3, d, a, b, '|')

    def mul(self, d, s):
        _, nd = regnum(d); _, ns = regnum(s)
        self._emit(2, lambda pc: [0x40c0 | ns << 3 | nd], f'{d} *= {s};')

    def shl(self, d, n):
        _, nd = regnum(d); assert 0 <= n < 32
        self._emit(2, lambda pc: [0x4f00 | n << 3 | nd], f'{d} <<= {n:#x};')

    def lsr(self, d, n):
        _, nd = regnum(d); assert 0 <= n < 32
        self._emit(2, lambda pc: [0x4e00 | n << 3 | nd], f'{d} >>= {n:#x};')

    def asr(self, d, n):
        """d >>>= n (arithmetic)"""
        _, nd = regnum(d); assert 0 <= n < 32
        self._emit(2, lambda pc: [0x4d00 | n << 3 | nd], f'{d} >>>= {n:#x};')

    def lsr_r(self, d, s):
        """d >>= s (logical, register count)"""
        _, nd = regnum(d); _, ns = regnum(s)
        self._emit(2, lambda pc: [0x4040 | ns << 3 | nd], f'{d} >>= {s};')

    def btst(self, d, n):
        """CC = BITTST (d, n)"""
        _, nd = regnum(d)
        self._emit(2, lambda pc: [0x4900 | n << 3 | nd], f'CC = BITTST ({d}, 0x{n:x});')

    def mov_cc(self, d):
        """d = CC (0 / 1)"""
        _, nd = regnum(d); self._emit(2, lambda pc: [0x0200 | nd], f'{d} = CC;')

    def cc_mov(self, s):
        """CC = s (not 0)"""
        _, ns = regnum(s); self._emit(2, lambda pc: [0x0208 | ns], f'CC = {s};')

    # ------------------------------------------------------------------ compares
    _CMP = {'==': 0, '<': 1, '<=': 2, '<u': 3, '<=u': 4}

    def cmp(self, a, op, b):
        """CC = a op b ; b is a register name or a 3-bit signed immediate"""
        g, na = regnum(a); opc = self._CMP[op]
        sym = op.rstrip('u') + (' ' if True else '')
        suffix = ' (IU)' if op.endswith('u') else ''
        if isinstance(b, int):
            assert -4 <= b < 4 if opc < 3 else 0 <= b < 8
            self._emit(2, lambda pc: [0x0c00 | opc << 7 | g << 6 | (b & 7) << 3 | na],
                       f'CC = {a} {op.rstrip("u")} {hexs(b)}{suffix};')
        else:
            _, nb = regnum(b)
            self._emit(2, lambda pc: [0x0800 | opc << 7 | g << 6 | nb << 3 | na], f'CC = {a} {op.rstrip("u")} {b}{suffix};')


def hexs(v):
    return f'-{-v:#x}' if v < 0 else f'{v:#x}'


def norm(t):
    t = t.replace('0x0x', '0x').rstrip(';').strip()
    t = re.sub(r'\s+', ' ', t)
    t = re.sub(r'\+ -', '- ', t)            # "[P1 + -0x40]" vs "[P1 -0x40]"
    t = re.sub(r'\[(\w+) -\s*', r'[\1 - ', t)
    t = re.sub(r'\[(\w+) \+ 0x0\]', r'[\1]', t)
    t = re.sub(r'\b0x0*([0-9a-f]+)', lambda m: '0x' + m.group(1), t)
    return t.lower()


if __name__ == '__main__':
    a = Asm(org=0xe3000)
    a.label('f')
    a.push(4, 3); a.link(0x2c); a.li('R0', 9); a.li('R1', -0x40); a.li('R2', 0x12345678); a.li('P2', 0x25676c)
    a.lo('R1', 0x1fc8); a.hi('R1', 0xffc0); a.mov('P2', 'R0'); a.mov('R0', 'P2'); a.mov('R0', 'FP')
    a.ld32('R0', 'FP', 0x24); a.st32('FP', 0x24, 'R0'); a.ld32('R2', 'P3', 0x93f0); a.ld32('P2', 'P1', 8)
    a.st32('P1', 0xb8, 'P2'); a.ld32('R0', 'FP', -4); a.ldw('R0', 'P1', -0x40, signed=True); a.ldb('R1', 'P2', 3)
    a.stb('P2', 1, 'R0'); a.stw('P2', 2, 'R1'); a.ldw('R3', 'P1', 6); a.add('R0', 'R1', 'R0'); a.sub('R3', 'R4', 'R5'); a.add('P2', 'P1', 'P2'); a.add7('R0', -4)
    a.add7('P2', 8); a.mul('R0', 'R1'); a.shl('R0', 2); a.lsr('R1', 0x14); a.and_('R0', 'R0', 'R1')
    a.cmp('R2', '<', 0); a.cmp('R0', '==', 'R1'); a.cmp('R1', '<=u', 'R2'); a.btst('R0', 3); a.lsr_r('R6', 'R5'); a.asr('R3', 1); a.asr('R0', 0xe); a.la('P4', 'f'); a.cmp('R1', '<', 'R0')
    a.if_cc('f'); a.if_cc('f', neg=True); a.jump_s('f'); a.call(0x88a58); a.jump_l(0x57618); a.call_p('P2')
    a.unlink(); a.pop(4, 3); a.rts()
    a.assemble()
    print('verified', a.verify(), 'instructions')
