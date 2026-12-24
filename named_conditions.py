"""Named if/while comparison chains: source-only short-circuit lowering."""
from aggregate_types import walk

def has_chain(x):
    return any(v.op=='compare_chain' for v in walk(x))

def direct(p,n,expr):
    """Use ordinary lazy conjunctions for provably reusable middle leaves.

    Each original ordered comparison remains, in the same order. A local
    scalar slot cannot be changed by a comparison or passed by reference;
    reading that slot or a literal again immediately after a true comparison
    is unobservable. No argument, array read, arithmetic or other compound
    operand is duplicated, even if it happens to be pure on this input.
    Do not descend under other expression kinds: the existing condition-only
    grammar still rejects a chain used as a numeric or equality operand.
    """
    op,a=expr.op,expr.a
    if op=='compare_chain':
        ops,terms=a
        if not all(t.op in ('var','int','float') for t in terms[1:-1]):return expr
        if any(has_chain(t) for t in terms):return expr
        p.shortcuts.add('chain')
        # Make a fresh AST leaf for each second read; no shared mutable
        # expression node across optimizer/type-checker traversal.
        out=n(ops[0],terms[0],terms[1])
        for k in range(1,len(ops)):
            left=n(terms[k].op,*terms[k].a)
            out=n('&&',out,n(ops[k],left,terms[k+1]))
        return out
    if op in ('&&','||','not'):
        args=tuple(direct(p,n,x) for x in a)
        if any(x is not y for x,y in zip(args,a)):return n(op,*args)
    return expr


def evaluate(p,n,expr,result):
    v=lambda slot:n('var',slot)
    block=lambda *ss:n('block',tuple(ss))
    put=lambda x:n('set',result,x)
    op,a=expr.op,expr.a
    if not has_chain(expr):return [put(expr)]
    if op=='compare_chain':
        p.shortcuts.add('chain')
        ops,terms=a
        if any(has_chain(x) for x in terms):p.fail('comparison chain terms must be ordinary ordered numeric expressions')
        first=p.fresh_slot()
        def chain(left,k):
            right=p.fresh_slot()
            ss=[n('decl',right,'',terms[k+1])]
            compare=n(ops[k],v(left),v(right))
            if k+1==len(ops):ss.append(put(compare))
            else:ss.append(n('if',compare,block(*chain(right,k+1)),block(put(n('bool',False)))))
            return ss
        return [n('decl',first,'',terms[0]),*chain(first,0)]
    if op in ('&&','||'):
        left=evaluate(p,n,a[0],result)
        right=evaluate(p,n,a[1],result)
        gate=v(result) if op=='&&' else n('not',v(result))
        return [*left,n('if',gate,block(*right),block())]
    if op=='not':
        return [*evaluate(p,n,a[0],result),put(n('not',v(result)))]
    p.fail('comparison chains are supported only as condition atoms joined by &&, || or !')

def branch(p,n,cond,yes,no):
    if not has_chain(cond):return n('if',cond,yes,no)
    cond=direct(p,n,cond)
    if not has_chain(cond):return n('if',cond,yes,no)
    result=p.fresh_slot()
    start=n('decl',result,'b',n('bool',False))
    return n('block',(start,*evaluate(p,n,cond,result),n('if',n('var',result),yes,no)))

def loop(p,n,cond,body):
    if not has_chain(cond):return n('while',cond,body)
    cond=direct(p,n,cond)
    if not has_chain(cond):return n('while',cond,body)
    result=p.fresh_slot();start=n('decl',result,'b',n('bool',False))
    before=evaluate(p,n,cond,result)
    after=[] if p.returns(body) else evaluate(p,n,cond,result)
    return n('block',(start,*before,n('while',n('var',result),n('block',(body,*after)))))
