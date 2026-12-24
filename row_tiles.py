"""Version and interleave independent rows of an ordered binary64 reduction.

The user still writes normal nested loops. Each sum retains the original
operand order, independent binary64 multiply and add, and single dependency
chain. Fall back to untouched row loops for uncertain spans or aliasing.
"""
from dataclasses import dataclass
import struct
from native_x64 import A, B, E, L, NE, BE, s32
from optimizer import node, reads
from ordered_dots import _delta, plan as dot
from buffer_ranges import _Probe, _pure_limit, _bump
from buffer_runtime import MAX_BUFFER
from integer_registers import _group_imm


@dataclass
class Rows:
    row:int
    bound:object
    k:int
    width:int
    acc:int
    streams:list
    bias:object
    dst:tuple
    op:str
    clamp:object


def shape(cond, body):
    if cond.op!='<' or cond.a[0].op!='var' or not _pure_limit(cond.a[1]):return
    row=cond.a[0].a[0]; rows=body.a[0]
    if len(rows) not in (5,6) or _bump(rows[-1],row)!=1:return
    if rows[-2].op!='callstmt' or rows[-2].a[0].op!='sys' or rows[-2].a[0].a[0]!=17:return
    store=rows[-2].a[0].a[1]
    if store[0].op!='var' or store[2].op!='var':return
    dst,acc=store[0].a[0],store[2].a[0]
    if rows[2].op!='while':return
    v=dot(*rows[2].a)
    if v is None:return
    k,lim,steps,a,streams,op=v
    if a!=acc or steps!={k:1} or lim.op!='int' or not 4<=lim.a[0]<=4096:return
    width=lim.a[0]
    if rows[0].op not in ('decl','set') or rows[0].a[0]!=acc:return
    if rows[1].op not in ('decl','set') or rows[1].a[0]!=k:return
    if rows[1].a[-1].op!='int' or rows[1].a[-1].a[0]!=0:return
    if len({row,k,acc})!=3 or reads(cond.a[1])&{row,k,acc}:return
    def check(h,x,span,test):
        if h in {row,k,acc} or acc in reads(x):return
        if _delta(x,{k:1})!=span:return
        stride=_delta(x,{row:1})
        if stride is None or not test(stride):return
        return (h,x,stride)
    ss=[check(h,x,8,lambda s:0<=s<=1048576) for h,x in streams]
    if any(s is None for s in ss) or sum(s[2]==0 for s in ss)!=1:return
    dest=check(dst,store[1],0,lambda s:s==8)
    if dest is None or k in reads(store[1]):return
    seed=rows[0].a[-1];bias=None
    if seed.op=='sys' and seed.a[0]==16 and seed.a[1][0].op=='var':
        h,x=seed.a[1];bias=check(h.a[0],x,0,lambda s:s in (0,8))
        if bias is None or k in reads(x):return
    elif seed.op=='float':bias=seed
    else:return
    clamp=None
    if len(rows)==6:
        st=rows[3]
        if st.op!='if' or st.a[2].a[0] or len(st.a[1].a[0])!=1:return
        pred=st.a[0];upd=st.a[1].a[0][0]
        if pred.op not in ('<','>') or pred.a[0].op!='var' or pred.a[0].a[0]!=acc:return
        if pred.a[1].op!='float' or upd.op!='set' or upd.a[0]!=acc or upd.a[1].op!='float':return
        if struct.pack('<d',pred.a[1].a[0])!=struct.pack('<d',upd.a[1].a[0]):return
        clamp=(pred.op,pred.a[1].a[0])
    return Rows(row,cond.a[1],k,width,acc,ss,bias,dest,op,clamp)


def _zero_at(x,k):
    if x.op=='var' and x.a[0]==k:return node(x,'int',0)
    if x.op in ('var','int'):return x
    return node(x,x.op,*(_zero_at(v,k) for v in x.a))


def mem(c,op,xr,base,off=0,prefix=0xf2):
    """SSE2 memory operand, unaligned access allowed by the chosen opcode. Only ordinary (non-SIB) scratch bases."""
    m=c.m;bb=base&7
    assert bb not in (4,5) and xr<8
    if prefix:m.raw(bytes([prefix]))
    if base>=8:m.code('41')
    mod=0 if off==0 else 0x40 if -128<=off<=127 else 0x80
    m.raw(bytes([0x0f,op,mod|(xr<<3)|bb]))
    if mod:m.raw(struct.pack('<b' if mod==0x40 else '<i',off))


TILE = 8


def emit(c,cond,body):
    if (not c.row_tiles or not c.ordered_dots or c.freestanding or c.target!='linux-x64'
        or c.runtime_ops & {21,22,23} or getattr(c,'_proved_span',None) or getattr(c,'_indexed_records',None)
        or getattr(c,'_skip_row_tiles',None) is cond):return False
    p=shape(cond,body)
    if p is None:return False
    m=c.m;slow,end,tile,inner=(m.new() for _ in range(4))
    c.compare_branch(cond,end,False)
    # Nonnegative count bounded before multiplying by any accepted stride.
    c.gload(p.row,0);m.code('48 85 c0');m.branch(L,slow)
    c.expr(p.bound);m.code('48 3d');m.raw(s32(MAX_BUFFER));m.branch(A,slow)
    c.gload(p.row,1);m.code('48 29 c8');_group_imm(c,4,0,-TILE);m.branch(E,slow)
    # Process whole tiles; retain the original row for a precise live-out.
    slot=c.allocate(9);trip,shared,rows,bias,dst,offset,csr,groups,advance=range(slot,slot+9)
    c.reg_frame(0,trip,True);c.reg_frame(1,advance,True)
    # Do not reorder even the first synchronous FP exception. Sticky flags
    # from masked operations are cumulative and no observation is possible.
    disp=-8*(csr+1);m.code('0f ae 9d');m.raw(s32(disp));m.code('8b 85');m.raw(s32(disp))
    m.code('25 80 1f 00 00 3d 80 1f 00 00');m.branch(NE,slow)
    srcs=p.streams+([p.bias] if isinstance(p.bias,tuple) else [])
    for h in dict.fromkeys(s[0] for s in srcs):
        # Each live Niral handle owns its allocation. Reads can alias; writes
        # cannot overlap any input (including later rows' initial values).
        c.gload(p.dst[0],0);c.gload(h,1);m.code('48 39 c8');m.branch(E,slow)
    def span(s,extent,slot):
        h,x,stride=s
        c.expr(_zero_at(x,p.k));c.reg_frame(0,offset,True)
        c.gload(h,7);_Probe(c,slow).check_body()
        c.reg_frame(1,offset,False);m.code('48 39 d1');m.branch(A,slow);m.code('48 29 ca')
        # required bytes = stride*(trip-1) + extent; all nonnegative, <= 2**51
        if stride:
            c.reg_frame(8,trip,False);_group_imm(c,5,8,1)
            m.code('4d 69 c0');m.raw(s32(stride));_group_imm(c,0,8,extent)
        else:m.raw(bytes([0x41,0xb8])+s32(extent))
        m.code('4c 39 c2');m.branch(B,slow);m.code('48 01 c8');c.reg_frame(0,slot,True)
    common=0 if p.streams[0][2]==0 else 1
    matrix=p.streams[1-common]
    span(p.streams[common],p.width*8,shared);span(matrix,p.width*8,rows)
    if isinstance(p.bias,tuple):span(p.bias,8,bias)
    span(p.dst,8,dst)
    c.reg_frame(0,trip,False);m.code('48 c1 e8');m.raw(bytes((TILE.bit_length()-1,)));c.reg_frame(0,groups,True)
    m.label(tile)
    if isinstance(p.bias,tuple):c.reg_frame(1,bias,False)
    for j in range(TILE//2):
        if isinstance(p.bias,tuple) and p.bias[2]==8:mem(c,0x10,j,1,16*j,0x66)
        else:
            if isinstance(p.bias,tuple):mem(c,0x10,j,1)
            else:c.fimm(p.bias.a[0],j)
            c.sse('66',0x14,j,j)
    c.reg_frame(10,shared,False);c.reg_frame(11,rows,False)
    # The two SIMD lanes are distinct output rows, never partial sums for one
    # row. MOVSD + MOVHPD gather independent, possibly unaligned elements.
    # The operand order is deliberate (two NaN payloads need not commute).
    def elem(q):
        mem(c,0x10,4,10,q);c.sse('66',0x14,4,4)
        for j in range(0,TILE,2):
            mem(c,0x10,6,11,j*matrix[2]+q)
            mem(c,0x16,6,11,(j+1)*matrix[2]+q,0x66)
            if common:
                c.sse('66',0x59,6,4);product=6
            else:
                c.fmove(4,5);c.sse('66',0x59,5,6);product=5
            c.sse('66',0x58 if p.op=='+' else 0x5c,j//2,product)
    unroll=4;full,left=divmod(p.width,unroll)
    m.imm(full,1);m.label(inner)
    for j in range(unroll):elem(j*8)
    _group_imm(c,0,10,8*unroll);_group_imm(c,0,11,8*unroll)
    _group_imm(c,5,1,1);m.branch(NE,inner)
    for j in range(left):elem(j*8)
    c.reg_frame(2,dst,False)
    for j in range(TILE//2):
        if not p.clamp:
            mem(c,0x11,j,2,16*j,0x66)
            if j==TILE//2-1:c.fmove(j,7);c.sse('66',0x15,7,7)
        else:
            # UCOMISD matches the original quiet NaN and signed-zero behavior.
            sign,val=p.clamp;c.fimm(val,4)
            for lane in range(2):
                c.fmove(j,7)
                if lane:c.sse('66',0x15,7,7)
                skip=m.new()
                if sign=='<':c.sse('66',0x2e,4,7)
                else:c.sse('66',0x2e,7,4)
                m.branch(BE,skip);c.fmove(4,7);m.label(skip)
                mem(c,0x11,7,2,j*16+lane*8)
    for ptr,inc in ((dst,8*TILE),(rows,TILE*matrix[2]),(bias,TILE*p.bias[2] if isinstance(p.bias,tuple) else 0)):
        if inc:
            c.reg_frame(0,ptr,False);_group_imm(c,0,0,inc);c.reg_frame(0,ptr,True)
    c.reg_frame(0,groups,False);_group_imm(c,5,0,1);c.reg_frame(0,groups,True);m.branch(NE,tile)
    c.fput(p.acc,7);m.imm(p.width);c.gsave(p.k,0)
    c.reg_frame(0,trip,False);c.reg_frame(1,advance,False);m.code('48 01 c8');c.gsave(p.row,0)
    c.free(9)
    # Replay the original loop from original state (guard failure) or at most
    # TILE-1 tail rows (after a successful tile). Its prior strict-dot fast path
    # still applies. Specialize this node only; nested fallback loops unchanged.
    m.label(slow);old=getattr(c,'_skip_row_tiles',None);c._skip_row_tiles=cond
    try:c.loop(cond,body)
    finally:c._skip_row_tiles=old
    m.label(end);c.hit('independent_dot_row_loops');return True

