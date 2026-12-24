"""Model-only reminders for the grammar actually visible in a checked packet.

The source itself supplies examples. The guide spells out the rules one
cannot read off an example (bounds, order, extreme/empty results, ownership).
New declarative forms and shortcuts default to the entire established card.
"""
from __future__ import annotations
import aggregate_updates
import array_windows
import integer_pairs

# Explicit allowlists: never treat a new compiler-recognized form as reviewed.
EXTREMA={'top':'max','bottom':'min','argmax':'max','argmin':'min'}
RANGE={'for','sum','fold','find','count','any','all',*EXTREMA}
ARRAY={'map','scan','filter'}
TRANSFORMS={'sort','reverse','unique','zip'}
KNOWN=RANGE|ARRAY|TRANSFORMS|{'min','max','clamp','rolling'}|array_windows.FORMS
SHORT={'group_decl','multi_print','chain','default_i','single_body','map_block','array_of','array_window','array_identity','array_projection','array_body','array_alloc'}|aggregate_updates.SHORTCUTS|array_windows.SHORTCUTS|{'divmod'}


def render(r,parser,legacy,ownership):
    """Return a semantic card, not an alternative source serialization."""
    units=r['units']; owned=ownership[r['ownership']]
    if r['card']==owned:return owned
    forms={x for u in units for x in u.get('forms',())}
    shortcuts={x for u in units for x in u.get('shortcuts',())}
    streams=bool(forms&array_windows.FORMS)
    concise=streams or 'divmod' in shortcuts
    stream_map='stream_map' in shortcuts
    if forms-KNOWN or shortcuts-SHORT:return legacy(r)
    source=[u for u in units if 'source' in u]
    if not source:return legacy(r)
    lexes=[[t.val for t in parser(u['source'],project_imports=True).ts] for u in source]
    tokens=set().union(*map(set,lexes))
    pairs={(a,b) for lex in lexes for a,b in zip(lex,lex[1:])}
    out=[]
    if any(u['named_mode'] for u in source) and '@' in tokens:
        out.append(('@id:alias(arg[:type])[ret]; default i, extern typed.' if concise else '@id:alias(arg[:type])[ret], omitted=i; foreign explicit.') if 'default_i' in shortcuts else '@id:alias(arg:type)ret.')
    if any(not u['named_mode'] for u in source):out.append('@id(types)ret; $N slots.')
    typeinfo=['i wraps64']
    if tokens&{'d','D','t','a'} or any(x[:1].isdigit() and ('.' in x or 'e' in x.lower()) for x in tokens):
        typeinfo.append('d=f64')
    if tokens&{'b','B','T','F','t','a','==','!=','<=','>=','<','>','&&','||'} or forms&{'find','count','any','all','filter'}:
        typeinfo.append('b=T/F')
    typeinfo.extend(x+'='+x.lower()+'[]' for x in ('I','D','B') if x in tokens)
    out.append(','.join(typeinfo)+'.')
    if 'r' in tokens:out.append('r record.')
    if '[' in tokens:out.append('Bounds-checked A[j].')
    constructors=[x for x in ('I','D','B','a') if (x,'(') in pairs]
    if constructors:
        out.append('/'.join(constructors)+'(n): fresh array'+('' if forms&ARRAY else '; negative n traps')+'.')
    if '!' in tokens:out.append(('! stmt print'+(' ordered' if 'multi_print' in shortcuts else '')+'; expr not.') if concise else '! statement: print'+(' in order' if 'multi_print' in shortcuts else '')+'; expression: not.')

    ops=[]
    for key,label in (('^','return'),('?','if'),('~','while'),('l','length'),('f','release'),('&','test')):
        if key in tokens:ops.append(key+' '+label)
    if (':','=') in pairs:ops.append(':= declare')
    if any(x in tokens for x in ('+=','-=','*=','/=','%=')):ops.append('op= update')
    if ops:out.append(', '.join(ops)+'.')
    if ('@','<') in pairs:out.append('@<i:id,d:id> t/a element/array; .t current type.')
    if any(u['uses'] or u['imports'] for u in units):out.append(':use M; M.export/family.i/d/b/t; @id local.')
    if 'for' in forms and 'array_body' not in shortcuts and not streams:out.append('for index readonly.')
    if 'array_of' in shortcuts:
        if concise:
            rule='in [lo=0,]hi; ' if 'in' in tokens else ''
            rule+='of named A=[0,l(A))'
            if 'array_window' in shortcuts:rule+=' or A[lo:hi] absolute, no clip/copy'
            out.append(rule+'; ascending i [lo,hi), bounds once LTR.')
        else:
            rule='Ascending i [lo,hi), bounds once LTR.'
            if 'in' in tokens:rule+=' in [lo=0,]hi.'
            rule+=' of named A=[0,l(A))'
            if 'array_window' in shortcuts:rule+=' or A[lo:hi] absolute, no clip/copy'
            out.append(rule+'.')
    elif forms&RANGE:
        out.append('in [lo,]hi: ascending i [lo=0,hi), bounds once LTR.')
    # A complete map contract once, not separate copies for ordinary
    # counted maps, stream maps and scoped bodies. Keep legacy packets exact.
    if concise and forms&ARRAY=={'map'}:
        text='map: fresh typed init/return; '+('index ' if stream_map else '')+'n:i once [0,n), negative trap; E once/visit'
        if 'map_block' in shortcuts:text+='; :E or {S;yield E;}, yield before drops, no return'
        if stream_map:text+='; stream output/visit'
        if 'map_block' in shortcuts and not streams:text+='; readonly index'
        out.append(text+'.')
    else:
        if forms&ARRAY:
            out.append('/'.join(x for x in ('map','filter','scan') if x in forms)+': fresh typed init/return, ascending [0,n), n:i once. Negative array lengths trap.')
        if 'map' in forms or stream_map:
            if stream_map:
                text='map (index/stream): output/visit' if 'map' in forms else 'Stream map: fresh typed init/return, output/visit'
                if 'map_block' in shortcuts:text+='; :E or {S;yield E;}, yield before drops, no return'
                out.append(text+'.')
            else:
                out.append('map :E or {S;yield E;}; one store/index, block readonly j, yield before drops; no return.' if 'map_block' in shortcuts else 'map stores E/index.')
    if 'scan' in forms:out.append('scan seeds before n; emits updated acc/index.')
    if 'filter' in forms:out.append('filter: P:b once/index, E only if true; stable exact result + n scratch.')
    if 'find' in forms:out.append('find stops at first true b: i index; miss=-1 (also valid).')
    if forms&TRANSFORMS:
        out.append('/'.join(x for x in ('sort','unique','reverse','zip') if x in forms)+': named inputs retained, fresh typed init/return.')
    if forms&{'sort','unique'}:
        out.append('Stable ascending I/D sort, O(n log n), peak 2n slots.')
        # These forms require an explicit result type (incl. generic a);
        # a binary64 specialization cannot appear without D or a in source.
        if tokens&{'D','a'}:out.append('D: NaNs last; signed zeros tie; equal values retain original bits/order.')
    if 'unique' in forms:
        out.append('unique: sorted distinct, keep first equal'+('; all NaNs one class' if tokens&{'D','a'} else '')+'.')
    if 'reverse' in forms:out.append('reverse: reversed copy, same scalar array type.')
    if 'zip' in forms:out.append('zip: lengths once LTR, stop at shorter; read x then y, E once/pair. Same input OK; later reads see writes.')
    if 'fold' in forms:out.append('fold: typed scalar init/return; seed before bounds, ordered updates.')
    if 'sum' in forms:out.append('sum ordered i/d from +0; typed init/return or direct sum/map/fold term.' if concise else 'sum: ordered i/d from +0, typed initializer/return or direct sum/map/fold term.')
    if forms&EXTREMA.keys():
        keys=[k for k in EXTREMA if k in forms]
        out.append('/'.join(keys)+': i index of first '+ ('strict ' if concise else '')+'/'.join(EXTREMA[k] for k in keys)+' i/d score, not score; -1 empty.' if concise else '/'.join(keys)+': i index of first '+ '/'.join(EXTREMA[k] for k in keys)+' i/d score, not score; strict comparisons, -1 empty.')
    if 'count' in forms:out.append('count: i number of true b; 0 empty.')
    if 'any' in forms:out.append('any: b; stop at first true b, false empty.')
    if 'all' in forms:out.append('all: b; stop at first false b, true empty.')
    if forms&{'min','max','clamp'}:
        keys='/'.join(x for x in ('min','max','clamp') if x in forms)
        if concise:
            out.append(keys+': same-type i/d operands once LTR; strict comparisons'+('; min/max tie/unordered first' if forms&{'min','max'} and 'clamp' in forms else '; tie/unordered first' if forms&{'min','max'} else '')+'.')
        else:
            out.append(keys+': same-type i/d operands once left to right; strict comparisons.')
            if forms&{'min','max'}:out.append('Ties/unordered keep first for min/max.')
        if 'clamp' in forms:out.append('clamp lower then upper.')
    if 'rolling' in forms:out.append('rolling(A,w): checked I, w once, 0<w<=l(A) else empty; j=start, sum wrap64, A no writes.' if streams else 'rolling(A,w): checked I, w once, empty unless 0<w<=l(A); readonly start/wrap64 sum; no writing/rebinding A.')
    if any(u.get('script') for u in source):out.append('Script=@0()i; fallthrough 0.')
    if any(u.get('managed') for u in source):out.append('using (checked only): drop on scope exit/return; ^owner transfer; no rebind/manual drop/other move.' if concise else 'using drops on scope exit/return; direct ^owner transfers. Checked only; no rebind/manual drop/other move.')
    if 'group_decl' in shortcuts:out.append('a,b:=scalar literal or a,b:i=E; once, scalar copies.' if concise else 'a,b:=scalar literal or a,b:i=E: evaluate once, copy scalar.')
    if 'chain' in shortcuts:out.append('?/~ chains short-circuit, middle once; &&/||/!.' if concise else '?/~ comparison chains: short-circuit, middle once; &&/||/! allowed.')
    if 'single_body' in shortcuts:out.append('?/~ /for :S; scoped, :else nearest if.' if concise else '?/~ /for :stmt; scoped, :else nearest if.')
    windows=array_windows.card(forms,shared=False)
    if windows:
        out.append(windows)
        out.append('Iteration bindings readonly; named A no rebind, element writes checked.')
    if 'divmod' in shortcuts:out.append(integer_pairs.CARD)
    updates=aggregate_updates.card(shortcuts)
    if updates:out.append(updates)
    if 'array_of' in shortcuts:
        bits=[]
        if 'array_identity' in shortcuts:bits.append('Bare of=element.')
        if 'array_projection' in shortcuts:bits.append('[j,]x scalar once/visit.')
        if 'array_body' in shortcuts and not streams:bits.append('Body j/x/A no rebind; element writes checked.')
        if 'array_alloc' in shortcuts:bits.append('Allocated of forms whole A.')
        if bits:out.append(' '.join(bits))
    out.append(('Checked: aggregate args borrowed, exclusive writers; owners move/drop; loans cannot escape.' if concise else 'Checked: aggregate args borrowed, writers exclusive; owners move/drop; no loan escapes.') if r['ownership']=='checked' else owned)
    return ' '.join(out)
