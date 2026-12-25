"""Conservative scalar ranges and guarded affine loop spans for compact Wasm.

Intervals describe values on successful evaluation; possible NaNs are kept
separate, and a trapping conversion is not removed by the analysis. An
unknown proof is never turned into a check omission. Source/packed input
uses the same checked AST and no trusted loop markers.
"""
from collections import Counter
from dataclasses import dataclass
import math
from itertools import islice
import niral as nr

MIN_I=-(1<<63)
MAX_I=(1<<63)-1
MAX_TRIPS=1<<26
MAX_COEFF=(1<<31)-1

@dataclass(frozen=True)
class Range:
    lo: int|float
    hi: int|float
    nan: bool=False

def top(t):
    if t=='i':return Range(MIN_I,MAX_I)
    if t=='d':return Range(-math.inf,math.inf,True)
    if t=='b':return Range(0,1)
    return None

def join(a,b):
    if a is None or b is None:return None
    return Range(min(a.lo,b.lo),max(a.hi,b.hi),a.nan or b.nan)

def i_range(lo,hi):
    return Range(lo,hi) if MIN_I<=lo<=hi<=MAX_I else top('i')

def trunc_div(x,y):
    return abs(x)//y*(-1 if x<0 else 1)

def numeric(op,t,a,b):
    if a is None or b is None:return top(t)
    if t=='i':
        if op=='+':return i_range(a.lo+b.lo,a.hi+b.hi)
        if op=='-':return i_range(a.lo-b.hi,a.hi-b.lo)
        if op=='*':
            vals=[x*y for x in (a.lo,a.hi) for y in (b.lo,b.hi)]
            return i_range(min(vals),max(vals))
        if b.lo==b.hi and b.lo>0:
            if op=='/':return i_range(trunc_div(a.lo,b.lo),trunc_div(a.hi,b.lo))
            if op=='%':return i_range(0 if a.lo>=0 else 1-b.lo,b.lo-1)
    if t=='d' and op in ('+','-','*') and all(math.isfinite(v) for v in (a.lo,a.hi,b.lo,b.hi)):
        if op=='+':vals=[a.lo+b.lo,a.hi+b.hi]
        elif op=='-':vals=[a.lo-b.hi,a.hi-b.lo]
        else:vals=[x*y for x in (a.lo,a.hi) for y in (b.lo,b.hi)]
        # Finite endpoint arithmetic is monotone for +,- and bilinear for *.
        # Do not infer across infinities, overflow, or possible new NaNs.
        if all(math.isfinite(v) for v in vals):return Range(min(vals),max(vals),a.nan or b.nan)
    return top(t)

class Analyzer:
    def __init__(self,functions,fixed):
        self.fs={f.id:f for f in functions};self.fixed=fixed;self.summaries={};self.active=set()
        self.ranges={};self.plans={}
        for f in functions:self.summary(f.id)
        for f in functions:
            plans={}
            for x in nr.walk(f.body):
                if len(plans)>=16:break
                p=loop_plan(x,self.ranges.get(f.id,{}),fixed.get(f.id,{}))
                if p:plans[id(x)]=p
            self.plans[f.id]=plans
    def summary(self,fid):
        f=self.fs.get(fid)
        if f is None:return None
        if fid in self.summaries:return self.summaries[fid]
        # Avoid recursion/huge call graphs. Unknown summaries are safe.
        if fid in self.active or len(self.active)>=32:return top(f.ret)
        self.active.add(fid)
        visitor=Visit(self,f,self.fixed.get(fid,{}))
        env={i:top(t) for i,t in enumerate(f.args)}
        if f.body.op=='block':visitor.block(f.body,env)
        else:visitor.returns.append(visitor.expr(f.body,env))
        r=visitor.returns[0] if visitor.returns else top(f.ret)
        for q in visitor.returns[1:]:r=join(r,q)
        self.active.remove(fid);self.summaries[fid]=r;self.ranges[fid]=visitor.ranges
        return r

class Visit:
    def __init__(self,owner,f,fixed):
        self.owner=owner;self.f=f;self.fixed=fixed;self.ranges={};self.returns=[]
    def remember(self,x,v):
        if id(x) in self.ranges:v=join(self.ranges[id(x)],v)
        self.ranges[id(x)]=v;return v
    def expr(self,x,env):
        op,a=x.op,x.a;t=x.typ
        if op in ('int','float','bool'):v=Range(a[0],a[0])
        elif op=='var':v=env.get(a[0])
        elif op=='length':
            self.expr(a[0],env);stride=self.fixed.get(a[0].a[0],0);v=Range(0,(64<<20)>>stride)
        elif op=='element':
            self.expr(a[0],env);self.expr(a[1],env)
            stride=self.fixed.get(a[0].a[0])
            v=Range(0,255 if stride==0 else 0xffffffff) if t=='i' and stride in (0,2) else top(t)
        elif op=='call':
            for arg in a[1]:self.expr(arg,env)
            # Unresolved browser/print imports have no proof.
            v=self.owner.summary(a[0]) if a[0] in self.owner.fs else top(t)
        elif op=='cast':
            dest,q=a;r=self.expr(q,env)
            v=top(t)
            if dest==q.typ:v=r
            elif dest=='i' and q.typ=='b':v=Range(0,1)
            elif dest=='d' and q.typ in ('i','b') and r is not None:
                v=Range(float(r.lo),float(r.hi))
            elif dest=='i' and q.typ=='d' and r is not None and math.isfinite(r.lo) and math.isfinite(r.hi):
                # NaN traps, as do out-of-range inputs. Narrow only when
                # all non-NaN endpoints are representable after truncation.
                v=i_range(math.trunc(r.lo),math.trunc(r.hi))
        elif op=='neg':
            r=self.expr(a[0],env);v=top(t)
            if r is not None:
                v=i_range(-r.hi,-r.lo) if t=='i' else Range(-r.hi,-r.lo,r.nan)
        elif op in ('sqrt','not'):
            self.expr(a[0],env);v=top(t)
        elif op in nr.BIN:
            l=self.expr(a[0],env);r=self.expr(a[1],env)
            v=numeric(op,t,l,r) if t in ('i','d') else top(t)
        else:v=top(t)
        return self.remember(x,v)
    def refine(self,cond,env,truth):
        op,a=cond.op,cond.a
        if op not in ('<','<=','>','>='):return
        x,y=a
        if x.op!='var' and y.op=='var':
            x,y=y,x;op={'<':'>','>':'<','<=':'>=','>=':'<='}[op]
        if x.op!='var' or x.typ not in ('i','d'):return
        r=env.get(x.a[0]);bound=self.ranges.get(id(y))
        if r is None or bound is None or bound.nan or bound.lo!=bound.hi:return
        c=bound.lo
        if not math.isfinite(c):return
        if not truth:op={'<':'>=','>':'<=','<=':'>','>=':'<'}[op]
        # Inclusive float endpoints are conservative, including signed zeros.
        lo,hi=r.lo,r.hi
        if op in ('<','<='):hi=min(hi,c-(1 if x.typ=='i' and op=='<' else 0))
        else:lo=max(lo,c+(1 if x.typ=='i' and op=='>' else 0))
        # Impossible numeric branch may still contain NaN; keep top rather
        # than depending on reachability reasoning.
        if lo<=hi:env[x.a[0]]=Range(lo,hi,r.nan and not truth)
    def block(self,x,outer):
        env=dict(outer)
        for s in x.a[0]:
            op,a=s.op,s.a
            if op in ('decl','set'):env[a[0]]=self.expr(a[-1],env)
            elif op=='element_set':
                for q in a:self.expr(q,env)
            elif op in ('print','callstmt'):self.expr(a[0],env)
            elif op=='return':
                self.returns.append(self.expr(a[0],env));return None
            elif op=='block':
                result=self.block(s,env)
                if result is None:return None
                env=result
            elif op=='if':
                self.expr(a[0],env);yes,no=dict(env),dict(env)
                self.refine(a[0],yes,True);self.refine(a[0],no,False)
                yes=self.block(a[1],yes);no=self.block(a[2],no)
                if yes is None and no is None:return None
                if yes is None or no is None:env=yes if no is None else no
                else:env={k:join(yes.get(k),no.get(k)) for k in env}
            elif op=='while':
                # Fixed point by widening every assigned outer scalar to top.
                # This includes nested scopes conservatively.
                for z in nr.walk(a[1]):
                    if z.op=='set' and z.a[0] in env:env[z.a[0]]=top(z.a[1].typ)
                self.expr(a[0],env)
                self.block(a[1],env)
        return {k:env[k] for k in outer}

@dataclass
class Plan:
    loop: object
    limit: int
    # A tuple (array slot, slope, intercept) denotes one checked endpoint.
    endpoints: set
    sites: set

def loop_plan(x,ranges,fixed):
    if x.op!='block' or len(x.a[0])!=3:return None
    init,limit,loop=x.a[0]
    if init.op!='decl' or limit.op!='decl' or loop.op!='while':return None
    ctr,lim=init.a[0],limit.a[0]
    if ctr==lim or init.a[-1].op!='int' or init.a[-1].a!=(0,) or limit.typ!='i':return None
    test,body=loop.a
    def var(z,k):return z.op=='var' and z.a==(k,)
    if test.op!='<' or not var(test.a[0],ctr) or not var(test.a[1],lim):return None
    if len(body.a[0])!=3:return None
    copy,inc,user=body.a[0]
    if copy.op!='decl' or inc.op!='set' or user.op!='block':return None
    j=copy.a[0]
    if j in (ctr,lim) or not var(copy.a[-1],ctr) or inc.a[0]!=ctr:return None
    plus=inc.a[1]
    if plus.op!='+' or not var(plus.a[0],ctr) or plus.a[1].op!='int' or plus.a[1].a!=(1,):return None
    nodes=list(islice(nr.walk(user),257))
    if len(nodes)>256 or any(z.op=='while' for z in nodes):return None
    decls=Counter(z.a[0] for z in nodes if z.op=='decl')
    writes={z.a[0] for z in nodes if z.op=='set'}
    if {ctr,lim,j}&(decls.keys()|writes):return None
    alias={z.a[0]:z.a[-1] for z in nodes if z.op=='decl' and z.typ=='i' and decls[z.a[0]]==1 and z.a[0] not in writes}
    memo={}
    def affine(v,seen=frozenset()):
        if id(v) in memo:return memo[id(v)]
        value=derive(v,seen)
        memo[id(v)]=value
        return value
    def derive(v,seen):
        if len(seen)>24:return None
        if v.op=='int':result=(0,v.a[0])
        elif v.op=='var':
            k=v.a[0]
            if k==j:result=(1,0)
            elif k in alias and k not in seen:return affine(alias[k],seen|{k})
            else:return None
        elif v.op in ('+','-','*'):
            a,b=(affine(q,seen) for q in v.a)
            if a is None or b is None:return None
            if v.op=='+':result=(a[0]+b[0],a[1]+b[1])
            elif v.op=='-':result=(a[0]-b[0],a[1]-b[1])
            elif a[0]==0:result=(a[1]*b[0],a[1]*b[1])
            elif b[0]==0:result=(b[1]*a[0],b[1]*a[1])
            else:return None
        else:return None
        return result if max(map(abs,result))<=MAX_COEFF else None
    sites=set();endpoints=set()
    for z in nodes:
        if z.op not in ('element','element_set'):continue
        h,idx=z.a[:2];slot=h.a[0]
        if slot not in fixed:continue
        af=affine(idx)
        if af is not None:
            a,b=af
            # Check both j=0 and j=limit-1. With <= MAX_TRIPS and
            # bounded coefficients, endpoint arithmetic cannot overflow i64.
            ends={(slot,0,b),(slot,a,b)}
        else:
            r=ranges.get(id(idx))
            if r is None or r.lo<0 or r.hi>=MAX_TRIPS:continue
            ends={(slot,0,r.lo),(slot,0,r.hi)}
        endpoints.update(ends);sites.add((slot,id(idx)))
        if len(endpoints)>48:return None
    return Plan(loop,lim,endpoints,sites) if sites else None
