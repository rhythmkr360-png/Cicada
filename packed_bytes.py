"""Independent SSE2 lanes for range-proved arithmetic on byte records.

The existing whole-span guard and checked slow path are prerequisites. The
planner accepts only lane-local, nontrapping integer arithmetic. An optional
wrapping sum is combined after the vector loop. No CPU feature above the
x86-64 baseline is required.
"""
from collections import Counter
from dataclasses import dataclass
import struct

from integer_registers import _group_imm, _ins, _reg
from native_x64 import E, NE


class Reject(Exception):
    """Nothing has been emitted; use the existing scalar compiler."""


@dataclass(frozen=True)
class Value:
    op: str
    ins: tuple
    imm: int
    lo: int
    hi: int


class Graph:
    """Small value graph for one scalar record (not a new source language)."""
    def __init__(self, p):
        self.p = p
        self.nodes = []
        self.memo = {}
        self.vars = {}
        self.members = {}  # stores are visible to later reads of that member
        self.raw = self.add('input', (), p.step, 0, (1 << (8*p.step))-1)
        self.acc = None

    def add(self, op, ins, imm, lo, hi):
        if lo < 0 or hi > 0xffffffff:
            raise Reject
        if lo == hi and op != 'int':
            return self.constant(lo)
        node = Value(op, ins, imm, lo, hi)
        if node not in self.memo:
            if len(self.nodes) >= 96:
                raise Reject
            self.memo[node] = len(self.nodes)
            self.nodes.append(node)
        return self.memo[node]

    def constant(self, v):
        return self.add('int', (), v, v, v)

    def mask(self, a, bits):
        if self.nodes[a].hi <= bits and bits & (bits+1) == 0:
            return a
        return self.add('and', (a,self.constant(bits)), 0, 0, bits)

    def member(self, disp):
        if disp in self.members:
            return self.members[disp]
        a = self.raw
        if disp:
            a = self.add('shr', (a,), 8*disp, 0, self.nodes[a].hi >> (8*disp))
        return self.mask(a, 255)

    def expr(self, x):
        op, args = x.op, x.a
        if op == 'int':
            return self.constant(args[0])
        if op == 'var' and args[0] in self.vars:
            return self.vars[args[0]]
        if op == 'sys' and args[0] == 2 and id(x) in self.p.accesses:
            return self.member(self.p.accesses[id(x)])
        if op == 'cast' and x.typ == 'i' and args[1].typ == 'b':
            return self.expr(args[1])
        if op not in ('+', '-', '*', '/', '%', '==', '!=', '<', '>'):
            raise Reject
        a, b = (self.expr(s) for s in args)
        u, v = self.nodes[a], self.nodes[b]
        if op == '+':
            return self.add('add', (a,b), 0, u.lo+v.lo, u.hi+v.hi)
        if op == '-':
            return self.add('sub', (a,b), 0, u.lo-v.hi, u.hi-v.lo)
        if op == '*':
            # PMULLW acts as four dword products because each high word
            # is zero and each entire product fits in its low word.
            if u.hi*v.hi > 65535:
                raise Reject
            return self.add('mul16', (a,b), 0, u.lo*v.lo, u.hi*v.hi)
        if op in ('/', '%') and v.op == 'int' and v.imm and not v.imm & (v.imm-1):
            if op == '%':
                return self.mask(a, v.imm-1)
            k = v.imm.bit_length()-1
            return self.add('shr', (a,), k, u.lo >> k, u.hi >> k)
        if op in ('==', '!=', '<', '>'):
            if op in ('<', '>') and max(u.hi,v.hi) >= 1 << 31:
                raise Reject  # PCMPGTD uses signed ordering
            return self.add({'==':'eq','!=':'ne','<':'gt','>':'gt'}[op],
                            (b,a) if op == '<' else (a,b), 0, 0, 1)
        raise Reject

    def analyze(self, prefix):
        for s in prefix:
            if s.op == 'decl' and s.a[-1].typ == 'i':
                slot = s.a[0]
                if self.acc and slot == self.acc[0]:
                    raise Reject
                self.vars[slot] = self.expr(s.a[-1])
            elif s.op == 'callstmt':
                x = s.a[0]
                if x.op != 'sys' or x.a[0] != 3 or id(x) not in self.p.accesses:
                    raise Reject
                v = self.expr(x.a[1][2])
                if self.nodes[v].hi > 255:
                    raise Reject  # never truncate a checked byte store
                self.members[self.p.accesses[id(x)]] = v
            elif s.op == 'set' and self.acc is None:
                slot, x = s.a
                if (slot in (self.p.handle,self.p.index,self.p.offset)
                        or slot in self.vars or x.typ != 'i' or x.op not in ('+', '-')):
                    raise Reject
                old, term = x.a
                if x.op == '+' and not (old.op == 'var' and old.a[0] == slot):
                    old, term = term, old
                if old.op != 'var' or old.a[0] != slot:
                    raise Reject
                v = self.expr(term)
                if self.nodes[v].hi > 255:
                    raise Reject
                self.acc = (slot,v,x.op)
            else:
                raise Reject
        if not self.members and self.acc is None:
            raise Reject
        # Reconstruct the record, retaining all unwritten bytes. No other
        # handle, call, branch, offset escape, or cross-record read is allowed.
        packed = None
        if self.members:
            mask = self.nodes[self.raw].hi
            for disp in self.members:
                mask &= ~(255 << (8*disp))
            if mask:
                packed = self.mask(self.raw, mask)
            for disp, v in sorted(self.members.items()):
                if disp:
                    v = self.add('shl', (v,), 8*disp, 0, self.nodes[v].hi << (8*disp))
                packed = v if packed is None else self.add('or', (packed,v), 0, 0, self.nodes[self.raw].hi)
        return packed


# Opcode indexed by lane width, with SSE2's packed boolean masks converted
# back to actual 0/1 integers before subsequent arithmetic or reduction.
OPCODES = {
    1:{'add':0xfc,'sub':0xf8,'and':0xdb,'or':0xeb,'eq':0x74,'ne':0x74,'gt':0x64},
    2:{'add':0xfd,'sub':0xf9,'mul16':0xd5,'and':0xdb,'or':0xeb,'eq':0x75,'ne':0x75,'gt':0x65},
    4:{'add':0xfe,'sub':0xfa,'mul16':0xd5,'and':0xdb,'or':0xeb,'eq':0x76,'ne':0x76,'gt':0x66},
}
COMMUTE = {'add','mul16','and','or','eq','ne'}


def schedule(g, sinks):
    """A dry run allocates XMM0..5. Reject pressure instead of spilling.
    XMM6 accumulates two independent wrapping qword sums, XMM7 is zero.
    No machine code or constant-pool entries exist until planning succeeds.
    """
    reach = set()
    def mark(k):
        if k not in reach:
            reach.add(k)
            for a in g.nodes[k].ins:
                mark(a)
    for _, v in sinks:
        mark(v)
    # Choose the narrowest legal lane for the WHOLE graph, not just the
    # stored result. Byte shifting/multiplication are not SSE2 operations;
    # the signed comparison needs an extra sign bit for unsigned operands.
    def fits(k,w):
        n=g.nodes[k]
        return (g.p.step <= w and n.hi < 1 << (8*w)
                and (w != 1 or n.op not in ('mul16','shl','shr'))
                and (n.op != 'gt' or all(g.nodes[j].hi < 1 << (8*w-1) for j in n.ins)))
    width = next(w for w in (1,2,4) if all(fits(k,w) for k in reach))
    refs = Counter(v for _,v in sinks)
    for k in reach:
        refs.update(g.nodes[k].ins)
    reg, free, code = {}, list(range(6)), []
    def take():
        if not free:
            raise Reject
        return free.pop()
    def drop(k, except_reg=None):
        refs[k] -= 1
        if refs[k] == 0 and k in reg:
            r = reg.pop(k)
            if r != except_reg:
                free.append(r)
    def concrete(k):
        if k not in reg:
            if g.nodes[k].op != 'int':
                raise Reject
            reg[k] = take()
            code.append(('imm',reg[k],g.nodes[k].imm))
        return reg[k]
    # Nodes appear in dependency order. Constant second operands read from
    # a deduplicated 16-byte-aligned pool, avoiding a register allocation.
    for k, n in enumerate(g.nodes):
        if k not in reach or n.op == 'int':
            continue
        if n.op == 'input':
            reg[k] = take()
            code.append(('input',reg[k],g.p.step))
            continue
        a, *other = n.ins
        b = other[0] if other else None
        if b is not None and n.op in COMMUTE and (g.nodes[a].op == 'int'
                or refs[a] > 1 and refs[b] == 1 and g.nodes[b].op != 'int'):
            a,b = b,a
        ra = concrete(a)
        dst = ra if refs[a] == 1 or (a == b and refs[a] == 2) else take()
        if dst != ra:
            code.append(('mov',dst,ra))
        if b is None:
            code.append((n.op,dst,n.imm))
        else:
            val = g.nodes[b]
            code.append(('opimm',dst,(n.op,val.imm)) if val.op == 'int' else ('op',dst,(n.op,concrete(b))))
            drop(b,dst)
        drop(a,dst)
        reg[k] = dst
    for op,v in sinks:
        r = concrete(v)
        # Both sinks may share a result. Destructive packing/reducing must
        # not corrupt the value for a later sink.
        if refs[v] > 1:
            tmp = take();code.append(('mov',tmp,r))
            code.append((op,tmp,g.p.step));free.append(tmp)
        else:
            code.append((op,r,g.p.step))
        drop(v)
    return width,code


def _mem(c, prefix, opcode, reg, offset):
    # Only [r11 + offset]. MOVD/MOVQ/MOVDQU tolerate unaligned addresses.
    c.m.code(prefix)
    c.m.raw(bytes((0x41 | (2 if offset >= 8 else 0), 0x0f, opcode,
                   4 | reg << 3, 3 | (offset & 7) << 3)))


def _shift(c, reg, direction, bits, width):
    c.m.raw(bytes((0x66,0x0f,0x71 if width==2 else 0x72,
                   (0xf0 if direction=='shl' else 0xd0)|reg,bits)))


def _imm(v, width):
    return v.to_bytes(width,'little')*(16//width)


def _body(c, code, off, width):
    for op, r, val in code:
        if op == 'input':
            if val == width:
                _mem(c,'f3',0x6f,r,off)             # movdqu: 16 bytes
            elif val == 1 and width == 4:
                _mem(c,'66',0x6e,r,off)             # movd: 4 bytes
                c.sse('66',0x60,r,7);c.sse('66',0x61,r,7)
            else:
                _mem(c,'f3',0x7e,r,off)             # movq: 8 bytes
                c.sse('66',0x60 if val==1 else 0x61,r,7)
        elif op == 'store':
            if val == width:
                _mem(c,'f3',0x7f,r,off)
            elif val == 1:
                if width == 4:
                    c.sse('66',0x6b,r,r)
                c.sse('66',0x67,r,r)                 # words in [0,255]
                _mem(c,'66',0x7e if width==4 else 0xd6,r,off)
            else:
                # PACKSSDW is signed: bias unsigned words into its domain.
                c.frip('66',0xfa,r,_imm(32768,4));c.sse('66',0x6b,r,r)
                c.frip('66',0xef,r,_imm(32768,2))
                _mem(c,'66',0xd6,r,off)
        elif op == 'reduce':
            c.sse('66',0xf6,r,7)                    # psadbw: 2 qword sums
            c.sse('66',0xd4,6,r)                    # paddq
        elif op == 'imm':
            c.frip('66',0x6f,r,_imm(val,width))
        elif op == 'mov':
            c.sse('66',0x6f,r,val)
        elif op in ('shl','shr'):
            _shift(c,r,op,val,width)
        else:
            kind, src = val; opcode = OPCODES[width][kind]
            if op == 'opimm':
                c.frip('66',opcode,r,_imm(src,width))
            else:
                c.sse('66',opcode,r,src)
            if kind in ('eq','ne','gt'):
                if width == 1:
                    c.frip('66',0xdf if kind=='ne' else 0xdb,r,_imm(1,width))
                else:
                    _shift(c,r,'shr',8*width-1,width)
                    if kind == 'ne':
                        c.frip('66',0xef,r,_imm(1,width))


def emit(c, p, prefix):
    if (not c.packed_bytes or c.target != 'linux-x64' or c.freestanding or
            p.step not in (1,2,4) or c.runtime_ops & {21,22,23}):
        return False
    try:
        g = Graph(p)
        packed = g.analyze(prefix)
        sinks = ([('reduce',g.acc[1])] if g.acc else []) + ([('store',packed)] if packed is not None else [])
        width,code = schedule(g,sinks)
    except Reject:
        return False
    off = c.registers[p.offset];m = c.m
    scalar,bulk,tail,done = (m.new() for _ in range(4))
    # The caller already proved [off,r10) is a valid whole-record span.
    # Work only on complete groups, never overread a tail.
    lanes = 16//width
    c.move_reg(10,8);_ins(c,(0x2b,),8,_reg(off))
    _group_imm(c,4,8,-lanes*p.step);m.branch(E,scalar)
    _ins(c,(0x03,),8,_reg(off))
    c.sse('66',0xef,7,7)
    if g.acc:
        c.sse('66',0xef,6,6)
    m.label(bulk);_body(c,code,off,width)
    _group_imm(c,0,off,lanes*p.step);_ins(c,(0x3b,),off,_reg(8));m.branch(NE,bulk)
    if g.acc:
        slot,_,op=g.acc
        c.sse('66',0x6f,0,6);m.code('66 0f 73 d8 08')  # psrldq xmm0,8
        c.sse('66',0xd4,6,0);c.fbits(6,0)
        c.gload(slot,1);_ins(c,(0x03 if op=='+' else 0x2b,),1,_reg(0));c.gsave(slot,1)
    m.label(scalar);_ins(c,(0x3b,),off,_reg(10));m.branch(E,done)
    m.label(tail);c.statements(prefix)
    _group_imm(c,0,off,p.step);_ins(c,(0x3b,),off,_reg(10));m.branch(NE,tail)
    m.label(done);c.hit('packed_byte_record_loops');c.hit(f'packed_record_lanes_{lanes}')
    return True
