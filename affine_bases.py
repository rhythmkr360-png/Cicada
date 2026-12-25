"""Share repeated exact i64 affine bases in bounded hot straight-line regions."""
from collections import defaultdict
from dataclasses import replace
from itertools import islice
from optimizer import node, wrap, walk, writes, reads, children
from loop_values import _map


def affine(x, depth=0):
    if depth>24 or x.typ!='i':return None
    op,a=x.op,x.a
    if op=='int':return {},a[0],0
    if op=='var':return {a[0]:1},0,0
    if op not in ('+','-','*','neg'):return None
    l=affine(a[0],depth+1)
    if l is None:return None
    terms,off,cost=l
    if op=='neg':return {k:wrap(-v) for k,v in terms.items()},wrap(-off),cost+1
    r=affine(a[1],depth+1)
    if r is None:return None
    rhs,b,c2=r
    if op=='*':
        if terms and rhs:return None
        if rhs:terms,rhs,off,b=rhs,terms,b,off
        return {k:wrap(v*b) for k,v in terms.items() if wrap(v*b)},wrap(off*b),cost+c2+1
    sign=-1 if op=='-' else 1
    for k,v in rhs.items():terms[k]=wrap(terms.get(k,0)+sign*v)
    terms={k:v for k,v in terms.items() if v}
    if len(terms)>4:return None
    return terms,wrap(off+sign*b),cost+c2+1


def eligible(x, changed):
    # Do not read a local at block entry if it is declared or modified in
    # any part of that block. Even disjoint reuse of a logical ID rules it out.
    p=affine(x)
    if p is None:return None
    terms,off,cost=p
    if not terms or terms.keys()&changed:return None
    k=tuple(sorted(terms.items()))
    basecost=len(k)-1+sum(v!=1 for _,v in k)
    if basecost<2:return None
    if not -(1<<31)<=off<(1<<31):return None
    if any(not -(1<<31)<v<(1<<31) for v in terms.values()):return None
    return k,off,cost,basecost


def apply(f,stats,budget):
    n=list(islice(walk(f.body),8001))
    if len(n)>8000 or not any(x.op=='while' for x in n):return f
    nextid=max(set(range(len(f.args)))|reads(f.body)|writes(f.body),default=-1)+1
    def region(x):
        nonlocal nextid
        if budget[0]<=0 or budget[1]<=0:return x
        if x.op!='block' or len(x.a[0])<2:return x
        ns=list(islice(walk(x),1025))
        if len(ns)>1024 or len(ns)>budget[1]:return x
        budget[1]-=len(ns)
        # A conventional induction update at the tail does not invalidate
        # a prefix computation. Leave it completely outside this region.
        prefix=list(x.a[0]);suffix=[]
        for _ in range(2):
            if not prefix:break
            st=prefix[-1]
            if st.op!='set' or st.a[-1].op!='+':break
            l,r=st.a[-1].a
            if l.op!='var' or l.a[0]!=st.a[0] or r.op!='int' or l.typ!='i':break
            suffix.insert(0,prefix.pop())
        if len(prefix)<2:return x
        area=node(x,'block',tuple(prefix))
        changed=writes(area);groups=defaultdict(list)
        def collect(z, depth=0):
            if depth>40 or z.op in ('while','inline'):return
            p=eligible(z,changed) if z.op in ('+','-','*','neg') else None
            if p:
                k,off,cost,basecost=p
                groups[k].append((z,off,cost,basecost))
                return
            for a in children(z):collect(a,depth+1)
        collect(area)
        # Limit values with prolonged live ranges; one substantial shared
        # base per region, and never trade cheap local operations for spills.
        choices=[]
        for k,items in groups.items():
            if len(items)<3 or len({off for _,off,_,_ in items})<2:continue
            saving=sum(cost-int(bool(off)) for _,off,cost,_ in items)-items[0][3]
            if saving>=5:choices.append((saving,len(items),k,items))
        if not choices:return x
        _,_,k,items=max(choices,key=lambda q:(q[0],q[1]))
        seed=items[0][0]
        def imm(v):return node(seed,'int',v)
        terms=[]
        for slot,mul in k:
            v=node(seed,'var',slot)
            terms.append(v if mul==1 else node(seed,'*',v,imm(mul)))
        base=terms[0]
        for t in terms[1:]:base=node(seed,'+',base,t)
        slot=nextid;nextid+=1;budget[0]-=1
        matches={id(z):off for z,off,_,_ in items}
        def sub(z):
            if id(z) in matches:
                off=matches[id(z)];v=node(z,'var',slot)
                return node(z,'+',v,imm(off)) if off else v
            if z.op in ('while','inline'):return z
            return _map(z,sub)
        stats['shared_affine_bases']=stats.get('shared_affine_bases',0)+1
        stats['shared_affine_expressions']=stats.get('shared_affine_expressions',0)+len(items)
        return node(x,'block',(node(seed,'decl',slot,'i',base),*sub(area).a[0],*suffix))
    def visit(x,hot=False):
        if x.op=='inline':return x
        if x.op=='while':
            b=visit(x.a[1],True)
            return node(x,'while',x.a[0],b) if b is not x.a[1] else x
        if x.op=='block':
            y=region(x) if hot else x
            return _map(y,lambda a:visit(a,hot))
        return _map(x,lambda a:visit(a,hot))
    body=visit(f.body)
    return f if body is f.body else replace(f,body=body)
