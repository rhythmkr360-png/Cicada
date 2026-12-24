"""Conservative checked-source edit slices; a view, not a proof or editable AST."""
from __future__ import annotations
import re
import aggregate_types as agg
import declarative

def validate(ctx,targets):
    if ctx.ownership!='checked':raise ctx.error('slice requires --ownership checked')
    if not targets or targets!=ctx.groups[next(iter(targets))]:
        raise ctx.error('slice requires one named declaration or complete generic family')
    if any(not ctx.units[k[0]].fs[k[1]].named or ctx.units[k[0]].package or ctx.units[k[0]].src is None for k in targets):
        raise ctx.error('slice requires editable named source, not locked or packed input')


def add_tests(ctx,bodies,apis,affected,library):
    tests={k for k in affected if ctx.functions[k].test}
    bodies.update(tests)
    apis.difference_update(bodies)
    if library=='interface':
        for k in tests:
            apis.update(q for q in ctx.calls[k] if q not in bodies and q in ctx.contracts)


def effects(ctx):
    """Logical keys avoid merging linked root @0 IDs across separate projects.
    The writer fixed point is the checked ownership analysis over these keys.
    Other flags are possible print and argc operations, not purity proofs.
    """
    # Reuse the *same* checked ownership analysis, separately for each
    # linked root so two root @0 IDs cannot be conflated.
    from aggregate_ownership import _writer_params
    writers=set()
    if ctx.projects:
        for project in ctx.projects:
            writers.update((project.owners[fid],j) for fid,j in _writer_params(project.linked('checked')))
    else:
        writers.update((('',fid),j) for fid,j in _writer_params(ctx.functions.values()))
    prints=set();argc=set()
    for key,f in ctx.functions.items():
        for x in ctx.nr.walk(f.body):
            if x.op=='print':prints.add(key)
            elif x.op=='sys' and x.a[0]==10:argc.add(key)
    return writers,ctx.ancestors(prints),ctx.ancestors(argc)


def effect_record(ctx,key,e):
    f=ctx.functions[key];writers,prints,argc=e
    return {'writer_args':[j for j in range(len(f.args)) if (key,j) in writers],
            'print':key in prints,'argc':key in argc,'owned_result':agg.aggregate(f.ret) and not f.vector_ret}


def call_sites(ctx,key,targets):
    """Exact canonical use expressions, not reconstructed named source.
    A use in an if/while condition includes that condition; a nested call
    includes its enclosing value expression (including short-circuit peers).
    The outer control flow/control dependencies are deliberately not proved.
    """
    f=ctx.functions[key];linked={ctx.functions[q].id:q for q in ctx.calls[key]}
    ids={i for i,k in linked.items() if k in targets}
    if not ids:return []
    def has(x):return any(y.op=='call' and y.a[0] in ids for y in ctx.nr.walk(x))
    def qfmt(x):
        # Checked mode has no raw byte strings/foreign declarations, so @ID
        # only occurs as a canonical call token, not in a string literal.
        return re.sub(r'@(\d+)(?=\()',lambda m:ctx.label(linked[int(m[1])]),ctx.nr.fmt(x))
    rows=[];seen=0
    expected=sum(x.op=='call' and x.a[0] in ids for x in ctx.nr.walk(f.body))
    def put(kind,x,slot=None):
        nonlocal seen
        if not has(x):return
        seen+=sum(y.op=='call' and y.a[0] in ids for y in ctx.nr.walk(x))
        slots={v.a[0]:v.typ for v in ctx.nr.walk(x) if v.op=='var'}
        row={'use':kind,'expression':qfmt(x),'type':x.typ,
             'slots':[[k,v] for k,v in sorted(slots.items())]}
        if slot is not None:row['destination']=slot
        rows.append(row)
    def block(x):
        for s in x.a[0]:
            op,a=s.op,s.a
            if op in ('decl','set'):put(op,a[-1],a[0])
            elif op in ('print','return','callstmt'):put(op,a[0])
            elif op=='element_set':
                put('store-index',a[1]);put('store-value',a[2])
            elif op=='if':
                put('if',a[0]);block(a[1]);block(a[2])
            elif op=='while':put('while',a[0]);block(a[1])
            elif op=='block':block(s)
    if f.body.op=='block':block(f.body)
    else:put('return',f.body)
    if seen!=expected:raise ctx.error('slice has unsupported call-use forms; retrieve --mode focused')
    for fid in sorted(ids.intersection(f.vector_inline_deps)):
        rows.append({'use':'source-inline','expression':ctx.label(linked[fid])+' (retrieve named caller body)','type':ctx.functions[linked[fid]].vector_ret,'slots':[]})
    return rows


def describe(ctx,targets,bodies,apis,affected):
    e=effects(ctx)
    # Full bodies for tests, but when they call omitted helpers/callers include
    # those signatures. All transitive callers are indexed, even if a caller
    # has no source in the projection. Recursion already retained by closure.
    edges={q for k in bodies for q in ctx.calls[k] if q not in bodies and q not in apis}
    summarized=(affected|edges)-bodies-apis
    summaries=[]
    for k in sorted(summarized):
        f=ctx.units[k[0]].fs[k[1]]
        alias=(f.named[0]+('.'+f.named[1] if f.named[1] else '')) if f.named and f.named[0] else ''
        summaries.append({'id':ctx.label(k),'alias':alias,'file':ctx.units[k[0]].file,
                          'signature':{'args':list((f.vector_args or f.args) if f.vector_ret else f.args),'return':f.vector_ret or f.ret},'effects':effect_record(ctx,k,e),
                          'toward':ctx.labels(ctx.calls[k]&(affected|targets)),
                          'direct_sites':call_sites(ctx,k,targets)})
    return {'summaries':summaries,
            'target_effects':[{'id':ctx.label(k),**effect_record(ctx,k,e)} for k in sorted(targets)],
            'omitted_caller_count':len(affected-bodies),
            'target_body_ids':ctx.labels(targets),
            'retained_body_ids':ctx.labels(bodies),
            'summarized_ids':ctx.labels(summarized),
            'scope':'Exact target and dependencies; full impacted embedded tests. Caller snippets are linked expressions only, not control-flow or behavior proofs. Effects are possible current writes/print/argc; all functions may trap, allocate or diverge. Retrieve omitted bodies and validate tests before broad/behavior-sensitive edits.'}


def summary_lines(s):
    def flags(e):
        out=[]
        if e['writer_args']:out.append('W'+','.join(map(str,e['writer_args'])))
        if e['owned_result']:out.append('ownret')
        if e['print']:out.append('print')
        if e['argc']:out.append('argc')
        return ' '+','.join(out) if out else ''
    lines=['Current effects (W=exclusive borrowed arg indexes, otherwise aggregate args borrowed read-only; ownret=owned result; possible print/argc):']
    target=s['target_effects']
    lines.append('Target '+', '.join(r['id']+(flags(r) or ' no listed effects') for r in target))
    if s['summaries']:
        lines.append('Omitted caller/helper bodies:')
        for row in s['summaries']:
            sig=row['signature'];line=row['id']+(' '+row['alias'] if row['alias'] else '')+'('+''.join(sig['args'])+')'+sig['return']+flags(row['effects'])
            if row['toward']:line+=' -> '+','.join(row['toward'])
            lines.append(line)
            for call in row['direct_sites']:
                where=call['use']+(' $'+str(call['destination']) if 'destination' in call else '')
                slots=','.join('$'+str(j)+':'+ty for j,ty in call['slots'])
                lines.append('  '+where+' '+call['expression']+':'+call['type']+(' ['+slots+']' if slots else ''))
    return lines


def literal_summary(s):
    rows=[*s['target_effects'],*(r['effects'] for r in s['summaries'])]
    flags=lambda e: (' W'+','.join(map(str,e['writer_args'])) if e['writer_args'] else '')+(' ownret' if e['owned_result'] else '')+(' print' if e['print'] else '')+(' argc' if e['argc'] else '')
    legend=['aggregate args read-only']
    if any(e['writer_args'] for e in rows):legend[0]+=' except W=exclusive writer arg indexes'
    if any(e['owned_result'] for e in rows):legend.append('ownret=owned result')
    if any(e['print'] or e['argc'] for e in rows):legend.append('print/argc possible')
    lines=['Effects: '+ '; '.join(legend)+'.']
    target='Target '+','.join(e['id']+flags(e) for e in s['target_effects'])
    if s['summaries']:
        lines.append('Omitted callers/helpers:')
        # Reuse precisely the original signatures, effect flags and linked
        # excerpts; only the duplicate legend and target line are replaced.
        lines.extend(summary_lines(s)[3:])
    return target,lines


def render_model(r,card,compact=False):
    s=r['slice'];literal=r['mode']=='literal'
    lines=['Cicada checked literal view (local IDs; $N linked slots).'
           if literal else 'Niral checked edit slice (local IDs; $N in linked snippets).']
    for root,modules,_ in r['roots']:
        # Root identities and non-package modules retained; absolute paths and
        # snapshot hashes are already present in the machine envelope.
        app=[m for m in modules if m and m not in r['package_modules']]
        if not(compact and not app and len(r['roots'])==len(r['units'])==1
               and r['units'][0]['file']==root and 'source' in r['units'][0]):
            lines.append(root+(' '+','.join(app) if app else ''))
    for name,(version,path,requirements) in sorted(r['packages'].items()):
        text='Locked '+name+'@'+version+' '+path
        if requirements:text+=' requires '+','.join(k+'@'+v for k,v in requirements)
        lines.append(text)
    lines.append(card)
    if literal:
        target,summary=literal_summary(s);lines.append(target)
    else:lines.append('Target '+','.join(s['target_body_ids']))
    if r['included']:lines.append('Included '+','.join(r['included']))
    if r['affected_tests']:lines.append('Tests '+','.join(r['affected_tests']))
    for u in r['units']:
        if 'source' in u:
            lines.append((u['name']+' ' if u['name'] else '')+u['file']+(' locked' if u['package'] else ''))
            if u['exports']:lines.append('exports '+','.join(f'{k}={v}' for k,v in sorted(u['exports'].items())))
            if u['imports']:lines.append('imports '+','.join(f'@{k}={v}' for k,v in sorted(u['imports'].items())))
            lines.append(u['source'].rstrip())
        for api in u['apis']:
            # Exact concrete public signatures; family variants from the
            # same known package contract can be grouped safely.
            signatures=','.join(label+sig[sig.index('('):] for label,sig in api['exports'])
            lines.append(u['name']+'.'+signatures+' '+api['contract'])
    lines.extend(summary if literal else summary_lines(s))
    if literal:
        count=(f'Omitted {r["interface_body_count"]} reviewed API, {r["omitted_function_count"]} other.' if r["interface_body_count"] or r["omitted_function_count"] else 'No omitted bodies.')
        lines.append(count+' Uses/effects not behavior; traps/allocation/divergence possible. --literal-only: one numeric/bool token. Same snapshot --mode slice/focused/whole or --include SYMBOL, --guide full. External tests separate.')
    elif compact:
        lines.append(f'Omitted: {r["interface_body_count"]} reviewed API + {r["omitted_function_count"]} other. Uses omit surrounding flow; possible traps/allocation/divergence. Same snapshot: --include SYMBOL, --mode focused/whole or --guide full; external tests separate.')
    else:
        lines.append(f'{r["interface_body_count"]} reviewed API bodies; {r["omitted_function_count"]} other bodies omitted. Linked use expressions omit surrounding flow. Effects do not imply purity (traps/allocation/divergence possible). Retrieve --include SYMBOL or --mode focused/whole (same snapshot) if needed; external tests separate.')
    return '\n'.join(lines)+'\n'


def catalog_model(r):
    lines=['Editable named declarations (checked; no bodies). Choose one qualified alias or module.@ID.']
    for root,modules,_ in r['roots']:
        lines.append(root+' '+','.join(m for m in modules if m and m not in r['package_modules']))
    for u in r['units']:
        lines.append((u['name']+' ' if u['name'] else '')+u['file'])
        if u['exports']:lines.append('exports '+','.join(f'{k}=@{v}' for k,v in sorted(u['exports'].items())))
        for sig,alias in u['symbols']:lines.append(sig+(' '+alias if alias else ''))
    lines.append('Locked/nonnamed/packed targets omitted. Fetch --mode slice --target SYMBOL with same snapshot; use ordinary catalog if needed.')
    return '\n'.join(lines)+'\n'
