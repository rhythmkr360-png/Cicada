"""Persistent SSE2 pairs for independent, ordered local binary64 loops.

The planner works only on checked, slot-colored scalar IR. It proves every
pair's dependence and lane identity, schedules bounded XMM values plus
scratch, and never changes the source/wire representation.
"""
from dataclasses import dataclass
from itertools import islice
import struct
from optimizer import reads,walk
from native_x64 import FLOAT_OP,B,NE
from typed_x64 import exact_scale_reciprocal_bits


class Reject(Exception):pass


@dataclass(frozen=True)
class Plan:
    counter:int
    bound:object
    update:object
    first:bool
    initial:tuple
    groups:tuple
    final:tuple
    operations:int


def flatten(block):
    for s in block.a[0]:
        if s.op=='block':yield from flatten(s)
        else:yield s


def variable(x):
    return x.a[0] if x.op=='var' and x.typ=='d' else None


def leaves(x,y):
    """Yield matching ordered leaves, validating all scalar tree shapes."""
    if x.typ!='d' or y.typ!='d':raise Reject
    if x.op in ('var','float') and y.op in ('var','float'):
        yield x,y;return
    if x.op!=y.op or x.op not in (*FLOAT_OP,'sqrt','neg'):raise Reject
    for a,b in zip(x.a,y.a):yield from leaves(a,b)


def bitlit(x):
    return struct.pack('<d',x.a[0])


def plan(cond,body,*,exact_scales=True):
    if cond.op!='<' or cond.a[0].op!='var' or cond.a[0].typ!='i':return None
    idx,limit=cond.a[0].a[0],cond.a[1]
    if limit.typ!='i' or limit.op not in ('int','var') or limit.op=='var' and limit.a[0]==idx:return None
    seq=list(islice(flatten(body),66))
    if not 7<=len(seq)<=65:return None
    update=[s for s in seq if s.op=='set' and s.a[0]==idx]
    if len(update)!=1:return None
    inc=update[0];i=seq.index(inc);z=inc.a[1]
    if i not in (0,len(seq)-1) or z.op!='+' or z.a[0].op!='var' or z.a[0].a[0]!=idx or z.a[1].op!='int' or z.a[1].a[0]!=1:return None
    seq=seq[1:] if i==0 else seq[:-1]
    if len(seq)%2:return None
    if any(s.op not in ('decl','set') or s.a[-1].typ!='d' or s.a[0]==idx for s in seq):return None
    if limit.op=='var' and any(s.a[0]==limit.a[0] for s in seq):return None
    writes={s.a[0] for s in seq}
    if len(writes)>12:return None
    try:
        pairs=[];defined=set();carry=set();all_leaves=[];ops=0
        for left,right in zip(seq[::2],seq[1::2]):
            a,b=left.a[0],right.a[0];x,y=left.a[-1],right.a[-1]
            # Original left assignment occurs before the right expression.
            # If the latter uses that new value, simultaneous lanes differ.
            if a==b or a in reads(y):raise Reject
            nodes=list(islice((n for v in (x,y) for n in walk(v)),257))
            if len(nodes)>256 or any(n.op not in ('var','float',*FLOAT_OP,'neg','sqrt') or n.typ!='d' for n in nodes):raise Reject
            ls=tuple(leaves(x,y));all_leaves.extend(ls)
            carry|=(reads(x)|reads(y))&writes-defined
            defined.update((a,b));pairs.append(((a,b),x,y))
            ops+=sum(n.op in (*FLOAT_OP,'sqrt','neg') for n in walk(x))
        if not carry or ops<4:raise Reject
        # Stable loop-carried pairs keep their physical registers throughout
        # the loop. Other written slots may be recolored/re-paired as their
        # prior versions die; use scalar liveness to schedule those values.
        fixed={};carry_pairs=[]
        for pair,_,_ in pairs:
            a,b=pair
            if a in carry or b in carry:
                if a not in carry or b not in carry:raise Reject
                if a in fixed or b in fixed:
                    if fixed.get(a)!=(pair,0) or fixed.get(b)!=(pair,1):raise Reject
                else:
                    fixed[a]=(pair,0);fixed[b]=(pair,1);carry_pairs.append(pair)
        if set(fixed)!=carry or len(carry_pairs)>6:raise Reject
        # Read-only leaves can be packed once outside the loop. A shared
        # immutable scalar is a broadcast, not a cross-lane dependence.
        inv=[];inv_keys={}
        def key(x):return (x.op,x.a[0] if x.op=='var' else bitlit(x))
        for x,y in all_leaves:
            a,b=variable(x),variable(y)
            if a in writes or b in writes:
                if a not in writes or b not in writes:raise Reject
            elif x.op=='float' and y.op=='float':pass
            else:
                k=(key(x),key(y))
                if k not in inv_keys:
                    inv_keys[k]=len(carry_pairs)+len(inv);inv.append((x,y))
        used=len(carry_pairs)+len(inv)
        if used>6:raise Reject
        reserved=set(range(used))
        init=[(r,('var',a),('var',b)) for r,(a,b) in enumerate(carry_pairs)]
        init.extend((len(carry_pairs)+j,key(x),key(y)) for j,(x,y) in enumerate(inv))
        latest={slot:(r,lane) for r,pair in enumerate(carry_pairs) for lane,slot in enumerate(pair)}
        fixed_reg={pair:r for r,pair in enumerate(carry_pairs)}
        # Conservatively preserve all final written scalar slots, including
        # any live-out temporaries. Earlier versions may die on overwrite.
        after=[];live=set(writes)
        for pair,x,y in reversed(pairs):
            after.append(set(live));live=(live-set(pair))|reads(x)|reads(y)
        after.reverse()

        def match(x,y):
            if x.op in ('var','float') and y.op in ('var','float'):
                a,b=variable(x),variable(y)
                if a in writes or b in writes:
                    p,q=latest.get(a),latest.get(b)
                    if p is None or q is None or p[0]!=q[0] or p[1]!=0 or q[1]!=1:raise Reject
                    return ('reg',p[0])
                if x.op=='float' and y.op=='float':return ('const',bitlit(x)+bitlit(y))
                return ('reg',inv_keys[(key(x),key(y))])
            op=x.op
            if op=='/' and exact_scales:
                a,b=(exact_scale_reciprocal_bits(t.a[0]) if t.op=='float' else None for t in (x.a[1],y.a[1]))
                if a is not None and b is not None:return ('*',match(x.a[0],y.a[0]),('const',struct.pack('<QQ',a,b)))
                # A single eligible divisor would become MULSD only in
                # that scalar lane. Never silently change that operation.
                if (a is None)!=(b is None):raise Reject
            return (op,*(match(a,b) for a,b in zip(x.a,y.a)))

        def demand(t):
            if t[0] in ('reg','const'):return 1
            if t[0] in ('sqrt','neg'):return demand(t[1])
            return max(demand(t[1]),demand(t[2])+(t[2][0] not in ('reg','const')))
        groups=[]
        for n,(pair,x,y) in enumerate(pairs):
            tree=match(x,y)
            if demand(tree)>2:raise Reject
            keep=reserved|{r for slot,(r,_) in latest.items() if slot in after[n]-set(pair)}
            if pair in fixed_reg:dest=fixed_reg[pair]
            else:
                choices=[r for r in range(6) if r not in keep]
                if not choices:raise Reject
                a,b=map(latest.get,pair)
                dest=a[0] if a and b and a[0]==b[0] and a[0] in choices else choices[0]
            if any(slot in after[n]-set(pair) and loc[0]==dest for slot,loc in latest.items()):raise Reject
            latest={slot:loc for slot,loc in latest.items() if loc[0]!=dest and slot not in pair}
            for lane,slot in enumerate(pair):latest[slot]=(dest,lane)
            groups.append((dest,tree))
        if set(latest)!=writes:raise Reject
        if any(latest.get(slot)!=(r,lane) for r,pair in enumerate(carry_pairs) for lane,slot in enumerate(pair)):raise Reject
        return Plan(idx,limit,inc,i==0,tuple(init),tuple(groups),tuple(sorted(latest.items())),ops)
    except Reject:return None


def emit(c,cond,body):
    if (not c.local_lane_simd or c.opt!='3' or c.target!='linux-x64' or c.freestanding
            or c.batch_workers>1 or c.runtime_ops&{21,22,23} or c.fp_scratch!=8
            or getattr(c,'_skip_local_lane_simd',False)):return False
    p=plan(cond,body,exact_scales=c.exact_fp_scales)
    if p is None:return False
    m=c.m;slow,top,end=(m.new() for _ in range(3))
    c.compare_branch(cond,end,False) # An empty loop never touches its state.
    # The true signed comparison proves a positive mathematical difference.
    # Its unsigned low 64 bits are exact, including intervals spanning zero.
    c.expr(p.bound);c.gload(p.counter,1);m.code('48 29 c8 48 83 f8 04');m.branch(B,slow)
    # Only fully masked SIMD may interleave independent scalar lane ops.
    # Preserve the original first synchronous exception on the fallback.
    slot=c.allocate();off=-8*(slot+1)
    m.code('0f ae '+('5d' if off>=-128 else '9d'));m.raw(struct.pack('<b' if off>=-128 else '<i',off))
    m.code('8b '+('45' if off>=-128 else '85'));m.raw(struct.pack('<b' if off>=-128 else '<i',off))
    c.free();m.code('25 80 1f 00 00 3d 80 1f 00 00');m.branch(NE,slow)

    def load(v,r):
        if v[0]=='var':c.fget(v[1],r)
        else:c.frip('f2',0x10,r,v[1])
    for reg,a,b in p.initial:
        load(a,reg)
        if a==b:c.sse('66',0x14,reg,reg)
        else:load(b,7);c.sse('66',0x14,reg,7)

    def pair_expr(t,dst,other):
        op=t[0]
        if op=='reg':c.fmove(t[1],dst);return
        if op=='const':c.frip('66',0x28,dst,t[1]);return
        pair_expr(t[1],dst,other)
        if op=='sqrt':c.sse('66',0x51,dst,dst);return
        if op=='neg':c.frip('66',0x57,dst,struct.pack('<QQ',1<<63,1<<63));return
        rhs=t[2];code=int(FLOAT_OP[op],16)
        if rhs[0]=='reg':c.sse('66',code,dst,rhs[1])
        elif rhs[0]=='const':c.frip('66',code,dst,rhs[1])
        else:pair_expr(rhs,other,dst);c.sse('66',code,dst,other)

    def contains(t,r):
        if t[0]=='reg':return t[1]==r
        return any(contains(v,r) for v in t[1:] if isinstance(v,tuple))

    def inplace(t,r):
        # Writing a destination early is safe if the old value is not
        # referenced, or only used as the leftmost value/leaf operand.
        if not contains(t,r):return True
        if t[0]=='reg':return True
        if t[0] in ('sqrt','neg'):return inplace(t[1],r)
        return inplace(t[1],r) and (not contains(t[2],r) or t[1]==('reg',r))

    m.label(top)
    if p.first:c.statements((p.update,))
    for dest,t in p.groups:
        # Use the state register directly only if the RHS can still see all
        # old operands. Otherwise two dedicated scratch XMMs suffice.
        if inplace(t,dest):pair_expr(t,dest,6)
        else:pair_expr(t,6,7);c.fmove(6,dest)
    if not p.first:c.statements((p.update,))
    c.compare_branch(cond,top,True)
    # Materialize all final scalar slots, preserving exact bits, not values
    # recomputed by a horizontal reduction or an implicit conversion.
    for slot,(r,lane) in p.final:
        if lane:c.fmove(r,7);c.sse('66',0x15,7,7);c.fput(slot,7)
        else:c.fput(slot,r)
    m.jump(end);m.label(slow)
    previous=getattr(c,'_skip_local_lane_simd',False);c._skip_local_lane_simd=True
    try:c.loop(cond,body)
    finally:c._skip_local_lane_simd=previous
    m.label(end);c.hit('local_lane_simd_loops');c.hit('local_lane_simd_operations',p.operations);c.hit('local_lane_simd_width',2)
    return True
