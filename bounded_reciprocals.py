"""Exact short reciprocal multiplication for proven bounded i64 dividends.

No new integer semantics or wire operation. A mathematical plan is used
only when a compile-time interval proves every input in the interval is
handled by the low multiplication, shift and optional signed correction.
"""
from dataclasses import dataclass, replace
from functools import lru_cache
from copy import copy
import struct

from optimizer import RangeAnalysis, INT_MIN, INT_MAX, UNKNOWN, walk, writes

U64_MAX=(1<<64)-1
I32_MAX=(1<<31)-1


@dataclass(frozen=True)
class Reciprocal:
    divisor:int
    multiplier:int
    shift:int
    signed:bool
    # Multiplier zero denotes the proved |n| < divisor case.


@lru_cache(maxsize=4096)
def plan(divisor,lo,hi):
    """Prove truncating division for the entire closed signed interval.

    For a = q*d+r (0<=a<=B), scale=2**s, m=ceil(scale/d),
    e=m*d-scale, a*m=q*scale+q*e+r*m. The maximum residual is
    at either the last full quotient bucket or the final partial bucket.
    It must be strictly below scale; also prove the full product fits
    the chosen low64 multiplication. For negative a and e>0, the
    signed product has fractional residue strictly between 0 and scale,
    so SAR gives -q-1 and adding sign(a) gives the truncated -q.
    """
    if not (INT_MIN<=lo<=hi<=INT_MAX and 1<divisor<=INT_MAX):
        return None
    # Existing exact shifts/masks are already cheaper for powers of two.
    if divisor&(divisor-1)==0:return None
    upper=max(abs(lo),abs(hi)) if lo<0 else hi
    signed=lo<0
    if upper<divisor:return Reciprocal(divisor,0,0,signed)
    if divisor>I32_MAX:return None
    qmax,rmax=divmod(upper,divisor)
    max_product=INT_MAX if signed else U64_MAX
    for shift in range(1,64):
        scale=1<<shift
        m=(scale+divisor-1)//divisor
        if m>I32_MAX or upper*m>max_product:
            break
        extra=m*divisor-scale
        if signed and not extra:continue
        # Full buckets increase monotonically with q; the final bucket
        # may not contain its full divisor-1 remainder.
        residual=qmax*extra+rmax*m
        if qmax:residual=max(residual,(qmax-1)*extra+(divisor-1)*m)
        if residual<scale:return Reciprocal(divisor,m,shift,signed)
    return None


def _range(x,env):
    if x.typ!='i':return None
    if x.op=='int':return x.a[0],x.a[0]
    if x.op=='var':return env.get(x.a[0],UNKNOWN)
    return None


REVERSE={'<':'>','<=':'>=','>':'<','>=':'<='}


def counted_range(condition,body,incoming):
    """Prove an induction invariant at every loop header, including exit.

    The counter must have exactly one direct, unconditional fixed-step
    update on any continuing body execution. Nested writes, redeclarations,
    changing bounds and unproved final-step overflow all reject the proof.
    """
    if condition.op not in REVERSE:return None
    changed=writes(body)
    lhs,rhs=condition.a
    for counter,bound,relation in ((lhs,rhs,condition.op),(rhs,lhs,REVERSE[condition.op])):
        if counter.op!='var' or counter.typ!='i' or bound.typ!='i':continue
        slot=counter.a[0]
        if bound.op not in ('int','var') or bound.op=='var' and bound.a[0] in changed:continue
        start=incoming.get(slot,UNKNOWN)
        if start==UNKNOWN:continue
        limit=_range(bound,incoming)
        if limit is None:continue
        stores=[s for s in body.a[0] if s.op=='set' and s.a[0]==slot]
        if len(stores)!=1 or sum(n.op in ('set','decl') and n.a[0]==slot for n in walk(body))!=1:
            continue
        value=stores[0].a[1]
        if value.typ!='i' or value.op not in ('+','-'):continue
        l,r=value.a
        if l.op=='var' and l.a[0]==slot and r.op=='int':
            step=r.a[0] if value.op=='+' else -r.a[0]
        elif value.op=='+' and r.op=='var' and r.a[0]==slot and l.op=='int':
            step=l.a[0]
        else:continue
        if not INT_MIN<=step<=INT_MAX or not step:continue
        if relation in ('<','<=') and step>0:
            entry_max=limit[1]-(relation=='<')
            if entry_max<INT_MIN or start[0]>entry_max or entry_max+step>INT_MAX:continue
            return slot,(start[0],max(start[1],entry_max+step))
        if relation in ('>','>=') and step<0:
            entry_min=limit[0]+(relation=='>')
            if entry_min>INT_MAX or start[1]<entry_min or entry_min+step<INT_MIN:continue
            return slot,(min(start[0],entry_min+step),start[1])
    return None


class Analysis(RangeAnalysis):
    def __init__(self,report):
        # The original modulo-invariant analysis may be used in the new
        # proof, but its old counters and _range annotations stay unchanged.
        super().__init__({})
        self.native_report=report
        self.plans=0

    def record(self,x,b,subs):
        if x.op not in ('/','%') or x.a[1].op!='int':return
        d=x.a[1].a[0]
        if d<=1:return
        # Keep the old specialized bounded Mersenne fold when it already
        # applied. The new proof need not replace a cheaper no-multiply path.
        old=getattr(x.a[0],'_range',None);k=d.bit_length()
        if x.op=='%' and old is not None and old[0]>=0 and d==(1<<k)-1 and k<=31 and old[1]>>k<d:return
        p=plan(d,*subs[0])
        if p is not None:
            x._bounded_reciprocal=p
            self.plans+=1

    def expr(self,x,env,annotate=True):
        if x.op=='inline':
            # An inlined call owns its writable virtual locals. A caller
            # scalar may be aliased only for read-only arguments. Do not
            # propagate any inline-body writes to the surrounding state.
            if annotate:
                changed=writes(x.a[0])
                self.block(x.a[0],{k:v for k,v in env.items() if k not in changed})
            return UNKNOWN
        return super().expr(x,env,annotate)

    def positive_guard(self,cond,env):
        # Narrow each side of simple integer comparisons using the other
        # side's *incoming* interval. No calls/array reads are speculated.
        env=dict(env)
        if cond.op not in (*REVERSE,'=='):return env
        l,r=cond.a
        a,b=_range(l,env),_range(r,env)
        if a is None or b is None:return env
        op=cond.op
        if op in ('>','>='):
            l,r,a,b=r,l,b,a;op=REVERSE[op]
        if op=='==':
            low,high=max(a[0],b[0]),min(a[1],b[1])
            bounds=((low,high),(low,high))
        else:
            strict=op=='<'
            bounds=((a[0],min(a[1],b[1]-strict)),(max(b[0],a[0]+strict),b[1]))
        for x,interval in zip((l,r),bounds):
            if x.op=='var' and INT_MIN<=interval[0]<=interval[1]<=INT_MAX:
                env[x.a[0]]=interval
        return env

    def loop_env(self,cond,body,env):
        stable=super().loop_env(cond,body,env)
        proof=counted_range(cond,body,env)
        if proof is not None:
            slot,bounds=proof
            stable[slot]=bounds
            self.native_report['bounded_inductions_proven']=self.native_report.get('bounded_inductions_proven',0)+1
        return stable


def annotate(f,report):
    if not any(n.op in ('/','%') and n.typ=='i' and n.a[1].op=='int'
               and n.a[1].a[0]>1 and n.a[1].a[0]&(n.a[1].a[0]-1)
               for n in walk(f.body)):
        return f
    # Every occurrence owns its proof metadata after cloning; preserve all
    # previously established metadata (range, typed inlining, reductions).
    def clone(x):
        def cv(v):
            if hasattr(v,'op'):return clone(v)
            if isinstance(v,tuple):return tuple(cv(q) for q in v)
            return v
        y=copy(x);y.a=tuple(cv(a) for a in x.a);return y
    body=clone(f.body);analysis=Analysis(report)
    env={i:UNKNOWN for i,t in enumerate(f.args) if t=='i'}
    if body.op=='block':analysis.block(body,env)
    else:analysis.expr(body,env)
    if not analysis.plans:return f
    report['bounded_reciprocal_proofs']=report.get('bounded_reciprocal_proofs',0)+analysis.plans
    return replace(f,body=body)


def _regop(c,opcode,dst,src):
    c.m.raw(bytes((0x48|(4 if dst>=8 else 0)|(1 if src>=8 else 0),opcode,0xc0|((dst&7)<<3)|(src&7))))


def _mul(c,dst,src,value):
    short=-128<=value<=127
    _regop(c,0x6b if short else 0x69,dst,src)
    c.m.raw(struct.pack('<b',value) if short else struct.pack('<i',value))


def _shift(c,reg,amount,signed=False):
    c.m.raw(bytes((0x48|(1 if reg>=8 else 0),0xc1,0xc0|((7 if signed else 5)<<3)|(reg&7),amount)))


def mark(c,p):
    c.hit('strength_reductions')
    c.hit('bounded_reciprocal_operations')
    if not p.signed:c.hit('range_strength_reductions')
    else:c.hit('bounded_signed_reciprocals')


def emit(c,p,remainder,dst=0,scratch=1,sign=2):
    """Emit a plan after dst contains the original computed dividend."""
    if not p.multiplier:
        if not remainder:
            # XOR r32,r32 zero-extends the full i64, including high regs.
            if dst>=8:c.m.raw(bytes((0x45,)))
            c.m.raw(bytes((0x31,0xc0|((dst&7)<<3)|(dst&7))))
        mark(c,p);return
    q=scratch if remainder else dst
    if p.signed:
        correction=sign if remainder else scratch
        c.move_reg(dst,correction);_shift(c,correction,63)
    _mul(c,q,dst,p.multiplier)
    _shift(c,q,p.shift,p.signed)
    if p.signed:_regop(c,0x03,q,correction)
    if remainder:
        _mul(c,q,q,p.divisor)
        _regop(c,0x2b,dst,q)
    mark(c,p)
