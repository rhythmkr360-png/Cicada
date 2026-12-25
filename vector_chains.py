"""Guarded straight-line superword packing for checked binary64 expressions.

Select two to four independent live outputs whose ordered arithmetic trees
match. Build explicit SSA versions *after* slot coloring: recycled locals
are not vector lanes. A region can disappear into the trees only if every
original arithmetic operation is present exactly once, including operations
whose only observable result could be a floating status flag.
"""
from dataclasses import dataclass
import struct
from native_x64 import FLOAT_OP, E
from optimizer import walk,reads,writes
from typed_x64 import exact_scale_reciprocal_bits

OPS=(*FLOAT_OP,'neg','sqrt')
MAX_STMTS=32
MAX_OPS=64
@dataclass(eq=False,frozen=True)
class Val:
    op:str
    a:tuple

@dataclass(frozen=True)
class Plan:
    source:tuple
    outputs:tuple
    roots:tuple
    pairs:int
    arithmetic:int

def assignment(st):
    return (st.op in ('decl','set') and hasattr(st,'_chain_out') and st.a[-1].typ=='d'
            and all(n.typ=='d' and n.op in ('var','float',*OPS) for n in walk(st.a[-1])))

def candidate(ss,start,scratch,scales):
    vals={};inputs={};ops=set();best=None
    def convert(v):
        op,a=v.op,v.a
        if op=='var':return vals.get(a[0]) or inputs.setdefault(('v',a[0]),Val('v',(a[0],)))
        if op=='float':return Val('c',(struct.pack('<d',a[0]),))
        children=tuple(convert(z) for z in a)
        if scales and op=='/' and a[1].op=='float':
            bits=exact_scale_reciprocal_bits(a[1].a[0])
            if bits is not None:op='*';children=(children[0],Val('c',(struct.pack('<Q',bits),)))
        out=Val(op,children);ops.add(out);return out
    for i in range(start,min(len(ss),start+MAX_STMTS)):
        st=ss[i]
        if not assignment(st):break
        slot=st.a[0];v=convert(st.a[-1])
        vals.pop(slot,None);vals[slot]=v # order of final scalar definitions
        if len(ops)>MAX_OPS:break
        if len(ops)<6:continue
        out=tuple(s for s,v in vals.items() if s in st._chain_out and not (v.op=='v' and v.a[0]==s))
        if not 2<=len(out)<=4:continue
        roots=tuple(vals[s] for s in out)
        if any(x.op not in OPS for x in roots):continue
        # Accept only a forest, not a DAG with a repeated arithmetic use.
        # This also rules out inter-lane dependencies and shared FP subtrees:
        # they require a different register schedule, never recomputation.
        seen=set()
        def shape(x):
            if x.op not in OPS:return ('leaf',)
            if x in seen:return None
            seen.add(x);child=tuple(shape(y) for y in x.a)
            return None if None in child else (x.op,*child)
        shapes=tuple(shape(x) for x in roots)
        if shapes[0] is None or any(t!=shapes[0] for t in shapes[1:]) or len(seen)!=len(ops):continue
        if len(ops)//len(out)<3:continue
        groups=(roots[:2],) if len(roots)==2 else (roots[:2],roots[2:])
        if pressure(groups)>scratch:continue
        best=Plan(tuple(ss[start:i+1]),out,groups,len(roots)//2,len(ops))
    return best

def size(xs):
    if xs[0].op not in OPS:return 1
    child=tuple(zip(*(v.a for v in xs)))
    if len(child)==1:return size(child[0])
    l,r=child
    if all(y.op=='c' for y in r):return size(l)
    ld,rd=size(l),size(r)
    return min(max(ld,1+rd),max(rd,1+ld))
def pressure(groups):return max(size(xs)+i for i,xs in enumerate(groups))

def prepare(f,scratch,scales):
    result={};budget=4096
    for b in walk(f.body):
        if b.op!='block':continue
        ss=b.a[0];i=0
        while i<len(ss):
            if not assignment(ss[i]):i+=1;continue
            if not budget:return result
            budget-=1
            p=candidate(ss,i,scratch,scales)
            if p:result[id(ss[i])]=p;i+=len(p.source)
            else:i+=1
    return result

def frame(c,long,short,slot):
    off=-8*(slot+1);c.m.code(short if off>=-128 else long)
    c.m.raw(struct.pack('<b' if off>=-128 else '<i',off))

def guard(c):
    # SysV preserves the control bits of MXCSR across calls. No FFI, GPU
    # entry or parallel callback is admitted. Take a single passive snapshot
    # per eligible function, after its arguments are materialized. Flags,
    # rounding, FTZ and DAZ on the live machine are not changed.
    k=c.allocate();c._chain_guard=k
    frame(c,'0f ae 9d','0f ae 5d',k) # STMXCSR m32
    frame(c,'8b 85','8b 45',k)
    c.m.code('25 80 1f 00 00 3d 80 1f 00 00 0f 94 c0') # all exceptions masked?
    frame(c,'88 85','88 45',k)

def fast(c,p,kept=None):
    kept={} if kept is None else kept
    def load_leaf(v,d):
        if v.op=='c':c.frip('f2',0x10,d,v.a[0])
        else:c.fget(v.a[0],d)
    def leaf(xs,d):
        a=xs[0]
        if len(xs)==1:load_leaf(a,d);return
        b=xs[1]
        if a.op==b.op=='v' and (a.a[0],b.a[0]) in kept:
            c.fmove(kept[a.a[0],b.a[0]],d);return
        if a.op=='c' and b.op=='c':c.frip('66',0x28,d,a.a[0]+b.a[0]);return
        if a.op=='v' and b.op=='v' and a.a==b.a:
            load_leaf(a,d);c.sse('66',0x14,d,d);return
        if a.op=='v' and b.op=='v' and a.a[0] in c.slots and b.a[0] in c.slots:
            if c.slots[b.a[0]]==c.slots[a.a[0]]-1:
                c.fmem('66',0x10,d,c.slots[a.a[0]]);return # MOVUPD, exact adjacent words
        load_leaf(a,d)
        if b.op=='c':
            c.frip('66',0x16,d,b.a[0]);return # MOVHPD m64
        s=b.a[0]
        if s in c.fp_regs:c.sse('66',0x14,d,c.fp_regs[s]);return
        if s in c.slots:c.fmem('66',0x16,d,c.slots[s]);return
        tmp=c.allocate();c.gmem(c.registers[s],tmp,True)
        c.fmem('66',0x16,d,tmp);c.free()
    def compute(xs,regs):
        x=xs[0];d=regs[0]
        if x.op not in OPS:leaf(xs,d);return d
        child=tuple(zip(*(y.a for y in xs)))
        prefix='66' if len(xs)==2 else 'f2'
        if len(child)==1:
            d=compute(child[0],regs)
            if x.op=='neg':c.frip('66',0x57,d,struct.pack('<QQ',1<<63,(1<<63) if len(xs)==2 else 0))
            else:c.sse(prefix,0x51,d,d)
            return d
        op=int(FLOAT_OP[x.op],16);lhs,rhs=child
        direct=all(y.op=='c' for y in rhs) or len(xs)==1 and rhs[0].op=='v' and rhs[0].a[0] not in c.registers
        if direct or size(lhs)>=size(rhs):
            d=compute(lhs,regs)
            if all(y.op=='c' for y in rhs):c.frip(prefix,op,d,b''.join(y.a[0] for y in rhs));return d
            if direct:
                t=rhs[0].a[0]
                if t in c.fp_regs:c.sse(prefix,op,d,c.fp_regs[t])
                else:c.fmem(prefix,op,d,c.slots[t])
                return d
            r=compute(rhs,[i for i in regs if i!=d])
        else:
            # Independent pure subtree evaluation order may change only on
            # the masked path. *Operand* positions never change (NaN payloads).
            r=compute(rhs,regs);d=compute(lhs,[i for i in regs if i!=r])
        c.sse(prefix,op,d,r);return d
    regs=list(range(c.fp_scratch));done=[]
    for xs in p.roots:
        dst=compute(xs,[r for r in regs if r not in done]);done.append(dst)
    # Every input has been consumed before any result is committed.
    for j,(xs,dst) in enumerate(zip(p.roots,done)):
        targets=p.outputs[2*j:2*j+len(xs)]
        if targets in kept:c.fmove(dst,kept[targets]);continue
        c.fput(targets[0],dst)
        if len(xs)==2:
            c.sse('66',0x15,dst,dst);c.fput(targets[1],dst)

def slowbody(c,statements):
    old=getattr(c,'_chain_slow',False);c._chain_slow=True
    try:c.statements(statements)
    finally:c._chain_slow=old

def masked_branch(c,fallback):
    frame(c,'80 bd','80 7d',c._chain_guard);c.m.raw(b'\0');c.m.branch(E,fallback)

def emit(c,p):
    slow,end=c.m.new(),c.m.new()
    masked_branch(c,slow);fast(c,p)
    c.m.jump(end);c.m.label(slow)
    slowbody(c,p.source)
    c.m.label(end);c.hit('vector_chain_regions');c.hit('vector_chain_packed_ops',p.arithmetic//len(p.outputs)*p.pairs)

def leaves(xs):
    if xs[0].op not in OPS:
        yield tuple(x.a[0] if x.op=='v' else None for x in xs)
    else:
        for child in zip(*(v.a for v in xs)):yield from leaves(child)

def loop(c,cond,body):
    """Keep closed loop-carried pairs packed through an induction-dependent
    prologue (the pre-existing local-lane matcher requires all-paired loops).
    No general emitter runs while live SIMD values occupy its scratch regs
    except the explicitly bounded leaf/cast/integer scaffolding below.
    """
    if (cond.op!='<' or cond.a[0].op!='var' or cond.a[0].typ!='i'
            or cond.a[1].op not in ('int','var') or cond.a[1].typ!='i'):return False
    def flat(b):
        for st in b.a[0]:
            if st.op=='block':yield from flat(st)
            else:yield st
    from itertools import islice
    ss=tuple(islice(flat(body),65))
    if not 2<=len(ss)<=64:return False
    pick=[(i,c._chain_work[id(st)]) for i,st in enumerate(ss) if id(st) in c._chain_work]
    if len(pick)!=1:return False
    i,p=pick[0];end=i+len(p.source)
    if len(ss[i:end])!=len(p.source) or any(a is not b for a,b in zip(ss[i:end],p.source)):return False
    other=ss[:i]+ss[end:]
    if not other or len(other)>6:return False
    ix=cond.a[0].a[0]
    changed=set()
    def scaffold(x):
        if x.op in ('float','int','var'):return True
        if x.op=='cast':return x.typ=='d' and x.a[1].typ=='i' and scaffold(x.a[1])
        if x.op not in ('+','-','*','%','/'):return False
        if x.op in ('%','/'):
            if x.typ!='i' or x.a[1].op!='int' or x.a[1].a[0]<=0:return False
        return all(scaffold(y) for y in x.a)
    for st in other:
        if st.op not in ('set','decl') or not scaffold(st.a[-1]):return False
        changed.add(st.a[0])
    inc=[s for s in other if s.a[0]==ix]
    if len(inc)!=1:return False
    e=inc[0].a[-1]
    if not (e.op=='+' and e.a[0].op=='var' and e.a[0].a[0]==ix and e.a[1].op=='int' and e.a[1].a[0]==1):return False
    if cond.a[1].op=='var' and cond.a[1].a[0] in writes(body):return False
    # A stored pair cannot be read through a different swizzle, broadcast
    # or scalar use. It may be read many times in its unchanged lane order.
    used=[v for xs in p.roots for v in leaves(xs)]
    outside=set().union(*(reads(st) for st in other))|changed|reads(cond)
    keep=[]
    for j,xs in enumerate(p.roots):
        slots=p.outputs[2*j:2*j+len(xs)]
        if (len(xs)==2 and slots in used and not set(slots)&outside and
                all(not set(slots).intersection(row) or row==slots for row in used)):
            keep.append(slots)
    reserve=min(len(keep),c.fp_scratch-max(pressure(p.roots),2))
    if reserve<1:return False
    keep=keep[:reserve]
    slow,top,done=(c.m.new() for _ in range(3));orig=c.fp_scratch
    held={t:orig-1-j for j,t in enumerate(keep)}
    c.compare_branch(cond,done,False);masked_branch(c,slow)
    for (a,b),r in held.items():
        c.fget(a,r);c.fget(b,0);c.sse('66',0x14,r,0)
    c.fp_scratch=orig-reserve
    try:
        c.m.label(top);slowbody(c,ss[:i]);fast(c,p,held);slowbody(c,ss[end:])
        c.compare_branch(cond,top,True)
    finally:c.fp_scratch=orig
    for (a,b),r in held.items():
        c.fput(a,r);c.sse('66',0x15,r,r);c.fput(b,r)
    c.m.jump(done);c.m.label(slow)
    old=getattr(c,'_chain_slow',False);c._chain_slow=True
    try:c.loop(cond,body)
    finally:c._chain_slow=old
    c.m.label(done);c.hit('vector_chain_loops');c.hit('vector_chain_resident_pairs',reserve)
    return True
