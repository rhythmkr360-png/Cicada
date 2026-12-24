"""Prove facts for dynamic native i64 division, never speculate on input size.

Analyze logical locals after O3 inlining and before their storage is reused.
A small union of closed intervals represents a hole around zero, including
the wrapped INT64_MIN case of two's-complement negation. A budget fallback
widens to a hull. Facts apply only to the original comparison's successors.
"""
from dataclasses import dataclass
from optimizer import INT_MIN, INT_MAX, UNKNOWN, children, walk, writes, quot

FULL = (UNKNOWN,)
U32_MAX = (1 << 32) - 1


def union(*sets):
    result = []
    for lo, hi in sorted(piece for ranges in sets for piece in ranges):
        if lo > hi:
            continue
        if result and lo <= result[-1][1] + 1:
            result[-1] = result[-1][0], max(result[-1][1], hi)
        else:
            result.append((lo, hi))
    if len(result) > 4:
        return ((result[0][0], result[-1][1]),)
    return tuple(result)


def intersection(a, b):
    return union(((max(i, k), min(j, l)) for i, j in a for k, l in b))


def negated(ranges):
    pieces = []
    for lo, hi in ranges:
        if lo == INT_MIN:
            # Two's-complement negation wraps here only.
            pieces.append((INT_MIN, INT_MIN))
            lo += 1
        if lo <= hi:
            pieces.append((-hi, -lo))
    return union(pieces)


@dataclass(frozen=True)
class DivisionProof:
    nonzero: bool
    no_overflow: bool
    unsigned32: bool
    unsigned16: bool


def plan(lhs, rhs):
    def excludes(ranges, value):
        return all(not (lo <= value <= hi) for lo, hi in ranges)
    def fits(ranges, maximum):
        return all(0 <= lo <= hi <= maximum for lo, hi in ranges)
    return DivisionProof(excludes(rhs, 0), excludes(rhs, -1) or excludes(lhs, INT_MIN),
                         fits(lhs, U32_MAX) and fits(rhs, U32_MAX),
                         fits(lhs, 65535) and fits(rhs, 65535))


REVERSE = {'==': '==', '!=': '!=', '<': '>', '<=': '>=', '>': '<', '>=': '<='}
INVERT = {'==': '!=', '!=': '==', '<': '>=', '<=': '>', '>': '<=', '>=': '<'}


def guarded(cond, truth, env):
    """Narrow a straight-line continuation. None denotes no reachable path."""
    if env is None:
        return None
    if cond.op == 'not':
        return guarded(cond.a[0], not truth, env)
    if (cond.op == '&&' and truth) or (cond.op == '||' and not truth):
        return guarded(cond.a[1], truth, guarded(cond.a[0], truth, env))
    if cond.op not in INVERT:
        return env
    op = cond.op if truth else INVERT[cond.op]
    a, b = cond.a
    if a.op == 'int':
        a, b, op = b, a, REVERSE[op]
    if a.op != 'var' or a.typ != 'i' or b.op != 'int':
        return env
    value, slot = b.a[0], a.a[0]
    limits = {
        '==': ((value, value),), '!=': ((INT_MIN, value-1), (value+1, INT_MAX)),
        '<': ((INT_MIN, value-1),), '<=': ((INT_MIN, value),),
        '>': ((value+1, INT_MAX),), '>=': ((value, INT_MAX),),
    }[op]
    r = intersection(env.get(slot, FULL), limits)
    return {**env, slot: r} if r else None


def merged(a, b):
    if a is None: return b
    if b is None: return a
    # Missing locals are unknown, never initialized to a convenient value.
    return {k: union(a[k], b[k]) for k in a.keys() & b.keys()}


def dynamic(x):
    return x.op in ('/', '%') and x.typ == 'i' and x.a[1].op != 'int'


def prove_divisions(f):
    if not any(x.op in ('/', '%') and x.typ == 'i' for x in walk(f.body)):
        return
    def expr(x, env):
        if x.op == 'inline':
            # Inlined callees have private writable locals. An argument may
            # alias a caller slot only when the callee never writes to it.
            block(x.a[0], env)
            return FULL
        if x.op == 'var':
            return env.get(x.a[0], (getattr(x, '_range', UNKNOWN),))
        if x.op == 'int':
            return ((x.a[0], x.a[0]),)
        pieces = [expr(y, env) for y in children(x)]
        if x.op == 'neg' and x.typ == 'i':
            return negated(pieces[0])
        if dynamic(x):
            x._division_proof = plan(*pieces)
        elif x.op in ('/', '%') and x.typ == 'i' and x.a[1].op == 'int' and x.a[1].a[0] > 0:
            x._proved_dividend_bounds = (pieces[0][0][0], pieces[0][-1][1])
        if x.op == 'sys' and x.a[0] == 2:
            return ((0, 255),)  # The successful checked byte read is unsigned.
        if x.typ == 'i' and x.op in ('+', '-', '*'):
            a, b = pieces
            alo, ahi = a[0][0], a[-1][1]
            blo, bhi = b[0][0], b[-1][1]
            if x.op == '+':
                lo, hi = alo + blo, ahi + bhi
            elif x.op == '-':
                lo, hi = alo - bhi, ahi - blo
            else:
                terms = (alo*blo, alo*bhi, ahi*blo, ahi*bhi)
                lo, hi = min(terms), max(terms)
            if INT_MIN <= lo <= hi <= INT_MAX:
                return ((lo, hi),)
        if x.typ == 'i' and x.op == '/' and x.a[1].op == 'int' and x.a[1].a[0] > 0:
            d = x.a[1].a[0]
            return ((quot(pieces[0][0][0], d), quot(pieces[0][-1][1], d)),)
        # Normal interval analysis handles constant arithmetic, bounded mods
        # and verified loop invariants. Missing metadata means full i64.
        return (getattr(x, '_range', UNKNOWN),)
    def block(b, incoming):
        env = dict(incoming)
        for s in b.a[0]:
            if env is None: break
            op, a = s.op, s.a
            if op in ('decl', 'set'):
                value = expr(a[-1], env)
                env[a[0]] = value if a[-1].typ == 'i' else FULL
            elif op in ('return', 'print', 'callstmt'):
                expr(a[0], env)
                if op == 'return': return None
            elif op == 'block':
                env = block(s, env)
            elif op == 'if':
                expr(a[0], env)
                yes, no = guarded(a[0], True, env), guarded(a[0], False, env)
                env = merged(block(a[1], yes) if yes is not None else None,
                             block(a[2], no) if no is not None else None)
            elif op == 'while':
                changed = writes(a[1])
                stable = {k:v for k,v in env.items() if k not in changed}
                expr(a[0], stable)
                head = guarded(a[0], True, stable)
                if head is not None: block(a[1], head)
                env = guarded(a[0], False, stable)
            else:
                raise ValueError('unknown division analysis statement ' + op)
        return env
    if f.body.op == 'block':
        block(f.body, {})
    else:
        expr(f.body, {})
