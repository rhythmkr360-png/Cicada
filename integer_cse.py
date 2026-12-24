"""Reuse repeated constant integer quotients in straight-line loop blocks.

Candidates read only a local and a positive power-of-two literal and cannot
trap. A write ends the value's lifetime. Control-flow statements and inlined
bodies are barriers to sharing; each inlined body can be optimized separately.
Replacements never leak between branches or iterations.
"""
from collections import defaultdict
from dataclasses import replace

from optimizer import node, reads, walk, writes


def _candidate(x):
    if x.op not in ('/', '%') or x.typ != 'i':
        return None
    lhs, rhs = x.a
    if lhs.op != 'var' or rhs.op != 'int':
        return None
    divisor = rhs.a[0]
    if divisor > 1 and not divisor & (divisor - 1):
        return x.op, lhs.a[0], divisor
    return None


def reuse_integer_quotients(f, report):
    if f.body.op != 'block' or not any(_candidate(x) for x in walk(f.body)):
        return f
    used = set(range(len(f.args))) | reads(f.body) | writes(f.body)
    next_id = max(used, default=-1) + 1
    budget = 8

    def run(stmts):
        nonlocal budget, next_id
        if not budget or not stmts:
            return stmts
        versions = defaultdict(int)
        groups = defaultdict(list)
        for i, stmt in enumerate(stmts):
            for x in walk(stmt):
                key = _candidate(x)
                if key is not None:
                    groups[key, versions[key[1]]].append((i, x))
            for slot in writes(stmt):
                versions[slot] += 1
        prefix = defaultdict(list)
        replacements = {}
        # Prioritize higher reuse; three uses avoids a cache for a single
        # duplicate that could cost more than an extra cheap shift.
        for sites in sorted(groups.values(), key=len, reverse=True):
            if len(sites) < 3 or not budget:
                break
            i, x = sites[0]
            slot = next_id
            next_id += 1
            budget -= 1
            prefix[i].append(node(x, 'decl', slot, 'i', x))
            for j, expr in sites:
                replacements[j, id(expr)] = slot
            report['cached_integer_quotients'] = report.get('cached_integer_quotients', 0) + 1
            report['reused_integer_quotients'] = report.get('reused_integer_quotients', 0) + len(sites) - 1
        if not prefix:
            return stmts

        def subst(x, i):
            slot = replacements.get((i, id(x)))
            if slot is not None:
                return node(x, 'var', slot)
            def cv(a):
                if hasattr(a, 'op'):
                    return subst(a, i)
                if isinstance(a, tuple):
                    return tuple(cv(y) for y in a)
                return a
            y = node(x, x.op, *(cv(a) for a in x.a))
            if hasattr(x, '_range'):
                y._range = x._range
            return y

        return [s for i, stmt in enumerate(stmts) for s in (*prefix[i], subst(stmt, i))]

    def nested(x, hot):
        if x.op == 'inline':
            return node(x, 'inline', block(x.a[0], hot))
        def cv(a):
            if hasattr(a, 'op'):
                return nested(a, hot)
            if isinstance(a, tuple):
                return tuple(cv(y) for y in a)
            return a
        y = node(x, x.op, *(cv(a) for a in x.a))
        if hasattr(x, '_range'):
            y._range = x._range
        return y

    def block(b, hot=False):
        body = []
        pending = []
        for stmt in b.a[0]:
            op, a = stmt.op, stmt.a
            if hot and op in ('decl', 'set', 'print', 'callstmt', 'return') and not any(
                    x.op == 'inline' for x in walk(stmt)):
                pending.append(stmt)
                continue
            body.extend(run(pending))
            pending.clear()
            if op == 'if':
                stmt = node(stmt, op, nested(a[0], hot), block(a[1], hot), block(a[2], hot))
            elif op == 'while':
                stmt = node(stmt, op, nested(a[0], hot), block(a[1], True))
            elif op == 'block':
                stmt = block(stmt, hot)
            elif any(x.op == 'inline' for x in walk(stmt)):
                stmt = nested(stmt, hot)
            body.append(stmt)
        body.extend(run(pending))
        return node(b, 'block', tuple(body))

    body = block(f.body)
    return replace(f, body=body) if budget != 8 else f
