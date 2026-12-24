"""Readable, bounded iteration forms; lower to the existing typed NRL1 AST.

The source names are contextual: old aliases/variables named for, map and
fold remain ordinary identifiers. No callbacks, hidden library or new opcode.
"""
from __future__ import annotations
from contextlib import contextmanager
from copy import deepcopy
import array_transforms
import array_windows

# Legacy extrema words are input spellings only, not separate operations.
EXTREMA={'top':'top','bottom':'bottom','argmin':'bottom','argmax':'top'}
PREDICATES=('count','any','all','find')
TRANSFORMS=('sort','reverse','unique')
VALUES=('map','fold','sum','scan','filter','zip',*TRANSFORMS,*EXTREMA,*PREDICATES,'min','max','clamp')
KINDS=('for',*VALUES)
ARRAY_ITER=('for','map','sum','fold','scan','filter',*EXTREMA,*PREDICATES)
IDENTITY=('sum',*EXTREMA)


def projected_of_at(tokens,i):
    if i+2>=len(tokens):return False
    if tokens[i].val.isidentifier() and tokens[i+1].val=='of' and tokens[i+2].val.isidentifier():
        return True
    return (i+4<len(tokens) and tokens[i].val.isidentifier() and tokens[i+1].val==','
            and tokens[i+2].val.isidentifier() and tokens[i+3].val=='of' and tokens[i+4].val.isidentifier())


def of_at(tokens,i,identity=False):
    # Existing labels named of/in remain valid in old range syntax.
    return projected_of_at(tokens,i) or (identity and i+1<len(tokens)
            and tokens[i].val=='of' and tokens[i+1].val.isidentifier() and tokens[i+1].val!='in')



def form_at(p, kinds):
    k=p.peek()
    if not p.named_mode or k not in kinds:return None
    return k if matches(p.ts,p.i) else None


def rolling_at(tokens,i):
    return i+6<len(tokens) and tokens[i].val=='for' and tokens[i+1].val.isidentifier() and tokens[i+2].val==',' and tokens[i+3].val.isidentifier() and tokens[i+4].val=='in' and tokens[i+5].val=='rolling' and tokens[i+6].val=='('


def matches(tokens,i):
    if i+2>=len(tokens):return False
    kind=tokens[i].val
    if array_windows.form_at(tokens,i):return True
    if kind in ('min','max','clamp',*TRANSFORMS):return tokens[i+1].val=='of'
    if kind=='zip':
        return (i+4<len(tokens) and tokens[i+1].val.isidentifier() and tokens[i+2].val==','
                and tokens[i+3].val.isidentifier() and tokens[i+4].val=='in')
    if kind in ARRAY_ITER and kind not in ('fold','scan') and of_at(tokens,i+1,kind in IDENTITY):return True
    return kind in KINDS and tokens[i+1].val.isidentifier() and (tokens[i+2].val==('=' if kind in ('fold','scan') else 'in') or rolling_at(tokens,i))


def used_forms(tokens):
    return sorted({('rolling' if rolling_at(tokens,i) else array_windows.form_at(tokens,i) or t.val) for i,t in enumerate(tokens) if matches(tokens,i)})


def card(kinds):
    if not kinds:return ''
    parts=[]
    if 'for' in kinds:parts.append('for j in [lo,]hi{body}, readonly j.')
    if 'rolling' in kinds:parts.append('for j,total in rolling(A,width){body}: checked I; width once, empty if <=0 or >l(A); readonly start j/total wrap64; no writes or rebinding A.')
    windows=array_windows.card(kinds)
    if windows:parts.append(windows)
    if set(kinds)&{'min','max'}:parts.append('min/max of a,b: numeric, evaluate both once LTR, strict comparison keeps first on tie/unordered.')
    if 'map' in kinds:parts.append('map j in n:E builds fresh array; negative n traps.')
    if 'fold' in kinds:parts.append('fold acc=seed,j in [lo,]hi:E updates scalar acc.')
    if 'scan' in kinds:parts.append('scan acc=seed,j in n:E: n post-update acc=E values; seed before n.')
    if 'filter' in kinds:parts.append('filter j in n:P:E: stable exact array; P:b once/j, E only if true; scratch n.')
    if 'zip' in kinds:parts.append('zip x,y in A,B:E: fresh array, read pair LTR to min lengths; E once/pair.')
    if 'sort' in kinds:parts.append('sort of A: fresh stable ascending numeric copy; NaNs last; O(n log n).')
    if 'reverse' in kinds:parts.append('reverse of A: fresh reversed scalar array.')
    if 'unique' in kinds:parts.append('unique of A: fresh sorted distinct numeric values; NaNs coalesce, first equal retained.')
    if 'sum' in kinds:parts.append('sum j in [lo,]hi:E adds i/d terms in order from +0; typed (or direct nested sum/map/fold term).')
    # Describe only the user's actual spellings, including historical source.
    # Several spellings still share a single explanation in a mixed edit.
    extrema=[k for k in EXTREMA if k in kinds]
    if extrema:
        what='/'.join('greatest' if EXTREMA[k]=='top' else 'least' for k in extrema)
        parts.append('/'.join(extrema)+' j in [lo,]hi:E returns the i index, not the value, of the '+what+' i/d score; first tie, -1 empty; strict comparisons.')
    if 'count' in kinds:parts.append('count j in [lo,]hi:P returns i number of true b predicates; empty 0.')
    if 'any' in kinds:parts.append('any j in [lo,]hi:P returns b, stops at first true b predicate; empty false.')
    if 'all' in kinds:parts.append('all j in [lo,]hi:P returns b, stops at first false b predicate; empty true.')
    if 'find' in kinds:parts.append('find j in [lo,]hi:P: i first true P:b index (stop); -1 miss or index.')
    if 'clamp' in kinds:parts.append('clamp of x,lo,hi: same-type i/d; once LTR, apply lower then upper via strict comparisons.')
    if set(kinds)&{'for','fold','sum',*EXTREMA,*PREDICATES}:parts.append('Ascending i range [lo=0,hi), bounds once LTR.')
    elif 'map' in kinds and not set(kinds)&{'scan','filter'}:parts.append('Ascending j=0..n-1; i count once.')
    if set(kinds)&{'scan','filter'}:parts.append('Array j=0..n-1; n:i once, negative traps.')
    if set(kinds)&{'map','fold','scan','filter','zip',*TRANSFORMS}:parts.append('Typed initializer/return.')
    return ' '.join(parts)


@contextmanager
def scope(p):
    p.named_scopes.append({})
    try:yield
    finally:p.named_scopes.pop()


def bounds(p,n,kind):
    label=p.name()
    p.need('in')
    first=p.expr()
    if kind not in ('map','scan','filter') and p.accept(','):
        return label,first,p.expr()
    return label,n('int',0),first


def array_bounds(p,n,kind):
    # A statically named source, not a materialized slice or an aliasing
    # array object. Optional explicit endpoints are ordinary i64 bounds.
    index=element=None
    if not projected_of_at(p.ts,p.i):
        p.need('of')
    else:
        first=p.name()
        if p.accept(','):index,element=first,p.name()
        else:element=first
        p.need('of')
    source=p.local_name(p.name())
    if p.accept('['):
        if kind in ('map','scan','filter'):p.fail('allocated of forms use a whole named array; windows are scalar or for only')
        lo=p.expr();p.need(':');hi=p.expr();p.need(']')
        p.shortcuts.add('array_window')
    else:lo,hi=n('int',0),n('length',n('var',source))
    p.shortcuts.update(('array_of','array_identity' if element is None else 'array_projection'))
    if kind=='for':p.shortcuts.add('array_body')
    if kind in ('map','scan','filter'):p.shortcuts.add('array_alloc')
    return (source,index,element),lo,hi


def binding(p,n,iterator,idx):
    source,label,element=iterator
    if label is not None:p.attach_name(label,idx)
    read=n('element',n('var',source),n('var',idx))
    if element is None:return [],None,read
    elem=p.bind_name(element)
    return [n('decl',elem,'',read)],elem,read


def inline_first_projection(p,expr,elem,read):
    # A single first-evaluated occurrence can use the original access
    # directly. This avoids obstructing existing native read/reduction
    # optimizations while keeping the read ahead of all effectful terms.
    # Multiple uses, non-leading operands, or an unused value keep the
    # original once-per-index snapshot declaration.
    from aggregate_types import walk
    if elem is None:return False
    uses=[x for x in walk(expr) if x.op=='var' and x.a[0]==elem]
    if len(uses)!=1:return False
    first=expr
    while True:
        if first.op in ('+','-','*','/','%','<','<=','>','>=','==','!=','&&','||'):first=first.a[0]
        elif first.op in ('cast','neg','not','sqrt'):first=first.a[-1]
        else:break
    if first is not uses[0]:return False
    first.op,first.a=read.op,read.a
    # If this snapshot was the most recent private slot (ordinary pure
    # expression parsing allocates none), avoid a needless slot-number gap.
    if p.next_named_slot==elem+1:p.next_named_slot-=1
    return True


def counter(p,n,begin,end):
    idx,limit=p.fresh_slot(),p.fresh_slot()
    return idx,limit,[n('decl',idx,'i',begin),n('decl',limit,'i',end)]


def advance(n,idx):
    return n('set',idx,n('+',n('var',idx),n('int',1)))


def loop(n,idx,limit,body):
    return n('while',n('<',n('var',idx),n('var',limit)),n('block',tuple(body)))


def for_stmt(p,n):
    if rolling_at(p.ts,p.i):return rolling_stmt(p,n)
    window=array_windows.form_at(p.ts,p.i)
    p.need('for')
    if window:return array_windows.lower(p,n,window,'for')
    if of_at(p.ts,p.i):return for_array(p,n)
    label,begin,end=bounds(p,n,'for')
    idx,limit,stmts=counter(p,n,begin,end)
    # Advance the private counter *before* entering the body: a direct return
    # in the body does not introduce an unreachable generated increment.
    with scope(p):
        visible=p.bind_name(label);p.readonly_slots.add(visible)
        try:body=p.control_body()
        finally:p.readonly_slots.discard(visible)
    stmts.append(loop(n,idx,limit,[n('decl',visible,'i',n('var',idx)),advance(n,idx),body]))
    return n('block',tuple(stmts))


def for_array(p,n):
    iterator,begin,end=array_bounds(p,n,'for')
    source,label,element=iterator
    idx,limit,stmts=counter(p,n,begin,end)
    with scope(p):
        # The visible index is a separate scalar, so advancing the hidden
        # counter before the body keeps an early return safe and unambiguous.
        visible=p.bind_name(label) if label is not None else p.fresh_slot()
        elem=p.bind_name(element)
        readonly={source,visible,elem}
        added=readonly-p.readonly_slots
        p.readonly_slots.update(added)
        try:body=p.control_body()
        finally:p.readonly_slots.difference_update(added)
    # Match the ordinary indexed-loop shape with a cached first scalar
    # declaration, so all existing native cursor/descriptor passes apply.
    read=n('decl',elem,'',n('element',n('var',source),n('var',visible)))
    body=n('block',(read,*body.a[0]))
    stmts.append(loop(n,idx,limit,[n('decl',visible,'i',n('var',idx)),advance(n,idx),body]))
    return n('block',tuple(stmts))


def rolling_stmt(p,n):
    # Checked ownership freezes the named source in each user body; no handle
    # alias/copy, and no new runtime/wire instruction is introduced.
    p.need('for');start=p.name();p.need(',');total=p.name()
    p.need('in');p.need('rolling');p.need('(')
    source=p.local_name(p.name());p.need(',');width=p.expr();p.need(')')
    v=lambda s:n('var',s)
    int_=lambda x:n('int',x)
    block=lambda *ss:n('block',tuple(ss))
    decl=lambda s,x:n('decl',s,'i',x)
    w,length,init,acc,idx,limit=(p.fresh_slot() for _ in range(6))
    at=lambda j:n('element',v(source),j)
    with scope(p):
        j=p.bind_name(start);s=p.bind_name(total)
        p.readonly_slots.update((j,s))
        try:body=p.control_body()
        finally:p.readonly_slots.difference_update((j,s))
    p.rolling_loans.append((j,source))
    # Require an actual I array through dynamic indexing and i addition; a
    # record needs a literal field index, and D/B elements fail arithmetic.
    # The width is evaluated once before observing length.
    fill=loop(n,init,w,[n('set',acc,n('+',v(acc),at(v(init)))),advance(n,init)])
    # On each following iteration, update only after the preceding user body
    # survived. The sums are modulo i64; reassociation is exact in this ring.
    outgoing=at(n('-',v(idx),int_(1)))
    incoming=at(n('-',n('+',v(idx),v(w)),int_(1)))
    slide=n('if',n('>',v(idx),int_(0)),
            block(n('set',acc,n('+',n('-',v(acc),outgoing),incoming))),block())
    user=block(decl(j,v(idx)),decl(s,v(acc)),advance(n,idx),body)
    run=block(decl(acc,int_(0)),decl(init,int_(0)),fill,
              decl(idx,int_(0)),decl(limit,n('+',n('-',v(length),v(w)),int_(1))),
              loop(n,idx,limit,[slide,user]))
    valid=n('&&',n('>',v(w),int_(0)),n('<=',v(w),v(length)))
    return block(decl(w,width),decl(length,n('length',v(source))),n('if',valid,run,block()))


def scalar_extreme(p,n,kind,ty):
    if ty not in ('','i','d','t'):
        p.fail('min/max of requires a numeric result type')
    p.need('of');left=p.expr();p.need(',');right=p.expr()
    result=p.fresh_slot();other=p.fresh_slot()
    v=lambda s:n('var',s)
    block=lambda *ss:n('block',tuple(ss))
    # The declared result is the first value. Ordinary ordered comparisons
    # reject nonnumeric values and enforce exact matching score types.
    return [n('decl',result,ty,left),n('decl',other,ty,right),
            n('if',n('<' if kind=='min' else '>',v(other),v(result)),
              block(n('set',result,v(other))),block())],result


def extremum(p,n,kind,result,idx,limit,expr,stmts,reads=()):
    # Evaluate the first score only if nonempty. Keep a separate best score
    # and scan the remaining indices once, using ordinary strict comparison.
    # No float reassociation or artificial initial value/sentinel score.
    best=p.fresh_slot();score=p.fresh_slot()
    v=lambda j:n('var',j)
    block=lambda *ss:n('block',tuple(ss))
    remember=n('if',n('<' if kind=='bottom' else '>',v(score),v(best)),
               block(n('set',best,v(score)),n('set',result,v(idx))),block())
    first_expr=deepcopy(expr);first_reads=[]
    if reads:
        # The first score and later scores have nested lexical scopes.
        # Use a different scalar snapshot slot in the first scope.
        from aggregate_types import walk
        old=reads[0].a[0];fresh=p.fresh_slot()
        first_reads=[n('decl',fresh,'',deepcopy(reads[0].a[-1]))]
        for x in walk(first_expr):
            if x.op=='var' and x.a[0]==old:x.a=(fresh,)
    remaining=loop(n,idx,limit,[*reads,n('decl',score,'',expr),remember,advance(n,idx)])
    first=block(*first_reads,n('decl',best,'',first_expr),n('set',result,v(idx)),advance(n,idx),remaining)
    stmts.append(n('if',n('<',v(idx),v(limit)),first,block()))
    return stmts,result


def array_query(p,n,kind,ty):
    # A private scalar accumulator or owned scratch buffer remains invisible
    # to source names. All allocations and releases are ordinary AST nodes.
    if ty not in ('I','D','B','a'):
        p.fail(kind+' requires an array result type (use a typed declaration or return)')
    result=p.fresh_slot()
    v=lambda slot:n('var',slot)
    decl=lambda slot,t,x:n('decl',slot,t,x)
    block=lambda *ss:n('block',tuple(ss))
    prefix=[]
    if kind=='scan':
        seed_name=p.name();p.need('=');seed=p.expr();p.need(',')
        acc=p.fresh_slot()
        prefix.append(decl(acc,'t' if ty=='a' else ty.lower(),seed))
    iterator=None;reads=[]
    if of_at(p.ts,p.i):iterator,lo,hi=array_bounds(p,n,kind)
    else:label,lo,hi=bounds(p,n,kind)
    idx,limit,ss=counter(p,n,lo,hi)
    prefix.extend(ss)
    p.need(':')
    with scope(p):
        if iterator:reads,elem,read=binding(p,n,iterator,idx)
        else:p.attach_name(label,idx)
        if kind=='scan':p.attach_name(seed_name,acc)
        expr=p.expr()
        if kind=='filter':
            p.need(':');element=p.expr()
        elif iterator and inline_first_projection(p,expr,elem,read):reads=[]
    if kind=='scan':
        prefix.append(decl(result,ty,n('array_new',ty,v(limit))))
        step=n('set',acc,expr)
        store=n('element_set',v(result),v(idx),v(acc))
        prefix.append(loop(n,idx,limit,[*reads,step,store,advance(n,idx)]))
        return prefix,result
    # Never evaluate a predicate or mapped value twice, including when the
    # expression mutates borrowed inputs. A scratch array captures exactly
    # the accepted values, not merely a selection bitmap or count.
    scratch,used,copy=(p.fresh_slot() for _ in range(3))
    prefix.extend([decl(scratch,ty,n('array_new',ty,v(limit))),
                   decl(used,'i',n('int',0))])
    accepted=block(n('element_set',v(scratch),v(used),element),advance(n,used))
    prefix.append(loop(n,idx,limit,[*reads,n('if',expr,accepted,block()),advance(n,idx)]))
    prefix.extend([decl(result,ty,n('array_new',ty,v(used))),decl(copy,'i',n('int',0))])
    store=n('element_set',v(result),v(copy),n('element',v(scratch),v(copy)))
    prefix.extend([loop(n,copy,used,[store,advance(n,copy)]),
                   n('callstmt',n('release',v(scratch)))])
    return prefix,result


def map_body(p,n,result,idx):
    # The newly allocated result is not a source-visible owner until this
    # entire form completes. Disallow outer returns from the map body, so no
    # path abandons that owner. Normal nested ownership/loop checks apply.
    import scoped_cleanup
    from aggregate_types import walk
    p.need('{')
    p.named_scopes.append({})
    p.cleanup_scopes.append([])
    p.readonly_slots.add(idx)
    p.shortcuts.add('map_block')
    try:
        ss=[]
        # The terminal yield is a contextual keyword in this new body only.
        while p.peek()!='yield':
            if p.peek() in ('}','<eof>'):p.fail('map block requires a final yield E;')
            stmt=p.stmt()
            nodes=list(stmt) if isinstance(stmt,tuple) else [stmt]
            if any(x.op=='return' for s in nodes for x in walk(s)):
                p.fail('return inside map block is not allowed; use final yield')
            ss.extend(nodes)
        p.need('yield');element=p.expr();p.need(';');p.need('}')
        ss.append(n('element_set',n('var',result),n('var',idx),element))
        # Evaluate/store the yielded value while local using owners remain
        # live; release them before the next iteration.
        scoped_cleanup.end_scope(p,n,ss)
        return n('block',tuple(ss))
    finally:
        p.readonly_slots.discard(idx)
        p.cleanup_scopes.pop()
        p.named_scopes.pop()


def value(p,n,ty):
    """Returns lowered statements and an unbound result slot for this scope."""
    window=array_windows.form_at(p.ts,p.i)
    spelling=p.take()
    if window:return array_windows.lower(p,n,window,'map',ty)
    kind=EXTREMA.get(spelling,spelling)
    if kind in ('min','max'):return scalar_extreme(p,n,kind,ty)
    if kind in ('scan','filter'):return array_query(p,n,kind,ty)
    if kind in TRANSFORMS:return array_transforms.transform(p,n,kind,ty)
    if kind=='zip':return array_transforms.zip_values(p,n,ty,scope)
    if kind=='clamp':
        if ty not in ('','i','d','t'):p.fail('clamp of requires a numeric result type')
        p.need('of');x=p.expr();p.need(',');lo=p.expr();p.need(',');hi=p.expr()
        result,low,high=(p.fresh_slot() for _ in range(3))
        v=lambda slot:n('var',slot)
        def set_if(op,bound):
            return n('if',n(op,v(result),v(bound)),n('block',(n('set',result,v(bound)),)),n('block',()))
        return [n('decl',result,ty,x),n('decl',low,ty,lo),n('decl',high,ty,hi),
                set_if('<',low),set_if('>',high)],result
    if kind=='map' and ty not in ('I','D','B','a'):
        p.fail('map requires an array result type (use a typed declaration or return)')
    if kind=='fold' and ty not in ('i','d','b','t'):
        p.fail('fold requires a scalar result type (use a typed declaration or return)')
    if kind=='sum' and ty not in ('i','d','t'):
        p.fail('sum requires integer or double result type (use a typed declaration or return)')
    if kind in ('top','bottom','find') and ty not in ('','i'):
        p.fail(spelling+' returns an integer index')
    if kind=='count' and ty not in ('','i'):p.fail('count returns an integer')
    if kind in ('any','all') and ty not in ('','b'):p.fail(kind+' returns a boolean')
    result=p.fresh_slot()
    seed_name=None;stmts=[]
    if kind=='fold':
        seed_name=p.name();p.need('=')
        seed=p.expr();p.need(',')
        stmts.append(n('decl',result,ty,seed))
    elif kind=='sum':
        zero=n('int',0) if ty=='i' else n('float',0.0) if ty=='d' else n('cast','t',n('int',0))
        stmts.append(n('decl',result,ty,zero))
    elif kind in ('top','bottom','count','find'):
        stmts.append(n('decl',result,'i',n('int',0 if kind=='count' else -1)))
    elif kind in ('any','all'):
        stmts.append(n('decl',result,'b',n('bool',kind=='all')))
    iterator=None;reads=[]
    if of_at(p.ts,p.i,kind in ('top','bottom','sum')):iterator,lo,hi=array_bounds(p,n,kind)
    else:name,lo,hi=bounds(p,n,kind)
    idx,limit,prefix=counter(p,n,lo,hi)
    stmts.extend(prefix)
    if kind=='map':
        stmts.append(n('decl',result,ty,n('array_new',ty,n('var',limit))))
        if p.peek()=='{':
            with scope(p):
                added=set()
                if iterator:
                    p.shortcuts.add('array_body')
                    reads,elem,_=binding(p,n,iterator,idx)
                    added={iterator[0],elem}-p.readonly_slots
                    p.readonly_slots.update(added)
                else:p.attach_name(name,idx)
                try:body=map_body(p,n,result,idx)
                finally:p.readonly_slots.difference_update(added)
            if reads:body=n('block',(*reads,*body.a[0]))
            stmts.append(loop(n,idx,limit,[body,advance(n,idx)]))
            return stmts,result
    # Neither loop local is visible in the seed/bounds or after the form.
    nested=[]
    with scope(p):
        if seed_name is not None:p.attach_name(seed_name,result)
        if iterator:reads,elem,read=binding(p,n,iterator,idx)
        else:p.attach_name(name,idx)
        if iterator and elem is None:
            expr=read
        else:
            p.need(':')
            # A directly nested sum is an entire typed element/term, not an
            # arbitrary expression hoisted through short-circuit or call operands.
            if kind in ('map','sum','fold') and form_at(p,('sum',)):
                element=('t' if ty=='a' else ty.lower()) if kind=='map' else ty
                nested,nested_result=value(p,n,element)
                expr=n('var',nested_result)
            else:expr=p.expr()
            if iterator and not nested and inline_first_projection(p,expr,elem,read):reads=[]
    if kind in ('top','bottom'):
        return extremum(p,n,kind,result,idx,limit,expr,stmts,reads)
    if kind=='find':
        found=p.fresh_slot()
        v=lambda slot:n('var',slot)
        stmts.append(n('decl',found,'b',n('bool',False)))
        cond=n('&&',n('<',v(idx),v(limit)),n('not',v(found)))
        step=n('if',expr,n('block',(n('set',result,v(idx)),n('set',found,n('bool',True)))),n('block',()))
        stmts.append(n('while',cond,n('block',(*reads,step,advance(n,idx)))))
        return stmts,result
    if kind=='count':
        # Ordinary if checks that the predicate is b. Evaluate it once/visit.
        step=n('if',expr,n('block',(advance(n,result),)),n('block',()))
        stmts.append(loop(n,idx,limit,[*reads,step,advance(n,idx)]))
        return stmts,result
    if kind in ('any','all'):
        # Test the accumulated boolean before entering the next iteration.
        # No later predicate call/array read/trap occurs once decided.
        keep=n('var',result) if kind=='all' else n('not',n('var',result))
        cond=n('&&',n('<',n('var',idx),n('var',limit)),keep)
        stmts.append(n('while',cond,n('block',(*reads,n('set',result,expr),advance(n,idx)))))
        return stmts,result
    if kind=='sum':
        step=n('set',result,n('+',n('var',result),expr))
    elif kind=='fold':step=n('set',result,expr)
    else:step=n('element_set',n('var',result),n('var',idx),expr)
    stmts.append(loop(n,idx,limit,[*reads,*nested,step,advance(n,idx)]))
    return stmts,result
