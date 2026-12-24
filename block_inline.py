"""Bounded IR inlining of nonrecursive blocks and single-evaluation scalar leaves.
Internal inline nodes never enter persistent source or binary AST.
"""
from collections import Counter
from dataclasses import replace
from optimizer import node,walk,Optimizer,RangeAnalysis,LITS,BIN

# Opt in known scalar expression nodes only; a future effectful node is not a leaf.
VALUE_OPS=frozenset((*LITS,*BIN,'var','cast','neg','not','sqrt'))

def expand(fs,report,level,*,bind_reused_args=True,preserve_functions=frozenset()):
    if level!='3':return fs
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
    sizes={f.id:sum(1 for _ in walk(f.body)) for f in fs}
    eligible={f.id for f in fs if f.id and f.id not in preserve_functions and not f.test and f.body.op=='block'
              and sizes[f.id]<=125 and not cyclic(f.id)}
    # Substituting a computed actual twice is wrong when it has effects, and
    # wasteful even when pure. Bind values in fresh caller-local slots instead.
    # Reuse the regular block inliner and liveness/coloring; do not duplicate
    # evaluation, reorder floating-point arithmetic, or inspect program IDs.
    templates={};reused={}
    for g in (fs if bind_reused_args else ()):
        if not g.id or g.test or len(g.args)>8 or g.body.op=='block' or sizes[g.id]>14:continue
        ns=list(walk(g.body))
        if any(n.op not in VALUE_OPS for n in ns):continue
        counts=Counter(n.a[0] for n in ns if n.op=='var')
        slots=tuple(v for v,n in counts.items() if n>1)
        if slots:
            reused[g.id]=slots
            templates[g.id]=node(g.body,'block',(node(g.body,'return',g.body,typ=''),),typ='')
    result=[]
    for f in fs:
        slots={z.a[0] for z in walk(f.body) if z.op in ('var','decl','set')}|set(range(len(f.args)))
        # Internal IDs can be larger than the wire ID range; never serialized.
        next_id=max(slots,default=-1)+1
        budget=2400
        def transform(x,depth=0):
            nonlocal next_id,budget
            if x.op=='call':
                fid,raw=x.a
                args=tuple(transform(a,depth) for a in raw)
                bind=fid in reused and any(args[i].op not in ('var','bool','int','float') for i in reused[fid])
                if fid not in eligible and not bind:return node(x,'call',fid,args)
                cost=sizes[fid]+(2+len(args) if bind else 0)
                if depth<3 and budget>=cost:
                    callee=byid[fid];budget-=cost
                    ident=set(range(len(callee.args)))|{z.a[0] for z in walk(callee.body) if z.op in ('var','decl','set')}
                    mapping={v:next_id+i for i,v in enumerate(sorted(ident))}
                    next_id+=len(mapping)
                    # Pure variable arguments can directly refer to the
                    # caller's slot when that parameter is never written.
                    # Niral has no globals, pointers or mutable references.
                    assigned={z.a[0] for z in walk(callee.body) if z.op in ('decl','set')}
                    aliases={i:arg.a[0] for i,arg in enumerate(args)
                             if arg.op=='var' and i not in assigned}
                    mapping.update(aliases)
                    if aliases:report['inline_parameter_aliases']=report.get('inline_parameter_aliases',0)+len(aliases)
                    def rename(z):
                        def cv(v):
                            if hasattr(v,'op'):return rename(v)
                            if isinstance(v,tuple):return tuple(cv(q) for q in v)
                            return v
                        aa=tuple(cv(v) for v in z.a)
                        if z.op in ('var','decl','set'):aa=(mapping[aa[0]],*aa[1:])
                        return node(z,z.op,*aa)
                    body=rename(templates[fid] if bind else callee.body)
                    decls=tuple(node(x,'decl',mapping[i],ty,arg,typ=ty) for i,(ty,arg) in enumerate(zip(callee.args,args)) if i not in aliases)
                    body=node(body,'block',decls+body.a[0])
                    # Only optimize the new local block when arguments don't
                    # already contain inline IR (the source optimizer accepts
                    # exactly the source-language node set).
                    if not any(z.op=='inline' for z in walk(body)):
                        opt=Optimizer(fs,level,report)
                        body,_=opt.block(body,{})
                        body,_=opt.live(body,set())
                        RangeAnalysis(report).block(body,{})
                    body=transform(body,depth+1)
                    metric='value_bound_leaf_calls' if bind else 'block_inlined_calls'
                    report[metric]=report.get(metric,0)+1
                    return node(x,'inline',body)
                return node(x,'call',fid,args)
            if x.op=='inline':return x
            def cv(v):
                if hasattr(v,'op'):return transform(v,depth)
                if isinstance(v,tuple):return tuple(cv(q) for q in v)
                return v
            y=node(x,x.op,*(cv(v) for v in x.a))
            if hasattr(x,'_range'):y._range=x._range
            return y
        result.append(replace(f,body=transform(f.body)))
    return result
