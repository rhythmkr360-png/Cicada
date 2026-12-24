"""Precompute value-only bounds for ordinary rotated integer loops at native -O3.

This is deliberately not arbitrary LICM: no memory, division, casts, calls,
floating arithmetic or branch-dependent range facts are ever speculated.
"""
from copy import copy
from dataclasses import replace
from optimizer import CMP, node, walk


def _map(x, fn):
    """Keep identity (and thus attached proofs) on unmodified subtrees."""
    def visit(a):
        if hasattr(a, 'op'):
            return fn(a)
        if isinstance(a, tuple):
            v = tuple(visit(z) for z in a)
            return a if all(i is j for i, j in zip(v, a)) else v
        return a
    args = tuple(visit(a) for a in x.a)
    if all(i is j for i, j in zip(args, x.a)):
        return x
    y = copy(x)
    y.a = args
    return y


def _pair(x):
    return (x.typ == 'i' and x.op in ('+', '-', '*')
            and all(a.op in ('var', 'int') for a in x.a)
            and any(a.op == 'var' for a in x.a))


def hoist_loop_values(f, report):
    # Only attempt loops whose current non-leaf bound blocks the direct
    # native variable/immediate comparison. A function with none is unchanged.
    nodes = list(walk(f.body))
    def potential(x):
        return x.op == 'while' and x.a[0].op in CMP and any(_pair(a) for a in x.a[0].a)
    if len(nodes) > 6000 or not any(potential(x) for x in nodes):
        return f
    slots = {x.a[0] for x in nodes if x.op in ('var', 'decl', 'set')} | set(range(len(f.args)))
    next_id = max(slots, default=-1) + 1
    budget, visits = 16, 24000

    def transform(x):
        nonlocal budget, visits, next_id
        if budget == 0 or visits <= 0:
            return x
        if not potential(x):
            return _map(x, transform)
        cond, body = x.a
        found = list(walk(x))
        visits -= len(found)
        if visits < 0:
            return x
        # A declaration counts as a write, including disjoint reuse of an
        # ID, inlined operands, and nested loops. All remaining used locals
        # must already exist at loop entry in the validated, scoped tree.
        changed = {s.a[0] for s in found if s.op in ('decl', 'set')}
        def stable(z):
            return _pair(z) and not any(a.op == 'var' and a.a[0] in changed for a in z.a)
        bounds = [a for a in cond.a if stable(a)]
        if not bounds:
            return _map(x, transform)
        from buffer_ranges import plan
        if plan(cond, body) is not None:
            # Span versioning already installs a single end cursor. Extending
            # a scratch value's lifetime here only competes for registers.
            return _map(x, transform)
        prefix, bound_keys, slots_by_key = [], set(), {}
        def pair_key(z):
            return (z.op, *((a.op, a.a[0]) for a in z.a))
        def use(z):
            nonlocal budget, next_id
            k = pair_key(z)
            if k not in slots_by_key:
                if budget == 0 or len(prefix) >= 4:
                    return z
                dst = next_id
                next_id += 1
                budget -= 1
                # Construct lifted leaves afresh: a proof attached inside a
                # branch or loop is not valid at its preheader. Signed i64
                # add/sub/mul use the same low 64 bits even on zero-trip paths.
                expr = node(z, z.op, *(node(a, a.op, *a.a) for a in z.a))
                prefix.append(node(z, 'decl', dst, 'i', expr, typ='i'))
                slots_by_key[k] = dst
            return node(z, 'var', slots_by_key[k])
        def body_use(z):
            if z.op == 'while':
                return z  # each nested loop gets its own immediately enclosing preheader
            if stable(z) and (pair_key(z) in bound_keys or
                              z.op == '*' and all(a.op == 'var' for a in z.a)):
                return use(z)
            return _map(z, body_use)
        for z in bounds:
            bound_keys.add(pair_key(z))
        cond2 = _map(cond, lambda a: use(a) if stable(a) else a)
        body2 = _map(body_use(body), transform)
        report['hoisted_integer_loop_bounds'] = report.get('hoisted_integer_loop_bounds', 0) + sum(
            k in bound_keys for k in slots_by_key)
        report['hoisted_integer_loop_products'] = report.get('hoisted_integer_loop_products', 0) + sum(
            k not in bound_keys for k in slots_by_key)
        return node(x, 'block', (*prefix, node(x, 'while', _map(cond2, transform), body2)))

    b = transform(f.body)
    return f if b is f.body else replace(f, body=b)
