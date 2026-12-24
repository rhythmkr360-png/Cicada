"""Small exact induction-only expressions can be compiled as read-only tables.

A candidate is a proved 0..N-1 local induction, not an arbitrary index.
All symbolic operations use signed-i64 or rational arithmetic. The abstract
binary64 values retain *both* possible zero signs if rounding could matter.
Only finite, exact, non-subnormal results with a unique bit pattern can be
materialized. The original operations that remain dynamic keep their order.
"""
from dataclasses import dataclass, replace
from fractions import Fraction
from math import copysign, isfinite
from struct import pack
from sys import float_info
from optimizer import node, walk, reads, writes, wrap
from loop_values import _map

class Unknown(Exception): pass
class Limit(Exception): pass

@dataclass(frozen=True)
class D:
    q: Fraction
    zero: int = 0  # bit 1: positive zero, bit 2: negative zero
    def signs(self):
        return self.zero or (2 if self.q < 0 else 1)

def exact(q,zero=1):
    if not q:return D(Fraction(0),zero)
    try:v=float(q)
    except OverflowError:raise Unknown from None
    if not isfinite(v) or abs(v)<float_info.min or Fraction(v)!=q:raise Unknown
    return D(q)

def literal(x):
    if x.op=='int':return x.a[0]
    v=x.a[0]
    if not isfinite(v):raise Unknown
    return exact(Fraction(v),2 if copysign(1.,v)<0 else 1)

def signs(mask):return [b for b in (0,1) if mask & 1<<b]
def swap(mask):return ((mask&1)<<1)|((mask&2)>>1)

def operation(op,a,b,identical):
    if isinstance(a,int):
        if op=='+':return wrap(a+b)
        if op=='-':return wrap(a-b)
        if op=='*':return wrap(a*b)
        raise Unknown
    if op in ('+','-'):
        v=a.q+(b.q if op=='+' else -b.q)
        z=1
        if not v:
            if a.q or b.q:z=3  # exact nonzero cancellation: -0 only when rounding down
            else:
                m=b.zero if op=='+' else swap(b.zero)
                z=0
                for i in signs(a.zero):
                    for j in signs(m):z|=(1<<i) if i==j else 3
        return exact(v,z)
    if op=='/' and not b.q:raise Unknown
    if op not in ('*','/'):raise Unknown
    v=a.q*b.q if op=='*' else a.q/b.q
    z=1
    if not v:
        if identical and op=='*':z=1
        else:
            z=0
            for i in signs(a.signs()):
                for j in signs(b.signs()):z|=1<<(i^j)
    return exact(v,z)

@dataclass
class Series:
    data: tuple
    dep: bool
    ops: int

def eligible(prev,loop):
    if prev is None or prev.op!='decl' or prev.a[-1].op!='int' or prev.a[-1].a[0]!=0:return None
    cond,body=loop.a
    if cond.op!='<' or cond.a[0].op!='var' or cond.a[1].op!='int':return None
    idx,n=cond.a[0].a[0],cond.a[1].a[0]
    if idx!=prev.a[0] or not 8<=n<=64 or not body.a[0]:return None
    end=body.a[0][-1]
    if end.op!='set' or end.a[0]!=idx or end.a[-1].op!='+':return None
    left,right=end.a[-1].a
    if not (left.op=='var' and left.a[0]==idx and right.op=='int' and right.a[0]==1):return None
    xs=[x for s in body.a[0][:-1] for x in walk(s)]
    if (len(xs)>500 or n*len(xs)>18000
        or any(x.op=='while' or x.op in ('decl','set') and x.a[0]==idx for x in xs)
        or sum(x.op in ('+','-','*','/') and x.typ=='d' for x in xs)<4):return None
    return idx,n

class Trial:
    def __init__(self,idx,n,template,budget):
        self.idx,self.n=idx,n
        self.index=node(template,'var',idx,typ='i')
        self.remove={}  # keep references: object identity cannot be recycled within this trial
        self.fuel=budget
    def charge(self):
        self.fuel[1]-=self.n
        if self.fuel[1]<0:raise Limit
    def material(self,expr,v):
        if v is None or not v.dep or v.ops<3 or expr.typ!='d':return expr
        if any(d.zero==3 for d in v.data):return expr
        blob=b''.join(pack('<d',-0. if d.zero==2 else float(d.q)) for d in v.data)
        return node(expr,'induction_lut',self.index,blob)
    def exp(self,x,env):
        op,a=x.op,x.a
        if op in ('int','float'):
            try:v=literal(x)
            except Unknown:return x,None
            return x,Series((v,)*self.n,False,0)
        if op=='var':return x,env.get(a[0])
        if op=='inline':
            stmts=x.a[0].a[0]
            if not stmts or stmts[-1].op!='return' or not all(s.op in ('decl','set') for s in stmts[:-1]):return x,None
            # A function-local inline must not write any of the caller's tracked slots.
            if any(s.a[0] in env for s in stmts[:-1]):return x,None
            inside=env.copy();out=[self.st(s,inside) for s in stmts[:-1]]
            val,r=self.exp(stmts[-1].a[0],inside)
            out.append(node(stmts[-1],'return',self.material(val,r)))
            # Don't replace the whole inline: its arguments, including unused
            # and effectful ones, still must be evaluated in source order.
            return node(x,'inline',node(x.a[0],'block',tuple(out))),None
        if op=='cast':
            y,v=self.exp(a[1],env);raw=node(x,op,a[0],self.material(y,v))
            if v is None or x.typ!='d' or a[1].typ!='i':return raw,None
            self.charge()
            try:values=tuple(exact(Fraction(z)) for z in v.data)
            except Unknown:return raw,None
            return raw,Series(values,v.dep,v.ops+1)
        if op in ('+','-','*','/') and x.typ in ('i','d'):
            l,v=self.exp(a[0],env);r,w=self.exp(a[1],env)
            raw=node(x,op,self.material(l,v),self.material(r,w))
            if v is None or w is None:return raw,None
            self.charge()
            try:values=tuple(operation(op,i,j,v is w) for i,j in zip(v.data,w.data))
            except Unknown:return raw,None
            return raw,Series(values,v.dep or w.dep,min(30,v.ops+w.ops+1))
        # Nonarithmetic calls, casts, comparisons, stores, etc. stay in their
        # original slots. Only rewrite their arguments; never treat them as pure.
        return _map(x,lambda z:self.use(z,env)),None
    def use(self,x,env):
        r,s=self.exp(x,env);return self.material(r,s)
    def st(self,s,env):
        op,a=s.op,s.a
        if op in ('decl','set'):
            val,v=self.exp(a[-1],env);out=node(s,op,*a[:-1],self.material(val,v))
            if v is None:env.pop(a[0],None)
            else:
                env[a[0]]=v
                if op=='decl':self.remove[id(out)]=out
            return out
        if op=='if':
            cond=self.use(a[0],env)
            yes=self.block(a[1],env.copy());no=self.block(a[2],env.copy())
            for z in writes(a[1])|writes(a[2]):env.pop(z,None)
            return node(s,op,cond,yes,no)
        if op=='block':
            b=self.block(s,env.copy())
            for z in writes(s):env.pop(z,None)
            return b
        return _map(s,lambda z:self.use(z,env))
    def block(self,b,env):return node(b,'block',tuple(self.st(s,env) for s in b.a[0]))
    def prune(self,b):
        # Only discard loop-local declarations of total, exact, classified
        # expressions. Keep every assignment, branch, buffer access, call, etc.
        # Count every use (also in nested inlines) before removing a declaration.
        for _ in range(16):
            used=reads(b)|{x.a[0] for x in walk(b) if x.op=='set'}
            removed=False
            def prune(x):
                nonlocal removed
                if x.op=='block':
                    out=[]
                    for s in x.a[0]:
                        if s.op=='decl' and id(s) in self.remove and s.a[0] not in used:
                            removed=True
                        else:out.append(prune(s))
                    if all(i is j for i,j in zip(out,x.a[0])) and len(out)==len(x.a[0]):return x
                    return node(x,'block',tuple(out))
                return _map(x,prune)
            b=prune(b)
            if not removed:break
        return b
    def loop(self,loop):
        cond,b=loop.a
        b=self.block(b,{self.idx:Series(tuple(range(self.n)),True,0)})
        b=self.prune(b)
        luts=[x for x in walk(b) if x.op=='induction_lut']
        bs={x.a[1] for x in luts}
        if not 2<=len(bs)<=6:return None
        return node(loop,'while',cond,b),bs,len(luts)

def apply(f,stats,budget):
    if min(budget)<=0:return f
    nodes=list(walk(f.body))
    if (len(nodes)>6000 or not any(x.op=='while' for x in nodes)
            or not any(x.op=='cast' and x.typ=='d' and x.a[1].typ=='i' for x in nodes)):
        return f
    def visit(x):
        if x.op!='block':return _map(x,visit)
        out=[];prev=None;changed=False
        for s in x.a[0]:
            y=s
            if s.op=='while' and min(budget)>0:
                shape=eligible(prev,s)
                if shape:
                    try:result=Trial(*shape,s,budget).loop(s)
                    except Limit:result=None
                    if result is not None:
                        alternative,bs,count=result;space=sum(map(len,bs))
                        if space<=budget[0]:
                            budget[0]-=space;y=alternative
                            for k,v in [('induction_table_loops',1),('induction_table_sites',count),('induction_table_data_bytes',space)]:
                                stats[k]=stats.get(k,0)+v
            if y is s:y=_map(s,visit)
            changed|=y is not s;out.append(y);prev=s
        return node(x,'block',tuple(out)) if changed else x
    b=visit(f.body)
    return f if b is f.body else replace(f,body=b)
