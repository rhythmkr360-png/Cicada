"""Control-flow-aware interference coloring of typed native local slots.

An inline expression has its own return continuation. Loop liveness is
solved to a fixed point. Register-call staging and scheduled integer
operands are modeled explicitly rather than assuming textual read order.
"""
from dataclasses import replace
from optimizer import node,walk,children,CMP

def _split_typed_slots(f, types_by_slot, report):
    """Give differently typed, disjoint declarations distinct virtual slots.

    The checker forbids shadowing a live declaration and changing its type.
    Every use/assignment therefore identifies its declaration's type without
    control-flow inference. Same-type joins and loop back edges stay intact.
    No wire IDs, function signatures, expressions or evaluation order change.
    """
    from copy import copy
    fresh = max(types_by_slot) + 1
    mapping = {}
    for slot, types in sorted(types_by_slot.items()):
        if len(types) < 2:
            continue
        keep = f.args[slot] if slot < len(f.args) else min(types)
        for ty in sorted(types - {keep}):
            mapping[slot, ty] = fresh
            fresh += 1

    def rename(x):
        def child(v):
            if isinstance(v, tuple):
                return tuple(child(q) for q in v)
            return rename(v) if hasattr(v, "op") else v
        args = tuple(child(v) for v in x.a)
        if x.op in ("var", "decl", "set"):
            ty = x.typ if x.op == "var" else x.a[-1].typ
            args = (mapping.get((x.a[0], ty), x.a[0]), *args[1:])
        # Preserve any type/range/proof metadata attached by earlier passes.
        result = copy(x)
        result.a = args
        return result

    report["split_typed_slots"] = report.get("split_typed_slots", 0) + len(mapping)
    return replace(f, body=rename(f.body))

def compact(f,report,*,split_slots=True,vector_live=False):
    tys={i:{t} for i,t in enumerate(f.args)}
    counts={i:1 for i in range(len(f.args))}
    def profile(x,weight=1):
        if x.op in ('var','decl','set'):
            v=x.a[0];ty=x.typ if x.op=='var' else x.a[-1].typ
            tys.setdefault(v,set()).add(ty)
            counts[v]=counts.get(v,0)+weight
        for c in children(x): profile(c,min(weight*16,4096) if x.op=='while' else weight)
    profile(f.body)
    if len(tys)>512:
        report['slot_coloring_budget_fallbacks']=report.get('slot_coloring_budget_fallbacks',0)+1
        return f
    if split_slots and any(len(types)>1 for types in tys.values()):
        if sum(map(len,tys.values()))<=512:
            # Reuse the existing profile scan; homogeneous functions do not
            # incur another tree walk. Reprofile only after a real split.
            return compact(_split_typed_slots(f,tys,report),report,split_slots=False,vector_live=vector_live)
        key='typed_slot_split_budget_fallbacks'
        report[key]=report.get(key,0)+1
    # Keep optional liveness in this invocation; never mutate callers' IR.
    # A shared subtree may have more than one continuation. Use the union.
    vector_live=vector_live and sum(1 for _ in walk(f.body))<=20000
    chain_out={}
    edges={v:set() for v in tys}
    def interfere(v,live):
        for w in live-{v}:
            edges[v].add(w);edges[w].add(v)
    def clique(live):
        for v in live:interfere(v,live)
    def expr(x,out):
        op,a=x.op,x.a
        if op=='var':return out|{a[0]}
        if op=='inline':return block(a[0],out,out)
        if op=='call':
            # Some argument variables are loaded after complex operands.
            # Treat ALL direct variable arguments as live throughout staging.
            args=a[1];deferred={y.a[0] for y in args if y.op=='var'}
            live=out|deferred
            for y in reversed(args):live=expr(y,live)
            return live
        if op in ('&&','||'):
            # The second operand can be skipped.
            return expr(a[0],out|expr(a[1],out))
        if op in ('+','-','*','/','%',*CMP) and a[0].typ!='d' and a[0].op=='var':
            # Integer codegen may evaluate a complex RHS before a leaf LHS.
            return expr(a[1],out|{a[0].a[0]})
        live=out
        for y in reversed(tuple(children(x))):live=expr(y,live)
        return live
    def block(b,out,ret):
        live=out
        for s in reversed(b.a[0]):
            op,a=s.op,s.a
            if op in ('decl','set'):
                if vector_live and a[-1].typ=='d':
                    # Capture exact live continuations (including inline returns
                    # and loop back-edges) for an optional straight-line plan.
                    chain_out.setdefault(id(s),set()).update(live)
                v=a[0];interfere(v,live)
                live=expr(a[-1],live-{v})
            elif op=='return':live=expr(a[0],ret)
            elif op in ('print','callstmt'):live=expr(a[0],live)
            elif op=='block':live=block(s,live,ret)
            elif op=='if':
                live=expr(a[0],block(a[1],live,ret)|block(a[2],live,ret))
            elif op=='while':
                # Least fixed point of the back-edge equation. Edges emitted
                # on intermediate iterations remain a safe overapproximation.
                head=live
                while True:
                    new=expr(a[0],live|block(a[1],head,ret))
                    if new<=head:break
                    head=head|new
                live=head
            else:raise ValueError('unsupported liveness statement '+op)
        return live
    live=block(f.body,set(),set()) if f.body.op=='block' else expr(f.body,set())
    # All parameters are copied at entry, including unused ones.
    clique(set(range(len(f.args)))|live)
    mapping={i:i for i in range(len(f.args))}
    colors={i:[{i},tys[i]] for i in mapping}
    for v in sorted(tys,key=lambda v:(-counts[v],-len(edges[v]),v)):
        if v in mapping:continue
        choices=[c for c,(members,t) in colors.items() if t==tys[v] and not members&edges[v]]
        if choices:c=min(choices);colors[c][0].add(v)
        else:c=len(colors);colors[c]=[{v},tys[v]]
        mapping[v]=c
    def rename(x):
        def cv(a):
            if hasattr(a,'op'):return rename(a)
            if isinstance(a,tuple):return tuple(cv(b) for b in a)
            return a
        aa=tuple(cv(a) for a in x.a)
        if x.op in ('var','decl','set'):aa=(mapping[aa[0]],*aa[1:])
        y=node(x,x.op,*aa)
        if id(x) in chain_out:y._chain_out=frozenset(mapping[v] for v in chain_out[id(x)])
        if hasattr(x,'_range'):y._range=x._range
        if hasattr(x,'_division_proof'):y._division_proof=x._division_proof
        if hasattr(x,'_proved_dividend_bounds'):y._proved_dividend_bounds=x._proved_dividend_bounds
        if hasattr(x,'_bounded_reciprocal'):y._bounded_reciprocal=x._bounded_reciprocal
        if hasattr(x,'_packed_reduction_trip'):y._packed_reduction_trip=x._packed_reduction_trip
        return y
    saved=len(mapping)-len(colors)
    report['interference_edges']=report.get('interference_edges',0)+sum(map(len,edges.values()))//2
    if saved:
        report['reused_local_slots']=report.get('reused_local_slots',0)+saved
        return replace(f,body=rename(f.body))
    if chain_out:
        # No coloring was performed. Keep the actual original slot IDs.
        mapping={v:v for v in tys}
        return replace(f,body=rename(f.body))
    return f
