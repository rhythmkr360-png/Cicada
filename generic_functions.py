"""Explicit, one-element-type function families for the reference frontend.

The compiler rewrites typed AST positions, never arbitrary text or literals.
The resulting function nodes are normal format-1 Niral. This module has no
runtime ABI, target-specific behavior, or global specialization counter.
"""
from dataclasses import replace
import hashlib


def expand(proto, aliases, source, *, args_type, error):
    types = (*proto.args, proto.ret)
    if not any(t in ('t', 'a') or t.startswith('r(') and 't' in t for t in types):
        raise error('generic signature must use t, a, or a record field t')
    start, end = proto.span
    source_hash = hashlib.sha256(source[start:end].encode('utf-8')).hexdigest()
    result = []
    for element, fid in aliases:
        def typ(t):
            if t == 't': return element
            if t == 'a': return element.upper()
            if t.startswith('r('): return t.replace('t', element)
            return t

        def bind(x, depth=0):
            if depth > 200: raise error(f'@{fid}: AST nesting too deep')
            def value(v):
                if isinstance(v, type(x)): return bind(v, depth+1)
                if isinstance(v, tuple): return tuple(value(y) for y in v)
                return v
            a = list(x.a)
            if x.op == 'generic_self':
                return type(x)('call', (fid, value(a[0])))
            if x.op == 'named_call' and a[1]=='t':
                a[1]=element
            if x.op == 'import_call' and a[2]=='t':
                a[2]=element
            if x.op in ('cast','array_new','record_new'): a[0] = typ(a[0])
            elif x.op == 'decl': a[1] = typ(a[1])
            return type(x)(x.op, tuple(value(v) for v in a))
        result.append(replace(proto,id=fid,args=args_type([typ(a) for a in proto.args]),
                              ret=typ(proto.ret),body=bind(proto.body),
                              generic=(element,aliases,source_hash)))
    return result


def patch_text(original, source, expr, definition, expect, parser, error):
    """Replace the one source declaration; caller rechecks the full program/graph."""
    if source is None or not original.generic:
        raise error('generic edits require the original text template')
    _, aliases, before = original.generic
    if expr is not None or definition is None:
        raise error('shared generic source: use --definition with the entire template')
    if expect and expect != before:
        raise error('template digest mismatch; use generic.source_sha256 from edit-context')
    proposed = parser(definition).program()
    if (len(proposed) != len(aliases) or
        any(not f.generic or f.generic[1] != aliases for f in proposed)):
        raise error('replace exactly one complete template preserving the ordered element types and stable IDs')
    a,b=original.span; left,right=proposed[0].span
    # Use only the declaration, not a second input's trailing line comment.
    new_text=definition[left:right]
    return source[:a]+new_text+source[b:], [i for _,i in aliases], before, proposed[0].generic[2]


def family_context(rows, fid):
    """Source edits affect every explicit variant, including each one's callers."""
    g=rows[fid]['generic']; base=fid-g['local_ids'][g['element']]
    ids=[base+i for i in g['local_ids'].values()]
    affected=set(ids); work=list(ids)
    while work:
        for caller in rows[work.pop()]['called_by']:
            if caller not in affected:
                affected.add(caller);work.append(caller)
    return {**g,'ids':ids,'affected_tests':sorted(i for i in affected if rows[i]['test'])}
