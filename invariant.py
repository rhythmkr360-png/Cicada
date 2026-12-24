"""Hoist repeated, nontrapping floating expressions of immutable parameters."""
from collections import Counter
from dataclasses import replace
from optimizer import walk,node,key,reads,writes,total

def hoist(fs,report):
    result=[]
    for f in fs:
        b=f.body
        if b.op!='block' or sum(1 for _ in walk(b))>6000:result.append(f);continue
        available=set(range(len(f.args)))-writes(b)
        used=set(range(len(f.args)))|reads(b)|writes(b)
        nextid=max(used,default=-1)+1
        prefix=[]
        for _ in range(6):
            counts=Counter();nodes={};costs={}
            for x in walk(b):
                if x.typ!='d' or x.op not in ('+','-','*','/','sqrt','neg'):continue
                deps=reads(x)
                if not deps or not deps<=available or not total(x):continue
                cost=sum(5 if z.op in ('/','sqrt') else 1 for z in walk(x)
                         if z.op in ('+','-','*','/','sqrt','neg'))
                if cost<2:continue
                k=key(x);counts[k]+=1;nodes[k]=x;costs[k]=cost
            choices=[k for k,n in counts.items() if n>=2 and (n-1)*costs[k]>=4]
            if not choices:break
            k=max(choices,key=lambda k:((counts[k]-1)*costs[k],costs[k]))
            x=nodes[k];slot=nextid;nextid+=1
            prefix.append(node(x,'decl',slot,'d',x,typ='d'))
            available.add(slot)
            def sub(y):
                if key(y)==k:return node(y,'var',slot)
                def cv(a):
                    if hasattr(a,'op'):return sub(a)
                    if isinstance(a,tuple):return tuple(cv(z) for z in a)
                    return a
                z=node(y,y.op,*(cv(a) for a in y.a))
                if hasattr(y,'_range'):z._range=y._range
                return z
            b=sub(b)
            report['hoisted_invariant_expressions']=report.get('hoisted_invariant_expressions',0)+1
            report['reused_invariant_expressions']=report.get('reused_invariant_expressions',0)+counts[k]-1
        result.append(replace(f,body=node(b,'block',tuple(prefix)+b.a[0])) if prefix else f)
    return result
