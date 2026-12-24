"""Opt-in readable front-end aliases; ordinary concrete function AST output."""
from __future__ import annotations
from named_vectors import BUILTINS


def alias_key(f):
    if not f.named or not f.named[0]:return None
    return f.named[0]+('.'+f.named[1] if f.named[1] else '')


def select(fs,key,error):
    matches=[f.id for f in fs if alias_key(f)==key]
    if len(matches)>1:raise error('ambiguous source alias: '+str(key)+'; use a numeric or qualified ID')
    return matches[0] if matches else None


def resolve_calls(fs,aliases,error):
    """Resolve forward/recursive aliases after every family is specialized."""
    for f in fs:
        def bind(x,depth=0):
            if depth>200:raise error(f'@{f.id}: AST nesting too deep')
            def arg(v):
                if isinstance(v,type(x)):return bind(v,depth+1)
                if isinstance(v,tuple):return tuple(arg(a) for a in v)
                return v
            if x.op=='named_call':
                name,selector,params=x.a
                targets=aliases.get(name)
                if targets is None:
                    if name in BUILTINS and not selector:return type(x)('vector_builtin',(name,arg(params)))
                    raise error(f'@{f.id}: unknown function alias {name}; use numeric ID for imports')
                if selector not in targets:
                    if not selector:raise error(f'@{f.id}: generic alias {name} needs a concrete .i, .d or .b selector (or .t inside a template)')
                    raise error(f'@{f.id}: alias {name}.{selector} is not a declared specialization')
                return type(x)('call',(targets[selector],arg(params)))
            return type(x)(x.op,tuple(arg(v) for v in x.a))
        f.body=bind(f.body)


def patch_source(original, source, expr, definition, expect, parser, error):
    """Patch a whole named declaration without losing siblings or alias names."""
    if source is None or not original.named:raise error('named edits require original source')
    if expr is not None or definition is None:
        raise error('named source requires --definition with the entire declaration')
    before=original.named[2]
    if expect and expect!=before:
        raise error('named source digest mismatch; inspect named.source_sha256')
    a,b=original.span
    old=parser(source).program()
    ids=[f.id for f in old if f.span==(a,b)]
    fragment=definition.strip()
    if not fragment:raise error('empty named replacement')
    result=source[:a]+fragment+source[b:]
    new=parser(result).program()
    if [f.id for f in old]!=[f.id for f in new]:
        raise error('named patch must preserve all function IDs and declaration order')
    newgroup=[f for f in new if f.id in ids]
    if not newgroup:raise error('missing named declaration')
    span=newgroup[0].span
    if span[0]!=a or not a<span[1]<=a+len(fragment) or any(f.span!=span for f in newgroup):
        raise error('replace exactly one complete named declaration')
    for prev,next_ in zip(old,new):
        if prev.id in ids:
            if (not next_.named or prev.named[:2]!=next_.named[:2]
                or prev.test!=next_.test or prev.script!=next_.script or prev.args!=next_.args or prev.ret!=next_.ret
                or prev.generic[:2]!=next_.generic[:2] or prev.vector_args!=next_.vector_args or prev.vector_ret!=next_.vector_ret):
                raise error('named patch must preserve IDs, aliases, variants and signatures')
        elif prev!=next_ or prev.named!=next_.named:
            # Named vector helpers are expanded before checking/packing. An
            # unchanged caller declaration may acquire a different derived
            # tree when a helper in its original/new dependency set changes.
            if (prev.named!=next_.named or not set(ids).intersection(
                    set(prev.vector_inline_deps)|set(next_.vector_inline_deps))
                    or (prev.args,prev.ret,prev.vector_args,prev.vector_ret,prev.test,prev.script,prev.generic[:2])
                    !=(next_.args,next_.ret,next_.vector_args,next_.vector_ret,next_.test,next_.script,next_.generic[:2])):
                raise error('named replacement changed a different declaration')
    return result,ids,before,newgroup[0].named[2]


def patch_fragment(original, source, pair, expect, parser, error, *, literal_only=False):
    """Replace one unique token-aligned fragment in a named declaration's body.

    Parse the exact final text and require all token neighbors, declaration
    boundaries, headers, shared-family signatures and unrelated declarations
    to survive. A fragment is not an arbitrary whole-file search/replace.
    """
    import hashlib
    import json
    if source is None or not original.named:
        raise error('fragment patch requires named source')
    if not expect:
        raise error('fragment patch requires --expect named.source_sha256')
    if expect!=original.named[2]:
        raise error('named source digest mismatch; inspect named.source_sha256')
    try:values=json.loads(pair)
    except (ValueError,TypeError) as e:raise error('fragment patch expects JSON ["old","new"]') from None
    if (not isinstance(values,list) or len(values)!=2 or
        any(not isinstance(v,str) for v in values)):
        raise error('fragment patch expects JSON ["old","new"]')
    needle,replacement=values
    if not needle or needle==replacement:
        raise error('fragment patch must change a nonempty old fragment')
    if literal_only:
        literal_pair(needle,replacement,parser,error)
    a,b=original.span
    if hashlib.sha256(source[a:b].encode()).hexdigest()!=expect:
        raise error('named source digest mismatch; inspect named.source_sha256')
    c,d=original.bodyspan
    old_parser=parser(source);old=old_parser.program()
    # Every lexical token, including a quoted string, is indivisible. Exclude
    # the declaration body delimiters themselves; the expression must remain
    # an expression and the block must remain enclosed.
    ts=old_parser.ts[:-1]
    header=next((t for t in ts if t.start==c),None)
    if original.script:
        top=c;bottom=d
    else:
        if header is None or header.val not in ('=','{'):
            raise error('fragment patch requires an ordinary named body')
        top=header.end;bottom=d-1 if header.val=='{' else d
    starts={t.start for t in ts if top<=t.start<bottom}
    ends={t.end for t in ts if top<t.end<=bottom}
    hits=[]
    pos=source.find(needle,top,bottom)
    while pos!=-1:
        if pos in starts and pos+len(needle) in ends:
            hits.append(pos)
            if len(hits)>1:raise error('fragment patch is ambiguous in selected body; supply longer context')
        pos=source.find(needle,pos+1,bottom)
    if not hits:raise error('exact token-aligned old fragment not found in selected body')
    at=hits[0];end=at+len(needle);delta=len(replacement)-len(needle)
    wanted=source[:at]+replacement+source[end:]
    # A comment or concatenated token must not swallow surrounding text.
    new_parser=parser(wanted)
    def outside(tokens,lo,hi,shift=0):
        return ([(t.val,t.start,t.end) for t in tokens if t.end<=lo],
                [(t.val,t.start-shift,t.end-shift) for t in tokens if t.start>=hi])
    if outside(ts,at,end)!=outside(new_parser.ts[:-1],at,at+len(replacement),delta):
        raise error('fragment patch changes neighboring tokens')
    if any(t.start<at<t.end or t.start<at+len(replacement)<t.end for t in new_parser.ts[:-1]):
        raise error('fragment patch merges neighboring tokens')
    # All existing shared/generic signature and unrelated-declaration checks
    # still apply, including direct source and project-local alias resolution.
    text,ids,before,after=patch_source(original,source,None,wanted[a:b+delta],expect,parser,error)
    if text!=wanted:
        raise error('fragment patch must preserve exact outer source bytes')
    new=new_parser.program()
    same=[f for f in new if f.id in ids]
    if any(f.span!=(a,b+delta) or f.bodyspan!=(c,d+delta) for f in same):
        raise error('fragment patch escapes the selected declaration body')
    if literal_only:
        compare_literal_bodies(old,new,ids,error)
    return text,ids,before,after


def literal_pair(needle,replacement,parse,error):
    """One lexical scalar literal edit; preserve surrounding trivia exactly."""
    import re
    prefix=':names\n'
    left=parse(prefix+needle).ts[:-1];right=parse(prefix+replacement).ts[:-1]
    def cls(t):
        if re.fullmatch(r'\d+',t):return 'int'
        if re.fullmatch(r'\d+(?:\.\d+(?:[eE][+-]?\d+)?|[eE][+-]?\d+)',t):return 'float'
        if t in ('T','F'):return 'bool'
        return None
    diffs=[(a,b) for a,b in zip(left,right) if a.val!=b.val]
    if len(left)!=len(right) or len(diffs)!=1:
        raise error('literal-only patch changes exactly one numeric or boolean token')
    a,b=diffs[0]
    if cls(a.val) is None or cls(a.val)!=cls(b.val):
        raise error('literal-only patch preserves scalar literal type')
    lo=a.start-len(prefix);hi=a.end-len(prefix)
    if replacement!=needle[:lo]+b.val+needle[hi:]:
        raise error('literal-only patch must preserve all surrounding bytes')


def compare_literal_bodies(old,new,ids,error):
    """Lexical integer IDs/field numbers are not scalar literal edits.

    Declarative lowering may duplicate a user literal across AST sites and
    generic variants; retain the entire shape and non-literal attributes.
    """
    changes=0
    def equivalent(a,b):
        nonlocal changes
        if type(a)!=type(b):return False
        if hasattr(a,'op'):
            if a.op!=b.op:return False
            if a.op in ('int','float','bool') and a.a!=b.a:
                changes+=1;return True
            return equivalent(a.a,b.a)
        if isinstance(a,tuple):
            return len(a)==len(b) and all(equivalent(x,y) for x,y in zip(a,b))
        return a==b
    for a,b in zip(old,new):
        if a.id in ids and not equivalent(a.body,b.body):
            raise error('literal-only patch changed calls, types or AST structure')
    if not changes:
        raise error('literal-only patch did not change a scalar value')
