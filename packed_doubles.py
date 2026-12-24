"""Two independent IEEE binary64 iterations per baseline SSE2 instruction.

Only reached after the existing whole-span proof for one live buffer. Keep
operand order, one rounding per operation, and source order for a scalar
sum. Use the scalar path for unmasked floating exceptions and odd tails.
"""
from collections import Counter
import struct
from integer_registers import _group_imm, _ins, _reg
from native_x64 import E, NE, FLOAT_OP, s32
from optimizer import writes


class Reject(Exception):
    pass


class Graph:
    def __init__(self, c, p, stmts):
        self.c, self.p = c, p
        self.nodes, self.memo = [], {}
        self.vars, self.latest, self.dirty = {}, {}, {}
        self.changed = {p.offset,p.index}.union(*(writes(s) for s in stmts))
        self.acc = None
        self.arithmetic = False

    def add(self, op, inputs=(), data=None):
        key = op,inputs,data
        if key not in self.memo:
            if len(self.nodes) >= 80:
                raise Reject
            self.memo[key] = len(self.nodes)
            self.nodes.append(key)
        return self.memo[key]

    def displacement(self, x):
        d = self.p.accesses.get(id(x))
        if d not in (0,8) or d+8 > self.p.step:
            raise Reject
        return d

    def expr(self, x):
        a = x.a
        if x.typ != 'd':
            raise Reject
        if x.op == 'float':
            return self.add('const', data=struct.pack('<d',a[0]))
        if x.op == 'var':
            k = a[0]
            if k in self.vars:
                return self.vars[k]
            if k not in self.changed:
                return self.add('capture', data=k)
            raise Reject
        if x.op == 'sys' and a[0] == 16:
            d = self.displacement(x)
            if d not in self.latest:
                self.latest[d] = self.add('load',data=d)
            return self.latest[d]
        if x.op in ('neg','sqrt') or x.op in FLOAT_OP:
            self.arithmetic = True
            # Match the normal native emitter, including its separately
            # disableable exact-scaling rule. Never commute NaN operands.
            if x.op == '/' and self.c.exact_fp_scales and a[1].op == 'float':
                from typed_x64 import exact_scale_reciprocal_bits
                bits = exact_scale_reciprocal_bits(a[1].a[0])
                if bits is not None:
                    left = self.expr(a[0])
                    rhs = self.add('const', data=struct.pack('<Q',bits))
                    return self.add('*',(left,rhs))
            return self.add(x.op,tuple(self.expr(y) for y in a))
        raise Reject

    def plan(self, stmts):
        for s in stmts:
            if s.op == 'decl' or (s.op == 'set' and s.a[0] in self.vars):
                k = s.a[0]
                if self.acc and k == self.acc[0]:
                    raise Reject
                self.vars[k] = self.expr(s.a[-1])
            elif s.op == 'set' and self.acc is None:
                k,x = s.a
                if (x.typ != 'd' or x.op not in ('+','-') or
                        x.a[0].op != 'var' or x.a[0].a[0] != k):
                    raise Reject
                self.acc = (k,self.expr(x.a[1]),x.op)
            elif s.op == 'callstmt':
                x = s.a[0]
                if x.op != 'sys' or x.a[0] != 17:
                    raise Reject
                d = self.displacement(x)
                self.latest[d] = self.dirty[d] = self.expr(x.a[1][2])
            else:
                raise Reject
        if not self.arithmetic or not (self.dirty or self.acc):
            raise Reject


def schedule(g):
    """Dry-run volatile register allocation; reject before emitting any bytes.
    Captured scalars are broadcast just once. Literal RHSs live in an aligned
    pool. XMM6 is the ordered scalar accumulator; XMM7 holds its high lane.
    """
    sinks = [('reduce',g.acc[1],g.acc[2])] if g.acc else []
    sinks += [('store',k,d) for d,k in sorted(g.dirty.items())]
    refs = Counter(k for _,k,_ in sinks)
    for _,args,_ in g.nodes:
        refs.update(args)
    pre,code,regs,free = [],[],{},list(range(6 if g.acc else 7))
    def take():
        if not free:
            raise Reject
        return free.pop()
    persistent = set()
    def drop(k,used=None):
        refs[k] -= 1
        if refs[k] == 0 and k in regs and k not in persistent:
            r = regs.pop(k)
            if r != used:
                free.append(r)
    def material(k):
        if k not in regs:
            op,_,data = g.nodes[k]
            if op != 'const':
                raise Reject
            regs[k] = take()
            code.append(('imm',regs[k],data))
        return regs[k]
    for k,(op,_,data) in enumerate(g.nodes):
        if op == 'capture':
            regs[k] = take()
            persistent.add(k)
            pre.append(('capture',regs[k],data))
    for k,(op,args,data) in enumerate(g.nodes):
        if op in ('capture','const'):
            continue
        if op == 'load':
            regs[k] = take()
            code.append(('load',regs[k],data))
        else:
            a = args[0]
            src = material(a)
            dest = src if a not in persistent and refs[a] == args.count(a) else take()
            if dest != src:
                code.append(('move',dest,src))
            if len(args)==1:
                code.append((op,dest,None))
            else:
                b = args[1]
                kind,_,bits = g.nodes[b]
                code.append(('arith-imm',dest,(op,bits)) if kind=='const' else
                            ('arith-reg',dest,(op,material(b))))
                drop(b,dest)
            drop(a,dest)
            regs[k] = dest
        if not refs[k]:
            free.append(regs.pop(k))
    for op,k,data in sinks:
        code.append((op,material(k),data))
        drop(k)
    return pre,code


def _memory(c, opcode, r, off, disp, prefix=0x66):
    # All memory addresses are R11 + the guarded byte cursor + displacement.
    c.m.raw(bytes((prefix,0x41 | (2 if off>=8 else 0),0x0f,opcode,
                   (0x44 if disp else 4)|(r<<3),3|((off&7)<<3))))
    if disp:
        c.m.raw(bytes((disp,)))


def _body(c, p, code, off):
    for op,r,x in code:
        if op in ('load','store'):
            if p.step==8:
                _memory(c,0x10 if op=='load' else 0x11,r,off,0)  # movupd
            else:  # 2 interleaved fields; both addresses are inside this pair
                _memory(c,0x10 if op=='load' else 0x13,r,off,x,0xf2 if op=='load' else 0x66)  # movsd load clears high lane
                _memory(c,0x16 if op=='load' else 0x17,r,off,x+16)
        elif op=='capture':
            c.fget(x,r)
            c.sse('66',0x14,r,r)  # unpcklpd: broadcast one scalar
        elif op=='imm':
            c.frip('66',0x28,r,x*2)
        elif op=='move':
            c.sse('66',0x28,r,x)
        elif op=='arith-imm':
            typ,bits=x
            c.frip('66',int(FLOAT_OP[typ],16),r,bits*2)
        elif op=='arith-reg':
            typ,src=x
            c.sse('66',int(FLOAT_OP[typ],16),r,src)
        elif op=='neg':
            c.frip('66',0x57,r,struct.pack('<QQ',1<<63,1<<63))
        elif op=='sqrt':
            c.sse('66',0x51,r,r)
        elif op=='reduce':
            # Do not horizontally sum or create independent partial sums.
            # Scalar order is (previous +/- low) +/- high, even for NaNs.
            c.sse('f2',int(FLOAT_OP[x],16),6,r)
            c.sse('66',0x28,7,r)
            c.sse('66',0x15,7,7)
            c.sse('f2',int(FLOAT_OP[x],16),6,7)


def emit(c,p,stmts):
    if (not c.packed_doubles or p.step not in (8,16) or c.target!='linux-x64'
            or c.freestanding or c.runtime_ops & {21,22,23}):
        return False
    try:
        g=Graph(c,p,stmts)
        g.plan(stmts)
        pre,code=schedule(g)
    except Reject:
        return False
    off=c.registers[p.offset];m=c.m
    scalar,bulk,tail,done=(m.new() for _ in range(4))
    # Exactly two full records are needed. Do not speculatively touch a tail.
    c.move_reg(10,8);_ins(c,(0x2b,),8,_reg(off))
    _group_imm(c,4,8,-2*p.step);m.branch(E,scalar)
    _ins(c,(0x03,),8,_reg(off))
    # Niral exposes no FP control instructions. Still preserve synchronous
    # faults if an embedding process unmasked a floating-point exception:
    # use the scalar loop in that mode, before emitting any FP operations.
    temp=c.allocate();disp=-8*(temp+1)
    m.code('0f ae 9d');m.raw(s32(disp))  # stmxcsr [rbp+disp32]
    m.code('8b 85');m.raw(s32(disp))
    m.code('25 80 1f 00 00 3d 80 1f 00 00');m.branch(NE,scalar);c.free()
    _body(c,p,pre,off)
    if g.acc:
        c.fget(g.acc[0],6)
    m.label(bulk);_body(c,p,code,off)
    _group_imm(c,0,off,2*p.step);_ins(c,(0x3b,),off,_reg(8));m.branch(NE,bulk)
    if g.acc:
        c.fput(g.acc[0],6)
    m.label(scalar);_ins(c,(0x3b,),off,_reg(10));m.branch(E,done)
    m.label(tail);c.statements(stmts)
    _group_imm(c,0,off,p.step);_ins(c,(0x3b,),off,_reg(10));m.branch(NE,tail)
    m.label(done)
    c.hit('packed_f64_record_loops')
    if g.acc:c.hit('packed_f64_ordered_folds')
    return True
