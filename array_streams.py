"""Strict SSE2 over checked, contiguous binary64 streams on Linux x86-64.

An ordinary loop with one destination and up to three inputs may be versioned.
Allow identical lanes in-place; dynamically overlapping and shifted reads keep
the original loop. No reassociation, contraction or source-visible raw pointers.
"""
import struct
from buffer_ranges import _bump,_pure_limit,_Probe
from buffer_runtime import MAX_BUFFER
from native_x64 import A,AE,B,BE,E,L,NE,s32
from integer_registers import _group_imm
from ordered_dots import _delta
from packed_doubles import Graph,Reject,schedule,_body
from optimizer import reads,walk
from row_tiles import mem


class Streams(Graph):
    def __init__(self,c,changed):
        self.c,self.changed=c,changed
        self.nodes,self.memo,self.vars=[],{},{}
        self.latest,self.dirty={},{}
        self.acc,self.arithmetic=None,False
        self.members={}
    def displacement(self,x):return self.members[id(x)]


def key(x):
    """Offsets have already passed the pure integer affine check."""
    if x.op in ('int','var'):return (x.op,x.a[0])
    return (x.op,tuple(key(a) for a in x.a))


def plan(c,cond,body):
    if cond.op!='<' or cond.a[0].op!='var' or cond.a[0].typ!='i' or not _pure_limit(cond.a[1]):return
    i=cond.a[0].a[0];limit=cond.a[1];stmts=body.a[0]
    if len(stmts) not in (2,3) or stmts[0].op!='callstmt':return
    store=stmts[0].a[0]
    if store.op!='sys' or store.a[0]!=17:return
    steps={}
    for st in stmts[1:]:
        if st.op!='set':return
        k=st.a[0];step=_bump(st,k)
        if k in steps or step not in (1,2,4,8):return
        steps[k]=step
    if i not in steps or reads(limit)&steps.keys():return
    g=Streams(c,set(steps));refs=[];indices={}
    def add(x):
        args=x.a[1];h,a=args[:2]
        if h.op!='var' or h.a[0] in steps or _delta(a,steps)!=8:raise Reject
        sig=(h.a[0],key(a))
        if sig not in indices:indices[sig]=len(refs);refs.append((h.a[0],a))
        g.members[id(x)]=indices[sig]
        return indices[sig]
    try:
        dest=add(store)
        seed=store.a[1][2]
        if seed.typ=='d' and (seed.op=='float' or seed.op=='var' and seed.a[0] not in steps):
            return i,limit,steps,refs,[('fill',0,seed)],[]
        for x in walk(seed):
            if x.op=='sys':
                if x.a[0]!=16:raise Reject
                add(x)
        # A single stream is handled by the existing packed record emitter.
        if not 2<=len(refs)<=4:return
        g.dirty[dest]=g.expr(store.a[1][2])
        if not g.arithmetic:return
        pre,ops=schedule(g)
    except Reject:return
    return i,limit,steps,refs,pre,ops


def emit(c,cond,body):
    if (not c.array_streams or not c.packed_doubles or c.target!='linux-x64' or c.freestanding
        or c.runtime_ops & {21,22,23} or getattr(c,'_skip_streams',None) is cond
        or getattr(c,'_proved_span',None) or getattr(c,'_indexed_records',None)):return False
    p=plan(c,cond,body)
    if p is None:return False
    i,limit,steps,refs,pre,ops=p;m=c.m
    slow,end,loop,tail=(m.new() for _ in range(4));regs=(10,11,7,6)
    c.compare_branch(cond,end,False)  # Empty: do not look at any buffer.
    c.gload(i,0);m.code('48 85 c0');m.branch(L,slow)
    c.expr(limit);m.code('48 3d');m.raw(s32(MAX_BUFFER));m.branch(A,slow)
    c.gload(i,1);m.code('48 29 c8')
    s=steps[i]
    if s!=1:
        _group_imm(c,0,0,s-1);m.code('48 c1 e8');m.raw(bytes([s.bit_length()-1]))
    fill=pre and pre[0][0]=='fill'
    if fill:
        _group_imm(c,7,0,16);m.branch(B,slow)
    else:
        _group_imm(c,4,0,-2);m.branch(E,slow)
    slot=c.allocate(3+len(refs));trip,off,csr=slot,slot+1,slot+2
    c.reg_frame(0,trip,True)
    # Interleaving lanes must not change synchronous exception ordering.
    if not fill:
        m.code('0f ae 9d');m.raw(s32(-8*(csr+1)));m.code('8b 85');m.raw(s32(-8*(csr+1)))
        m.code('25 80 1f 00 00 3d 80 1f 00 00');m.branch(NE,slow)
    for j,(h,x) in enumerate(refs):
        c.expr(x);c.reg_frame(0,off,True)
        c.gload(h,7);_Probe(c,slow).check_body()
        c.reg_frame(1,off,False);m.code('48 39 d1');m.branch(A,slow)
        m.code('48 29 ca');c.reg_frame(8,trip,False);m.code('49 c1 e0 03')
        m.code('4c 39 c2');m.branch(B,slow)
        m.code('48 01 c8');c.reg_frame(0,slot+3+j,True)
    if fill:
        # Without any floating arithmetic, including on signaling NaNs:
        # repeat precisely the raw word. The SysV ABI has DF clear.
        seed=pre[0][2]
        if seed.op=='var':c.gload(seed.a[0],0)
        else:m.imm(struct.unpack('<Q',struct.pack('<d',seed.a[0]))[0])
        c.reg_frame(7,slot+3,False);c.reg_frame(1,trip,False);m.code('f3 48 ab')
    else:
        # Same start -> per-lane in-place. Otherwise both intervals must be
        # disjoint. Both absolute spans are proved live and cannot wrap.
        c.reg_frame(1,slot+3,False);m.code('4a 8d 14 01') # rdx=dst+bytes(r8)
        for j in range(1,len(refs)):
            ok=m.new();c.reg_frame(0,slot+3+j,False)
            m.code('48 39 c8');m.branch(E,ok)
            m.code('48 39 c2');m.branch(BE,ok) # dst_end<=src
            m.code('4c 01 c0 48 39 c8');m.branch(A,slow) # src_end>dst
            m.label(ok)
        for j,r in enumerate(regs[:len(refs)]):c.reg_frame(r,slot+3+j,False)
        def dispatch(seq,disp):
            for op,r,x in seq:
                if op in ('load','store'):mem(c,0x10 if op=='load' else 0x11,r,regs[x],disp,0x66)
                else:_body(c,None,[(op,r,x)],0)
        dispatch(pre,0);c.reg_frame(9,trip,False);m.code('49 c1 e9 01')
        # Two lanes per instruction. Unroll two pairs; finish an odd pair safely.
        m.code('49 83 f9 02');m.branch(B,tail);m.label(loop)
        dispatch(ops,0);dispatch(ops,16)
        for r in regs[:len(refs)]:_group_imm(c,0,r,32)
        _group_imm(c,5,9,2);m.code('49 83 f9 02');m.branch(AE,loop)
        m.label(tail);done=m.new();m.code('4d 85 c9');m.branch(E,done)
        dispatch(ops,0);m.label(done)
    for k,s in steps.items():
        c.reg_frame(1,trip,False)
        if s!=1:m.code('48 c1 e1');m.raw(bytes([s.bit_length()-1]))
        c.gload(k,0);m.code('48 01 c8');c.gsave(k,0)
    c.free(3+len(refs))
    # Guard failure, or one odd final iteration; original source order.
    m.label(slow);old=getattr(c,'_skip_streams',None);c._skip_streams=cond
    try:c.loop(cond,body)
    finally:c._skip_streams=old
    m.label(end);c.hit('checked_f64_fill_loops' if fill else 'checked_f64_stream_loops');return True
