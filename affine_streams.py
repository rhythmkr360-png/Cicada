"""Guarded pointer induction for checked, scalar binary64 streams.

Analyze straight-line loop state in the ring of wrapping i64s, including
assignments to index aliases. Probe only immutable metadata and use ordinary
checked code on any miss. No load, store, or floating operation moves.
"""
from dataclasses import dataclass
from itertools import islice
from buffer_ranges import _bump, _Probe
from buffer_runtime import MAX_BUFFER
from integer_registers import _arith_imm, _group_imm, _imm, _ins, _reg
from native_x64 import A, NE, s32
from optimizer import walk, writes, wrap

MAX_NODES=220
MAX_GROUPS=2
MAX_STEP=4096
MAX_SPAN=1<<20
MAX_VERSIONED_NODES=4096

def linear(x, env, changed):
    if x.typ!='i':return None
    op,a=x.op,x.a
    if op=='int':return ({},a[0])
    if op=='var':
        k=a[0]
        return env.get(k) if k in changed else ({k:1},0)
    if op not in ('+','-','*','neg'):return None
    l=linear(a[0],env,changed)
    if l is None:return None
    terms,b=l
    if op=='neg':return {k:wrap(-v) for k,v in terms.items()},wrap(-b)
    r=linear(a[1],env,changed)
    if r is None:return None
    right,d=r
    if op=='*':
        if terms and right:return None
        if right:terms,right,b,d=right,terms,d,b
        return {k:wrap(v*d) for k,v in terms.items() if wrap(v*d)},wrap(b*d)
    s=1 if op=='+' else -1
    terms=terms.copy()
    for k,v in right.items():terms[k]=wrap(terms.get(k,0)+s*v)
    return {k:v for k,v in terms.items() if v},wrap(b+s*d)

def flatten(block):
    for st in block.a[0]:
        if st.op=='block':yield from flatten(st)
        else:yield st

@dataclass(frozen=True)
class Plan:
    index:int
    groups:dict
    sites:dict
    nodes:int

def plan(cond,body):
    if cond.op!='<' or cond.a[0].op!='var' or cond.a[0].typ!='i' or cond.a[1].op not in ('var','int'):return None
    i=cond.a[0].a[0];limit=cond.a[1]
    nodes=list(islice(walk(body),MAX_NODES+1))
    if len(nodes)>MAX_NODES:return None
    # The two scratch pointer registers are live across the fast body.
    # Exclude calls, integer divide/remainder, induction tables, short
    # circuits, nested loops and other special lowered forms by construction.
    allowed={'block','decl','set','callstmt','var','int','float','neg','+','-','*','/','sqrt','cast','sys','bool'}
    if any(n.op not in allowed or (n.op=='/' and n.typ!='d') for n in nodes):return None
    changed=writes(body)
    if limit.op=='var' and limit.a[0] in changed:return None
    env={i:({i:1},0)}
    bumps=0;groups={};sites={};loads=0
    for st in flatten(body):
        if st.op not in ('decl','set','callstmt'):return None
        expr=st.a[-1]
        for n in walk(expr):
            if n.op!='sys':continue
            op,args=n.a
            if op not in (16,17):return None
            h=args[0]
            if h.op!='var' or h.a[0] in changed:return None
            val=linear(args[1],env,changed)
            if val is None:return None
            terms,off=val
            if not 1<=terms.get(i,0)<=MAX_STEP or len(terms)>4:return None
            if any(not -(1<<31)<=v<(1<<31) for v in terms.values()):return None
            key=(h.a[0],tuple(sorted(terms.items())))
            groups.setdefault(key,[]).append(off)
            if len(groups)>MAX_GROUPS:return None
            sites[id(n)]=(key,off);loads+=op==16
        if st.op in ('decl','set'):
            k=st.a[0]
            if k==i:
                if _bump(st,i)!=1:return None
                bumps+=1
            env[k]=linear(expr,env,changed)
    if bumps!=1 or loads<2 or len(sites)<4:return None
    if any(max(o)-min(o)+8>MAX_SPAN for o in groups.values()):return None
    return Plan(i,groups,sites,len(nodes))

def emit(c,cond,body):
    if (not c.affine_streams or not c.direct_fp_memory or not c.enable_buffer_slices()
            or not c.enable_integer_scheduling() or c.runtime_ops&{21,22,23}
            or getattr(c,'_affine_stream_guard',False) or getattr(c,'_skip_span_proof',False)
            or getattr(c,'_affine_stream_nodes',0)>=MAX_VERSIONED_NODES):return False
    p=plan(cond,body)
    if not p or getattr(c,'_affine_stream_nodes',0)+p.nodes>MAX_VERSIONED_NODES:return False
    c._affine_stream_nodes=getattr(c,'_affine_stream_nodes',0)+p.nodes
    m=c.m;end,slow,loop=m.new(),m.new(),m.new()
    # No lookup or data read on the zero-trip path.
    c.compare_branch(cond,end,False)
    slots=c.allocate(1+len(p.groups));c.expr(cond.a[1]);c.gload(p.index,1)
    m.code('48 29 c8 48 3d');m.raw(s32(MAX_BUFFER));m.branch(A,slow)
    m.code('48 ff c8');c.reg_frame(0,slots,True) # trip-1, known 0..MAX_BUFFER-1
    group_regs={}
    for j,((h,terms),offs) in enumerate(p.groups.items()):
        lo=min(offs);width=max(offs)-lo+8;step=dict(terms)[p.index]
        # Start address computed modulo 2^64, exactly as in the source.
        # Compare to actual allocation length *before* adding the trip span.
        _imm(c,lo,6)
        for k,v in terms:
            c.gload(k,0)
            if v!=1:_arith_imm(c,'*',0,v)
            _ins(c,(0x03,),6,_reg(0))
        c.gload(h,7);_Probe(c,slow).check_body() # RAX=data, RDX=length, preserves RSI
        m.code('48 39 d6');m.branch(A,slow)
        c.reg_frame(1,slots,False)
        if step!=1:_arith_imm(c,'*',1,step)
        _group_imm(c,0,1,width)
        m.code('48 01 f1 48 39 d1');m.branch(A,slow)
        # Proven upper bound: start<=64MiB, step<=4096, trip<=64MiB.
        # Hence the above end calculation and all interior offsets fit i64.
        m.code('48 01 f0');c.reg_frame(0,slots+1+j,True)
        group_regs[(h,terms)]=(10+j,lo,step)
    for j in range(len(p.groups)):c.reg_frame(10+j,slots+1+j,False)
    m.label(loop)
    c._affine_stream_guard=True
    c._affine_stream_sites={k:(group_regs[key][0],off-group_regs[key][1]) for k,(key,off) in p.sites.items()}
    try:
        c.block(body)
        for r,lo,step in group_regs.values():_group_imm(c,0,r,step)
        c.compare_branch(cond,loop,True)
        m.jump(end)
        m.label(slow);c._affine_stream_sites=None
        c.loop(cond,body)
    finally:
        c._affine_stream_guard=False;c._affine_stream_sites=None
    m.label(end);c.free(1+len(p.groups))
    c.hit('affine_stream_loops');c.hit('affine_stream_pointers',len(p.groups))
    return True

def access(c,x,dst=None):
    sites=getattr(c,'_affine_stream_sites',None)
    if not sites or id(x) not in sites:return False
    reg,disp=sites[id(x)];op,args=x.a
    if op==16 and dst is None:return False
    if op==17:
        v=args[2]
        if v.op=='var' and v.a[0] in c.fp_regs:dst=c.fp_regs[v.a[0]]
        else:dst=0;c.fexpr(v,dst)
    mod=0 if disp==0 else 0x40 if disp<128 else 0x80
    m=c.m;start=m.pos();m.raw(bytes((0xf2,0x41|(4 if dst>=8 else 0),0x0f,0x11 if op==17 else 0x10,mod|((dst&7)<<3)|(reg&7))))
    if mod==0x40:m.raw(bytes((disp,)))
    elif mod:m.raw(s32(disp))
    if m.spill_ops is not None:
        from machine_spills import record
        record(m,start,use=1<<dst if op==17 else 0,defs=0 if op==17 else (1<<dst)|(1<<(dst+16)))
    if op==17:m.code('31 c0')
    c.hit('affine_stream_accesses')
    return True
