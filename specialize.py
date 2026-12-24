"""Bounded specialization of recursive functions for compile-time arguments.

Clones exist only in the native compiler IR (never in Niral source or .nb).
Known literal parameters become ordinary local constants in each clone.
"""
from dataclasses import replace
from optimizer import walk,node,key,LITS,Optimizer,RangeAnalysis

def specialize(fs,report):
    byid={f.id:f for f in fs}
    graph={f.id:{z.a[0] for z in walk(f.body) if z.op=='call'} for f in fs}
    def cyclic(fid):
        seen=set();todo=list(graph[fid])
        while todo:
            v=todo.pop()
            if v==fid:return True
            if v in seen:continue
            seen.add(v);todo.extend(graph.get(v,()))
        return False
    cost={f.id:sum(1 for _ in walk(f.body)) for f in fs}
    eligible={f.id for f in fs if f.id and not f.test and 10<=cost[f.id]<=1200 and cyclic(f.id)}
    if not eligible:return fs
    nextid=max(byid,default=0)+1
    pending=list(fs);result=[];cache={};nclones={};budget=4200
    def rewrite(x,owner):
        nonlocal nextid,budget
        if x.op=='call':
            fid,raw=x.a;args=tuple(rewrite(y,owner) for y in raw)
            constants={i:a for i,a in enumerate(args) if a.op in LITS}
            # Do not spawn clones merely from a generic recursive back edge:
            # a specialized clone is allowed to propagate known values.
            if fid in eligible and constants and owner not in eligible:
                k=(fid,tuple((i,key(a)) for i,a in constants.items()))
                if k not in cache and nclones.get(fid,0)<6 and budget>=cost[fid]:
                    f=byid[fid];cloneid=nextid;nextid+=1;budget-=cost[fid]
                    keep=tuple(i for i in range(len(f.args)) if i not in constants)
                    cache[k]=(cloneid,keep);nclones[fid]=nclones.get(fid,0)+1
                    # Shorten the private ABI. The removed arguments are
                    # literal leaves, so omitting their runtime evaluation
                    # cannot remove an effect or reorder any complex argument.
                    slots=set(range(len(f.args)))|{z.a[0] for z in walk(f.body) if z.op in ('var','decl','set')}
                    mapping={i:n for n,i in enumerate(keep)}
                    for i in sorted(slots-set(keep)):mapping[i]=len(mapping)
                    def rename(y):
                        def cv(a):
                            if hasattr(a,'op'):return rename(a)
                            if isinstance(a,tuple):return tuple(cv(z) for z in a)
                            return a
                        aa=tuple(cv(a) for a in y.a)
                        if y.op in ('var','decl','set'):aa=(mapping[aa[0]],*aa[1:])
                        return node(y,y.op,*aa)
                    decls=tuple(node(a,'decl',mapping[i],f.args[i],a,typ=f.args[i]) for i,a in constants.items())
                    body=rename(f.body)
                    if body.op!='block':body=node(body,'block',(node(body,'return',body),))
                    body=node(body,'block',decls+body.a[0])
                    opt=Optimizer(fs,'3',report)
                    body,_=opt.block(body,{})
                    body,_=opt.live(body,set())
                    RangeAnalysis(report).block(body,{})
                    pending.append(replace(f,id=cloneid,args=tuple(f.args[i] for i in keep),body=body))
                    report['specialized_functions']=report.get('specialized_functions',0)+1
                    report['specialized_literal_arguments']=report.get('specialized_literal_arguments',0)+len(constants)
                if k in cache:
                    fid,keep=cache[k];args=tuple(args[i] for i in keep)
                    report['specialized_calls']=report.get('specialized_calls',0)+1
            return node(x,'call',fid,args)
        def cv(a):
            if hasattr(a,'op'):return rewrite(a,owner)
            if isinstance(a,tuple):return tuple(cv(b) for b in a)
            return a
        y=node(x,x.op,*(cv(a) for a in x.a))
        if hasattr(x,'_range'):y._range=x._range
        return y
    for f in pending:result.append(replace(f,body=rewrite(f.body,f.id)))
    return result
