"""Complete blocks and adjacent snapshots, lowered to ordinary named loops."""
FORMS={'blocks','adjacent'}
SHORTCUTS={'stream_map'}


def form_at(tokens,i):
    # Exactly two or three names before in and the contextual call. A
    # historical one-index loop/map calling either named function is untouched.
    if i+6>=len(tokens) or tokens[i].val not in ('for','map'):return None
    j=i+1
    if not tokens[j].val.isidentifier() or tokens[j+1].val!=',' or not tokens[j+2].val.isidentifier():return None
    j+=3
    if j+1<len(tokens) and tokens[j].val==',' and tokens[j+1].val.isidentifier():j+=2
    if j+2>=len(tokens) or tokens[j].val!='in' or tokens[j+1].val not in FORMS or tokens[j+2].val!='(':return None
    return tokens[j+1].val


def card(forms,shared=True):
    parts=[]
    if 'adjacent' in forms:parts.append('[j,]prev,x in adjacent(A): scalar array, j=1..l(A)-1, length once; each element once, prev saved; <2 empty.')
    if 'blocks' in forms:parts.append('[j,]lo,hi in blocks(A,w): aggregate, w:i then l(A), each once; j ordinal, full [j*w,(j+1)*w), w<=0 empty, no tail.')
    if parts and shared:parts.append('Bindings readonly, A named/no rebind; element writes checked.')
    return ' '.join(parts)


def lower(p,n,form,kind,ty=None):
    import declarative as dc
    left_name=p.name();p.need(',');right_name=p.name()
    index_name=None
    if p.accept(','):index_name,left_name,right_name=left_name,right_name,p.name()
    p.need('in');p.need(form);p.need('(')
    source=p.local_name(p.name())
    width_expr=None
    if form=='blocks':p.need(',');width_expr=p.expr()
    p.need(')')
    allocating=kind=='map'
    if allocating and ty not in ('I','D','B','a'):
        p.fail('map requires an array result type (use a typed declaration or return)')

    v=lambda slot:n('var',slot)
    i=lambda x:n('int',x)
    block=lambda *ss:n('block',tuple(ss))
    decl=lambda slot,t,x:n('decl',slot,t,x)
    set_=lambda slot,x:n('set',slot,x)
    at=lambda idx:n('element',v(source),idx)
    prefix=[]
    width=None
    if form=='blocks':
        width=p.fresh_slot();prefix.append(decl(width,'i',width_expr))
    length=p.fresh_slot()
    prefix.append(decl(length,'i',n('length',v(source))))
    # A nonallocating adjacent loop can use the natural second index and
    # array length directly. Allocating forms need an exact nonnegative count.
    natural_adjacent=form=='adjacent' and not allocating
    count=length
    if not natural_adjacent:
        count=p.fresh_slot();prefix.append(decl(count,'i',i(0)))
        if form=='blocks':
            # A partition needs only length, not an element read/slice owner.
            # Positive widths/count bound all endpoint arithmetic.
            prefix.append(n('if',n('>',v(width),i(0)),block(set_(count,n('/',v(length),v(width)))),block()))
        else:
            prefix.append(n('if',n('>',v(length),i(1)),block(set_(count,n('-',v(length),i(1)))),block()))
    result=None
    if allocating:
        p.shortcuts.add('stream_map')
        result=p.fresh_slot()
        prefix.append(decl(result,ty,n('array_new',ty,v(count))))
    idx=p.fresh_slot()
    init=[]
    previous=None
    if form=='adjacent':
        # Read element zero only when a pair will actually be visited.
        # Preserve each snapshot before the body can write the source.
        previous=p.fresh_slot();init.append(decl(previous,'',at(i(0))))
    else:
        # Advance a checked extent by w instead of multiplying j*w every
        # visit. Each hi <= length for complete blocks; no wrap is possible.
        offset=p.fresh_slot();init.append(decl(offset,'i',i(0)))
    init.append(decl(idx,'i',i(1 if natural_adjacent else 0)))

    with dc.scope(p):
        visible=p.bind_name(index_name) if index_name is not None else p.fresh_slot()
        left=p.bind_name(left_name);right=p.bind_name(right_name)
        readonly={source,visible,left,right}
        added=readonly-p.readonly_slots;p.readonly_slots.update(added)
        try:
            if allocating:
                if p.peek()=='{':
                    body=dc.map_body(p,n,result,idx)
                else:
                    p.need(':')
                    nested=[]
                    if dc.form_at(p,('sum',)):
                        nested,sub=dc.value(p,n,'t' if ty=='a' else ty.lower())
                        expression=v(sub)
                    else:expression=p.expr()
                    body=block(*nested,n('element_set',v(result),v(idx),expression))
            else:body=p.control_body()
        finally:p.readonly_slots.difference_update(added)
    if form=='blocks':
        heads=[decl(visible,'i',v(idx)),decl(left,'i',v(offset)),
               decl(right,'i',n('+',v(left),v(width))),set_(offset,v(right))]
    else:
        heads=[decl(visible,'i',v(idx) if natural_adjacent else n('+',v(idx),i(1))),
               decl(left,'',v(previous)),decl(right,'',at(v(visible))),set_(previous,v(right))]
    # As in ordinary for, advance before the user's possibly-returning body.
    # A map's output index is the private ordinal, incremented after store.
    inc=dc.advance(n,idx)
    contents=[*heads,body,inc] if allocating else [*heads,inc,body]
    loop=dc.loop(n,idx,count,contents)
    if form=='adjacent':
        prefix.append(n('if',n('>',v(count),i(1 if natural_adjacent else 0)),block(*init,loop),block()))
    else:prefix.extend((*init,loop))
    return (prefix,result) if allocating else block(*prefix)
