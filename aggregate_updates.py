"""Seeded accumulator updates in an ordinary ordered loop.

These statements are only named-source shorthand. They lower to checked
scalar declarations, comparisons/branches and stores; no new wire opcode,
implicit persistent state, allocation, callback or traversal.
"""
from copy import deepcopy

EXTREME=('top','bottom')
SHORTCUTS={'top_update','bottom_update','extreme_index_update','extreme_score_update','runs_update','runs_body'}


def form_at(p):
    # No new reserved identifiers: every former declaration, assignment,
    # indexing expression or function call of these names still parses.
    if not p.named_mode or p.peek() not in (*EXTREME,'runs'):
        return False
    return (p.i+2<len(p.ts) and p.ts[p.i+1].val.isidentifier()
            and p.ts[p.i+2].val in (':',','))


def target(p):
    name=p.name();slot=p.local_name(name)
    if slot in p.readonly_slots:p.fail('iteration binding is read-only: '+name)
    if slot in p.managed_slots:p.fail('using owner cannot be rebound: '+name)
    return slot


def distinct(p,*slots):
    if len(set(slots))!=len(slots):p.fail('accumulator targets must be distinct locals')


def statement(p,n):
    kind=p.take()
    v=lambda slot:n('var',slot)
    i=lambda x:n('int',x)
    block=lambda *ss:n('block',tuple(ss))
    first=target(p)
    if kind in EXTREME:
        tag=target(p) if p.accept(',') else None
        if tag is not None:distinct(p,first,tag)
        p.need(':');score=p.expr()
        index=None
        if tag is not None:
            p.need(',');index=p.expr()
        p.need(';')
        p.shortcuts.add(kind+'_update')
        if tag is None:p.shortcuts.add('extreme_score_update')
        prefix=[]
        # A scalar local/literal can be reread after an ordered comparison:
        # it cannot have changed, and the comparison has no intervening
        # effects. All other candidate expressions get one private snapshot.
        if score.op not in ('var','int','float','bool'):
            tmp=p.fresh_slot()
            prefix.append(n('decl',tmp,'',score))
            score=v(tmp)
        yes=[n('set',first,deepcopy(score))]
        if tag is not None:
            p.shortcuts.add('extreme_index_update')
            # The winning index is lazy and observes the newly stored score.
            # Adding integer zero is an exact wrap64 identity. The ordinary
            # typed AST therefore requires i for both the index expression
            # and target (including packed input), with no cast, new slot
            # or aggregate move. Existing optimized builds remove the +0.
            yes.append(n('set',tag,n('+',index,i(0))))
        update=n('if',n('>' if kind=='top' else '<',score,v(first)),
                 block(*yes),block())
        return block(*prefix,update) if prefix else update

    p.need(',');events=target(p);p.need(',');longest=target(p)
    distinct(p,first,events,longest)
    p.need(':');predicate=p.condition()
    body=[]
    if p.peek()=='{':
        p.shortcuts.add('runs_body')
        body=list(p.block().a[0])
    else:p.need(';')
    p.shortcuts.add('runs_update')
    # Ordinary i arithmetic and comparisons require all three state slots to
    # be i, with normal wrap64 semantics. The condition (including a chain)
    # is evaluated once before accessing/updating any state.
    step=[n('set',events,n('+',v(events),n('cast','i',n('==',v(first),i(0))))),
          n('set',first,n('+',v(first),i(1))),
          n('if',n('>',v(first),v(longest)),block(n('set',longest,v(first))),block())]
    import named_conditions
    return named_conditions.branch(p,n,predicate,block(*step,*body),block(n('set',first,i(0))))


def card(kinds):
    parts=[]
    keys=[k for k in EXTREME if k+'_update' in kinds]
    if keys:
        tag='extreme_index_update' in kinds
        optional=tag and 'extreme_score_update' in kinds
        target='best'+('[,idx]' if optional else ',idx' if tag else '')
        term='E'+('[,J]' if optional else ',J' if tag else '')
        parts.append('/'.join(keys)+' '+target+':'+term+'; E once; strict '+('/'.join('max' if k=='top' else 'min' for k in keys))+' on seeded i/d best'+(', then lazy idx=J:i on win' if tag else '')+'.')
    if 'runs_update' in kinds:
        parts.append('runs streak,events,longest:P'+('{S} (or ;)' if 'runs_body' in kinds else ';')+
                     ': seeded i; P:b once; true count new run, extend streak, update longest'+(', S' if 'runs_body' in kinds else '')+'; false reset streak.')
    return ' '.join(parts)
