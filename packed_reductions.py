"""Baseline SSE2 for independent, finite positive-part reductions.

The matcher knows nothing about a particular field, input file or renderer.
Two ordinary first- or second-order series advance in a small counted loop.
A separate interval proof covers all input states, exact updates, and both
masked-to-positive signed-32 conversions. The masked IEEE status flags are
preserved; unmasked floating exceptions keep the original scalar loop.
"""
from copy import copy
from dataclasses import dataclass, replace
import math
import struct
from optimizer import walk, writes
from loop_values import _map

@dataclass(frozen=True)
class Plan:
    index:int
    trips:int
    sums:tuple
    states:tuple
    rates:tuple
    accelerations:tuple
    scales:tuple

def _variable(x,ty):
    return x.a[0] if x.op=='var' and x.typ==ty else None

def _reduction(st,aliases):
    if st.op!='if':return
    cond,yes,no=st.a
    if no.a[0] or len(yes.a[0])!=1 or cond.op not in ('>','<'):return
    l,r=cond.a if cond.op=='>' else cond.a[::-1]
    tested=_variable(l,'d')
    if tested is None or r.op!='float' or r.a[0]!=0.0:return
    s=yes.a[0][0]
    if s.op!='set':return
    dst,value=s.a
    if value.op!='+' or value.typ!='i' or _variable(value.a[0],'i')!=dst:return
    cast=value.a[1]
    if cast.op!='cast' or cast.typ!='i' or cast.a[1].typ!='d':return
    v=cast.a[1];scale=1.0
    if v.op=='*':
        a,b=v.a
        if a.op=='float':a,b=b,a
        if b.op!='float':return
        v,scale=a,b.a[0]
    if _variable(v,'d')!=tested or not math.isfinite(scale) or scale<=0:return
    return dst,aliases.get(tested,tested),scale,tested

def shape(cond,body):
    if cond.op!='<' or _variable(cond.a[0],'i') is None or cond.a[1].op!='int':return
    idx=cond.a[0].a[0];n=cond.a[1].a[0]
    s=body.a[0]
    if not 8<=n<=64 or not 5<=len(s)<=9:return
    end=s[-1]
    if end.op!='set' or end.a[0]!=idx:return
    inc=end.a[1]
    if inc.op!='+' or _variable(inc.a[0],'i')!=idx or inc.a[1].op!='int' or inc.a[1].a[0]!=1:return
    i=0;aliases={}
    while i<len(s)-1 and s[i].op=='decl':
        k=s[i].a[0];v=_variable(s[i].a[-1],'d')
        if v is None or k in aliases or (v in aliases and v!=k):return
        aliases[k]=v;i+=1
    if i+4>len(s)-1:return
    pair=[_reduction(t,aliases) for t in s[i:i+2]]
    if any(x is None for x in pair):return
    sums,states,scales,used=map(tuple,zip(*pair));i+=2
    if set(aliases)-set(used):return
    updates={}
    for pos,st in enumerate(s[i:-1]):
        if st.op!='set':return
        target,op=st.a
        if op.op!='+' or _variable(op.a[0],'d')!=target:return
        rhs=_variable(op.a[1],'d')
        if rhs is None or target in updates:return
        updates[target]=(pos,rhs)
    if not all(k in updates for k in states):return
    rates=tuple(updates[k][1] for k in states)
    accel=()
    if len(updates)==4:
        if not all(k in updates for k in rates):return
        if any(updates[state][0]>=updates[rate][0] for state,rate in zip(states,rates)):return
        accel=tuple(updates[k][1] for k in rates)
    elif len(updates)!=2:return
    mutable=(*states,*sums,idx,*(rates if accel else ()))
    if len(set(mutable))!=len(mutable) or set(mutable)&set(accel or rates):return
    all_slots={*mutable,*rates,*accel}
    # A compacted copy can be its source's own slot. It must never overwrite
    # the other state, a live delta, an accumulator, or the counter.
    if any(k in all_slots and k!=v for k,v in aliases.items()):return
    return Plan(idx,n,sums,states,rates,accel,scales)

def verify(plan,env,fuel):
    from kernel_ranges import Dy, align, normalize
    from polynomial_loops import Bail,checked,float_lit
    if plan.index not in env or env[plan.index].bound!=(0,0):return False
    def floating(k):
        if k not in env or not isinstance(env[k].bound,Dy):raise Bail
        return env[k].bound
    def add(a,b):
        l,h,m,n,q=align(a,b)
        return checked(normalize(l+m,h+n,q))
    try:
        states=list(map(floating,plan.states));rates=list(map(floating,plan.rates))
        dd=list(map(floating,plan.accelerations));scales=[float_lit(x) for x in plan.scales]
        for _ in range(plan.trips):
            fuel[0]-=6
            if fuel[0]<0:raise Bail
            for k in (0,1):
                v=states[k];sc=scales[k]
                # MAX(value,+0) has no subnormal/NaN inputs. A skipped
                # source lane becomes 0*finite and converts EXACTLY to 0.
                bound=checked(normalize(0,max(0,v.hi)*sc.hi,v.q+sc.q))
                if bound.q>=0:
                    if bound.hi<<bound.q>=1<<31:raise Bail
                elif bound.hi>=(1<<31)<<(-bound.q):raise Bail
                states[k]=add(states[k],rates[k])
                if dd:rates[k]=add(rates[k],dd[k])
        return True
    except Bail:return False

def annotate(f,fuel):
    # Only materialize scalar range facts if the original IR actually has
    # two candidate conditional reductions. Keep pristine input ASTs clean.
    if fuel[0]<=0:return f
    ns=list(walk(f.body))
    if len(ns)>6000 or not any(x.op=='while' and shape(*x.a) for x in ns):return f
    from kernel_ranges import Dy,FULL
    from polynomial_loops import Analysis,Value,Bail
    from optimizer import node
    A=Analysis(fuel)
    def root(x,k,v):
        return Value(node(x,'var',k,typ='d' if isinstance(v,Dy) else 'i'),v,0,True)
    def visit(b,outer):
        if b.op!='block':return b
        env=outer.copy();out=[];changed=False
        for s in b.a[0]:
            if fuel[0]<=0:out.append(s);continue
            z=s;a=s.a
            def inner(x):
                if x.op=='inline':
                    ib=x.a[0];nb=visit(ib,{k:v for k,v in env.items() if k not in writes(ib)})
                    return x if ib is nb else node(x,'inline',nb)
                return _map(x,inner)
            if s.op in ('decl','set','return','print','callstmt'):z=_map(s,inner)
            if s.op in ('decl','set'):
                try:env[a[0]]=root(s,a[0],A.expr(a[-1],env,True).bound)
                except Bail:env.pop(a[0],None)
            elif s.op=='while':
                p=shape(*a)
                if p and verify(p,env,fuel):
                    condition=copy(a[0]);condition._packed_reduction_trip=p.trips
                    z=node(s,'while',condition,a[1])
                else:
                    nb=visit(a[1],{k:v for k,v in env.items() if k not in writes(a[1])})
                    if nb is not a[1]:z=node(s,'while',a[0],nb)
                for k in writes(s):env.pop(k,None)
            elif s.op=='if':
                yes=visit(a[1],env);no=visit(a[2],env)
                if yes is not a[1] or no is not a[2]:z=node(s,'if',a[0],yes,no)
                for k in writes(s):env.pop(k,None)
            elif s.op=='block':
                z=visit(s,env)
                for k in writes(s):env.pop(k,None)
            out.append(z);changed|=z is not s
        return node(b,'block',tuple(out)) if changed else b
    b=visit(f.body,{i:root(f.body,i,FULL) for i,t in enumerate(f.args) if t=='i'})
    return f if b is f.body else replace(f,body=b)

def emit(c,cond,body):
    # Re-match after local-slot coloring; never trust a pre-coloring register
    # number. Abort on any alias the independent-stream proof doesn't admit.
    p=shape(cond,body)
    if p is None or getattr(cond,'_packed_reduction_trip',None)!=p.trips:return False
    m=c.m;scalar=m.new();end=m.new()
    # A precision trap from a packed conversion could otherwise become visible
    # before/after its scalar counterpart. Unmasked environments run the
    # original loop byte-for-byte. STMXCSR reads, never changes, the control.
    slot=c.allocate();off=-8*(slot+1)
    m.code('0f ae '+('5d' if off>=-128 else '9d'));m.raw(struct.pack('<b' if off>=-128 else '<i',off))
    m.code('8b '+('45' if off>=-128 else '85'));m.raw(struct.pack('<b' if off>=-128 else '<i',off))
    c.free();m.code('25 80 1f 00 00 3d 80 1f 00 00');m.branch(5,scalar)
    def pack(slots,d):
        c.fget(slots[0],d);c.fget(slots[1],1);c.sse('66',0x14,d,1)
    def unpack(slots,d):
        c.fput(slots[0],d);c.fmove(d,1);c.sse('66',0x15,1,1);c.fput(slots[1],1)
    pack(p.states,3);pack(p.rates,4)
    if p.accelerations:pack(p.accelerations,5)
    c.sse('66',0x57,2,2);c.sse('66',0x57,6,6)  # zero, two u64 sums
    c.frip('66',0x28,7,struct.pack('<dd',*p.scales))
    m.imm(p.trips,1);top=m.new();m.label(top)
    c.fmove(3,0);c.sse('66',0x5f,0,2);c.sse('66',0x59,0,7)
    c.sse('66',0xe6,0,0) # CVTTPD2DQ, no rounding-mode dependence
    c.sse('66',0x62,0,2) # PUNPCKLDQ: widen two nonnegative values to u64
    c.sse('66',0xd4,6,0) # PADDQ: the source i64 sums wrap modulo 2^64
    c.sse('66',0x58,3,4)
    if p.accelerations:c.sse('66',0x58,4,5)
    m.code('83 e9 01');m.branch(5,top)
    # Restore all source slots visible outside the loop. The optional aliases
    # are lexical declarations local to the loop (not externally visible).
    unpack(p.states,3)
    if p.accelerations:unpack(p.rates,4)
    for k,s in enumerate(p.sums):
        if k:c.sse('66',0x15,6,6)
        c.fbits(6,0);c.gload(s,1);m.code('48 01 c1');c.gsave(s,1)
    m.imm(p.trips);c.gsave(p.index,0);m.jump(end);m.label(scalar)
    previous=getattr(c,'_skip_packed_reductions',False);c._skip_packed_reductions=True
    try:c.loop(cond,body)
    finally:c._skip_packed_reductions=previous
    m.label(end);c.hit('packed_positive_reduction_loops')
    c.hit('packed_second_order_reduction_loops' if p.accelerations else 'packed_first_order_reduction_loops')
    c.hit('packed_reduction_lanes',2);return True
