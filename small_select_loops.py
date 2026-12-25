"""Bounded specialization of small, branchy integer-indexed loops.

This changes checked native IR only. The original iterations execute in
order; prove index-dependent choices, never profile or speculate their arms.
"""
from copy import deepcopy
from dataclasses import replace
from itertools import islice
from loop_values import _map
from optimizer import children, node, quot, walk, wrap, writes, INT_MIN


MAX_TRIPS = 9
MAX_BODY = 512
MAX_TRIAL = 2200
MAX_FUNCTION = 8000
UNKNOWN = object()
OPS = frozenset(('+','-','*','%','/','==','!=','<','<=','>=','>','neg','not','&&','||'))


def value(x, facts):
    """Return a known scalar, or UNKNOWN whenever evaluation could trap.

    Never interpret floating arithmetic, loads, calls, casts or inline
    blocks. A skipped short-circuit operand still isn't evaluated.
    """
    op, a = x.op, x.a
    if x.typ not in ('i','b'):
        return UNKNOWN
    if op in ('int','bool'):
        return a[0]
    if op == 'var':
        return facts.get((a[0],x.typ),UNKNOWN)
    if op not in OPS or any(y.typ not in ('i','b') for y in a):
        return UNKNOWN
    v = value(a[0],facts)
    if v is UNKNOWN:
        return UNKNOWN
    if op == 'neg': return wrap(-v)
    if op == 'not': return not v
    if op == '&&' and not v or op == '||' and v:
        return bool(v)
    w = value(a[1],facts)
    if w is UNKNOWN:
        return UNKNOWN
    if op == '+': return wrap(v+w)
    if op == '-': return wrap(v-w)
    if op == '*': return wrap(v*w)
    if op == '/': return UNKNOWN if not w or v==INT_MIN and w==-1 else quot(v,w)
    if op == '%': return UNKNOWN if not w else (0 if v==INT_MIN and w==-1 else v-quot(v,w)*w)
    if op in ('&&','||'): return bool(w)
    if op == '<': return v<w
    if op == '<=': return v<=w
    if op == '>': return v>w
    if op == '>=': return v>=w
    if op == '==': return v==w
    return v!=w


def shape(prev,loop):
    # The known initial write must directly dominate this entire loop.
    if prev is None or prev.op not in ('decl','set') or prev.a[-1].op!='int':
        return None
    cond,body=loop.a
    i=prev.a[0]; lo=prev.a[-1].a[0]
    if (cond.op!='<' or cond.a[0].op!='var' or cond.a[0].typ!='i'
            or cond.a[0].a[0]!=i or cond.a[1].op!='int'):
        return None
    hi=cond.a[1].a[0]
    if not 2<=hi-lo<=MAX_TRIPS:
        return None
    # Avoid spending budget cloning very deep trees, even if their total
    # node count is small. Ordinary scalar lowering remains available.
    ns=[];todo=[(body,0)]
    while todo:
        s,depth=todo.pop()
        if depth>48 or len(ns)>=MAX_BODY:return None
        ns.append(s)
        todo.extend((t,depth+1) for t in children(s))
    if (len(ns)*(hi-lo)>MAX_TRIAL
            or any(s.op=='while' for s in ns) or sum(s.op=='if' for s in ns)<2):
        return None
    updates=[s for s in ns if s.op in ('decl','set') and s.a[0]==i]
    if len(updates)!=1: return None
    inc=updates[0]
    if not any(s is inc for s in body.a[0]) or inc.op!='set' or inc.a[-1].op!='+':
        return None
    a,z=inc.a[-1].a
    if a.op!='var' or a.a[0]!=i or z.op!='int' or z.a[0]!=1:
        return None
    return i,lo,hi,len(ns)


def forget(facts,slots):
    for k in slots:
        facts.pop((k,'b'),None);facts.pop((k,'i'),None)


def integer_pure(x):
    return x.typ=='i' and (x.op in ('int','var') or x.op in ('+','-','*','neg') and all(integer_pure(a) for a in x.a))


def residual_expr(x, facts):
    """Substitute only proven scalar facts, never fold FP or enter inline scopes.

    Caller has removed every slot any part of this expression can write.
    Reordering/erasure is limited to trap-free pure wrapping integer trees.
    """
    if x.op=='inline': return x
    v=value(x,facts)
    if v is not UNKNOWN:
        return node(x,'int' if x.typ=='i' else 'bool',v)
    z=_map(x,lambda a:residual_expr(a,facts))
    if not integer_pure(z): return z
    op,a=z.op,z.a
    if op in ('+','-','*'):
        l,r=a
        if r.op=='int' and r.a[0]==0:
            return node(z,'int',0) if op=='*' else l
        if l.op=='int' and l.a[0]==0:
            if op=='+':return r
            if op=='*':return node(z,'int',0)
        if op=='*':
            if r.op=='int' and r.a[0] in (-1,1):
                return l if r.a[0]==1 else node(z,'neg',l)
            if l.op=='int' and l.a[0] in (-1,1):
                return r if l.a[0]==1 else node(z,'neg',r)
    return z


def cleanup(s):
    # The local is scoped to this copy. Never remove declarations with any
    # later read/write (including inline/nested scopes using the same ID).
    from collections import Counter
    from optimizer import reads
    used=reads(s)
    assigned=Counter(x.a[0] for x in walk(s) if x.op in ('decl','set'))
    def visit(x):
        if x.op=='inline':return x
        if x.op=='block':
            return node(x,'block',tuple(visit(t) for t in x.a[0] if not (t.op=='decl' and t.a[0] not in used and assigned[t.a[0]]==1 and t.a[-1].op in ('int','bool'))))
        return _map(x,visit)
    return visit(s)


def specialize(s,facts,hits,residual=True):
    op,a=s.op,s.a
    if op=='block':
        inner=facts.copy()
        out=tuple(specialize(t,inner,hits,residual) for t in a[0])
        # Declarations don't escape lexical blocks, even when a source slot
        # number is reused in another scope/type before physical coloring.
        declared={t.a[0] for t in a[0] if t.op=='decl'}
        for k in tuple(facts):
            if k[0] in declared or k not in inner: facts.pop(k)
            else: facts[k]=inner[k]
        # Conservative: don't export newly learned facts through this scope.
        return node(s,'block',out)
    if op in ('decl','set'):
        x=a[-1];v=value(x,facts)
        if residual:
            stable=facts.copy();forget(stable,writes(x));x=residual_expr(x,stable)
        forget(facts,writes(x)|{a[0]})
        if v is UNKNOWN: return node(s,op,*a[:-1],x) if residual else s
        facts[a[0],x.typ]=v
        # Leave actual induction assignments including its final live-out.
        return node(s,op,*a[:-1],node(x,'int' if x.typ=='i' else 'bool',v))
    if op=='if':
        cond,yes,no=a
        v=value(cond,facts)
        if v is not UNKNOWN:
            hits.setdefault(id(s),[]).append(bool(v))
            return specialize(yes if v else no,facts,hits,residual)
        forget(facts,writes(cond))
        if residual: cond=residual_expr(cond,facts)
        l,r=facts.copy(),facts.copy()
        yes=specialize(yes,l,hits,residual);no=specialize(no,r,hits,residual)
        # Only facts common to both possible continuations can survive.
        facts.clear();facts.update((k,v) for k,v in l.items() if r.get(k,UNKNOWN)==v)
        return node(s,'if',cond,yes,no)
    # Inline expressions can contain local writes. Never look through an
    # effectful expression to conclude that its value or branch is constant.
    forget(facts,writes(s))
    return _map(s,lambda a:residual_expr(a,facts)) if residual and op in ('return','print','callstmt') else s


def apply(f,stats,budget,*,residual=True):
    """Shared module budget: additional IR nodes, then trial node visits."""
    if min(budget)<=0: return f
    ns=list(islice(walk(f.body),MAX_FUNCTION+1))
    if len(ns)>MAX_FUNCTION or not any(x.op=='while' and x.a[0].op=='<' and x.a[0].a[1].op=='int' for x in ns): return f
    def visit(x):
        if min(budget)<=0: return x
        if x.op!='block': return _map(x,visit)
        out=[];prev=None;changed=False
        for s in x.a[0]:
            p=shape(prev,s) if s.op=='while' else None
            v=None
            if p:
                i,lo,hi,n=p
                growth=(hi-lo-1)*n
                trial=(hi-lo)*n
                if growth<=budget[0] and trial<=budget[1]:
                    budget[1]-=trial
                    hits={}
                    copies=[specialize(s.a[1],{(i,'i'):j},hits,residual) for j in range(lo,hi)]
                    # Require two distinct decisions to actually vary across
                    # known iterations, not merely any two already-constant ifs.
                    changing=sum(any(xs) and not all(xs) for xs in hits.values())
                    if changing>=2:
                        budget[0]-=growth
                        stats['specialized_small_loops']=stats.get('specialized_small_loops',0)+1
                        stats['specialized_index_conditions']=stats.get('specialized_index_conditions',0)+sum(map(len,hits.values()))
                        # Later range annotation mutates internal AST nodes.
                        # Do not share any such node *between* iteration copies.
                        if residual:
                            raw=sum(1 for b in copies for _ in walk(b))
                            copies=[cleanup(b) for b in copies]
                            removed=raw-sum(1 for b in copies for _ in walk(b))
                            stats['removed_residual_literal_nodes']=stats.get('removed_residual_literal_nodes',0)+removed
                        v=node(s,'block',tuple(deepcopy(b) for b in copies))
            if v is None: v=visit(s)
            out.append(v);changed|=v is not s;prev=s
        return node(x,'block',tuple(out)) if changed else x
    b=visit(f.body)
    return f if b is f.body else replace(f,body=b)
