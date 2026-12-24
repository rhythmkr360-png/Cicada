"""Contextual integer quotient/remainder bindings using ordinary typed AST."""
from copy import deepcopy

def at(p):
    return p.peek()=='divmod' and p.i+1<len(p.ts) and p.ts[p.i+1].val=='of'

def declare(p,n,names,ty):
    if len(names)!=2 or ty not in ('','i'):
        p.fail('divmod requires exactly two integer declarations')
    p.need('divmod');p.need('of');left=p.expr();p.need(',');right=p.expr();p.need(';')
    prefix=[]
    # Rereading an immutable scalar slot/literal between arithmetic operations
    # is unobservable; other operands are captured once in source order before
    # the quotient. Calls cannot write a scalar local by reference.
    def capture(x):
        if x.op in ('var','int'):return x
        slot=p.fresh_slot()
        prefix.append(n('decl',slot,'i',x))
        return n('var',slot)
    left,right=capture(left),capture(right)
    q,r=(p.bind_name(name) for name in names)
    p.shortcuts.add('divmod')
    # The checked quotient traps first on zero or MIN/-1. For every successful
    # truncating signed division a = q*b+r, including negative inputs. The
    # wrapping multiply/subtract thus compute the exact signed remainder.
    return (*prefix,n('decl',q,'i',n('/',deepcopy(left),deepcopy(right))),
            n('decl',r,'i',n('-',left,n('*',n('var',q),right))))

CARD='q,r:=divmod of a,b; signed i, a,b once LTR; q trunc0, r=a-q*b; zero divisor/MIN/-1 trap.'
