"""Exact forward differences for small counted native arithmetic loops.

Eligible changing values are degree-one/two polynomials in a fresh induction
counter. We prove every original and replacement binary64 step exact on a
bounded dyadic lattice; no fast-math contract, FP tolerance or sampled proof.
A recurrence can have a different sign of zero, so use it only behind
zero-insensitive observations (or a range which excludes zero).
"""
from dataclasses import dataclass, replace
from math import isfinite
from optimizer import children, node, reads, walk, writes
from loop_values import _map
from kernel_ranges import Dy, FULL, MIN, MAX, normalize, align, mulbounds, quot

class Bail(Exception):
    pass

def checked(v):
    bits=max(abs(v.lo),abs(v.hi)).bit_length()
    if bits and (bits>53 or v.q < -1022 or v.q+bits-1>1023): raise Bail
    return v

def dbl(v):
    return checked(v if isinstance(v,Dy) else normalize(*v,0))

def float_lit(x):
    if not isfinite(x):raise Bail
    p,d=x.as_integer_ratio()
    return checked(normalize(p,p,1-d.bit_length()))

@dataclass
class Value:
    expr: object
    bound: object
    degree: int = 0
    dynamic: bool = False
    size: int = 1

class Analysis:
    def __init__(self,budget):self.budget=budget
    def tick(self):
        self.budget[0]-=1
        if self.budget[0]<0:raise Bail
    def expr(self,x,env,probing=False):
        self.tick();op,a=x.op,x.a
        if op=='var':
            if a[0] not in env:raise Bail
            return env[a[0]]
        if op=='int':return Value(x,(a[0],a[0]))
        if op=='float':return Value(x,float_lit(a[0]))
        # Used solely to bound a previously executed load stored in a local.
        # Never use this rule to lift, substitute or delete a memory operation.
        if probing and op=='sys' and x.typ=='i':
            return Value(x,(0,255) if a[0]==2 else FULL,0,True)
        if op=='inline':
            st=a[0].a[0]
            if not st or st[-1].op!='return' or any(s.op not in ('decl','set') for s in st[:-1]):raise Bail
            local=dict(env)
            for s in st[:-1]:
                # Compiler-generated bindings may not modify caller roots.
                if s.a[0] in env:raise Bail
                local[s.a[0]]=self.expr(s.a[-1],local,probing)
            return self.expr(st[-1].a[0],local,probing)
        if op=='cast' and x.typ=='d' and a[1].typ=='i':
            v=self.expr(a[1],env,probing)
            return Value(node(x,'cast','d',v.expr),dbl(v.bound),v.degree,v.dynamic,v.size+1)
        if op=='neg':
            u=self.expr(a[0],env,probing);b=u.bound
            if isinstance(b,Dy):v=checked(normalize(-b.hi,-b.lo,b.q))
            elif b[0]!=MIN:v=(-b[1],-b[0])
            elif not u.degree:v=FULL
            else:raise Bail
            return Value(node(x,op,u.expr),v,u.degree,u.dynamic,u.size+1)
        if op not in ('+','-','*','/','%'):raise Bail
        u=self.expr(a[0],env,probing);w=self.expr(a[1],env,probing)
        size=1+u.size+w.size
        if size>128:raise Bail
        degree=u.degree+w.degree if op=='*' else max(u.degree,w.degree)
        if degree>2:raise Bail
        b,c=u.bound,w.bound
        if x.typ=='i':
            if op in ('/','%'):
                if degree or a[1].op!='int' or a[1].a[0]<=0:raise Bail
                d=a[1].a[0]
                if op=='/':v=(quot(b[0],d),quot(b[1],d))
                else:v=(max(b[0],1-d) if b[0]<0 else 0,min(b[1],d-1) if b[1]>0 else 0)
            else:
                v=(b[0]+c[0],b[1]+c[1]) if op=='+' else ((b[0]-c[1],b[1]-c[0]) if op=='-' else mulbounds(*b,*c))
                if not MIN<=v[0]<=v[1]<=MAX:
                    if degree:raise Bail # wrapping an induction is not polynomial
                    v=FULL
        elif x.typ=='d' and isinstance(b,Dy) and isinstance(c,Dy):
            if op in ('+','-'):
                l,h,m,n,q=align(b,c)
                v=checked(normalize(l+m,h+n,q) if op=='+' else normalize(l-n,h-m,q))
            elif op=='*':
                l,h=mulbounds(b.lo,b.hi,c.lo,c.hi)
                v=checked(normalize(l,h,b.q+c.q))
            elif op=='/' and a[1].op=='float' and c.lo==c.hi and abs(c.lo)==1:
                v=checked(normalize(b.lo,b.hi,b.q-c.q) if c.lo>0 else normalize(-b.hi,-b.lo,b.q-c.q))
            else:raise Bail
        else:raise Bail
        return Value(node(x,op,u.expr,w.expr),v,degree,u.dynamic or w.dynamic,size)

def observes_zero_sign(body,slot):
    """Permit boolean comparisons, numeric casts, and finite literal scales
    immediately inside them; a divisor, store, call, return or print is not
    zero-insensitive. A comparison operand itself must preserve magnitude."""
    def scaled(x):
        if x.op=='var':return x.a[0]==slot
        if x.op=='neg':return scaled(x.a[0])
        return x.op=='*' and ((x.a[1].op=='float' and isfinite(x.a[1].a[0]) and scaled(x.a[0]))
             or (x.a[0].op=='float' and isfinite(x.a[0].a[0]) and scaled(x.a[1])))
    def visit(x):
        if x.op=='var':return x.a[0]==slot
        if x.op=='cast' and x.typ in ('i','b') and scaled(x.a[1]):return False
        if x.op in ('==','!=','<','<=','>','>='):
            return any(not scaled(c) and visit(c) for c in x.a)
        return any(visit(c) for c in children(x))
    return visit(body)

def constant_at(expr,idx,i):
    # These constants were individually proved exact. No identities that move
    # nonliteral work or alter dynamic operand order are used here. A folded
    # zero may differ only in sign; all candidate observations admit that.
    from optimizer import Optimizer
    folder=Optimizer([])
    def rec(x):
        if x.op=='var' and x.a[0]==idx:return node(x,'int',i,typ='i')
        z=_map(x,rec)
        a=tuple(children(z))
        if a and z.op in ('cast','neg','+','-','*','/','%') and all(k.op in ('int','float') for k in a):
            folded=folder.fold(z,a)
            if folded is not None:return folded
        return z
    return rec(expr)

def apply(f,stats,budget):
    from induction_tables import eligible
    if min(budget)<=0:return f
    allnodes=list(walk(f.body))
    if (len(allnodes)>6000 or not any(x.op=='cast' and x.typ=='d' and x.a[1].typ=='i'
            for x in allnodes)):return f
    fresh=max([len(f.args)-1]+[x.a[0] for x in allnodes if x.op in ('decl','set','var')])+1
    A=Analysis(budget)
    def root(x,slot,bound):
        # Cache the range of a value at the assignment, not its computation:
        # re-reading this scalar never duplicates an earlier memory access.
        ty='d' if isinstance(bound,Dy) else 'i'
        return Value(node(x,'var',slot,typ=ty),bound,0,True)
    def var(x,slot):return node(x,'var',slot,typ='d')
    def bind(x,slot,v):return node(x,'decl',slot,'d',v,typ='d')
    def step(x,slot,v):return node(x,'set',slot,v,typ='d')
    def bin(x,op,u,v):return node(x,op,u,v,typ='d')
    def loop(s,shape,outer):
        nonlocal fresh
        idx,n=shape
        cond,b=s.a;changed=writes(b);st=b.a[0]
        # Cheap rejection before any rational/range work on generic filters.
        if not any(q.op=='decl' and q.a[-1].typ=='d' for q in st):return None
        roots={k:v for k,v in outer.items() if k not in changed}
        roots[idx]=Value(node(s,'var',idx,typ='i'),(0,n+2),1)
        counts={}
        for z in walk(b):
            if z.op in ('set','decl'):counts[z.a[0]]=counts.get(z.a[0],0)+1
        removable=set();candidates=[]
        for q in st[:-1]:
            if q.op not in ('decl','set'):
                for k in writes(q):roots.pop(k,None)
                continue
            k=q.a[0]
            try:v=A.expr(q.a[-1],roots)
            except Bail:roots.pop(k,None);continue
            roots[k]=v
            if q.op=='decl':removable.add(id(q))
            if (q.op!='decl' or counts[k]!=1 or q.a[-1].typ!='d' or not isinstance(v.bound,Dy)
              or not v.dynamic or v.degree not in (1,2) or v.size<14):continue
            # P, first difference, second difference, and even the final
            # unobserved update live on this same dyadic lattice. Eight
            # times max|P| safely bounds all startup/intermediate sums.
            r=v.bound;m=max(abs(r.lo),abs(r.hi))
            try:checked(Dy(-8*m,8*m,r.q))
            except Bail:continue
            if r.lo<=0<=r.hi and observes_zero_sign(b,k):continue
            candidates.append((q,k,v))
        if not candidates:return None
        # Do not multiply setup work by lifting values that simply feed a
        # later recurrence: prefer most expensive user-visible terminal terms.
        candidates.sort(key=lambda a:-a[2].size)
        candidates=candidates[:min(3,budget[1])]
        if not candidates:return None
        prefix=[];updates=[];subst={}
        for q,k,v in candidates:
            state,delta,p1,dd=range(fresh,fresh+4);fresh+=4
            p=lambda j:constant_at(v.expr,idx,j)
            prefix.extend([bind(q,state,p(0)),bind(q,p1,p(1)),bind(q,delta,bin(q,'-',var(q,p1),var(q,state)))])
            if v.degree==2:prefix.append(bind(q,dd,bin(q,'-',bin(q,'-',p(2),var(q,p1)),var(q,delta))))
            subst[id(q)]=bind(q,k,var(q,state))
            updates.append(step(q,state,bin(q,'+',var(q,state),var(q,delta))))
            if v.degree==2:updates.append(step(q,delta,bin(q,'+',var(q,delta),var(q,dd))))
        body=[subst.get(id(q),q) for q in st[:-1]]+updates+[st[-1]]
        # Drop only top-level definitions whose entire original RHS passed
        # the pure/exact proof. Never remove calls, loads, observable casts,
        # assignments or a definition somebody outside the loop can observe.
        for _ in range(16):
            active=set().union(*(reads(q) for q in body));new=[q for q in body if id(q) not in removable or q.a[0] in active or counts.get(q.a[0],0)!=1]
            if len(new)==len(body):break
            body=new
        budget[1]-=len(candidates)
        stats['exact_polynomial_loops']=stats.get('exact_polynomial_loops',0)+1
        stats['exact_polynomial_values']=stats.get('exact_polynomial_values',0)+len(candidates)
        stats['exact_polynomial_quadratics']=stats.get('exact_polynomial_quadratics',0)+sum(v.degree==2 for _,_,v in candidates)
        return (*prefix,node(s,'while',cond,node(b,'block',tuple(body))))
    def visit(b,outer):
        if b.op!='block':return b
        env=outer.copy();out=[];change=False;prev=None
        for s in b.a[0]:
            if budget[0]<=0 or budget[1]<=0:out.append(s);continue
            a=s.a;z=s
            # Block-valued calls have their own return continuation. Enter a
            # nested loop there without exporting any of its local facts.
            def inner(x):
                if x.op=='inline':
                    inner_block=x.a[0]
                    prior={k:v for k,v in env.items() if k not in writes(inner_block)}
                    transformed=visit(inner_block,prior)
                    return x if transformed is inner_block else node(x,'inline',transformed)
                return _map(x,inner)
            if s.op in ('decl','set','return','print','callstmt'):
                z=_map(s,inner)
            if s.op in ('decl','set'):
                try:
                    env[a[0]]=root(s,a[0],A.expr(a[-1],env,True).bound)
                except Bail:env.pop(a[0],None)
            elif s.op=='while':
                shape=eligible(prev,s)
                repl=loop(s,shape,env) if shape else None
                if repl:out.extend(repl);change=True
                else:
                    sb=visit(a[1],{k:v for k,v in env.items() if k not in writes(a[1])})
                    if sb is not a[1]:z=node(s,'while',a[0],sb)
                for k in writes(s):env.pop(k,None)
                if repl:prev=s;continue
            elif s.op=='if':
                yes=visit(a[1],env);no=visit(a[2],env)
                if yes is not a[1] or no is not a[2]:z=node(s,'if',a[0],yes,no)
                for k in writes(s):env.pop(k,None)
            elif s.op=='block':
                z=visit(s,env)
                for k in writes(s):env.pop(k,None)
            change|=z is not s;out.append(z);prev=s
        return node(b,'block',tuple(out)) if change else b
    initial={i:root(f.body,i,FULL) for i,t in enumerate(f.args) if t=='i'}
    b=visit(f.body,initial)
    return f if b is f.body else replace(f,body=b)
