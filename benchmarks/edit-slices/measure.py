#!/usr/bin/env python3
"""Measured warm/cold slice retrieval with the same prior scripted exact edits.

No model inference. Catalog selection is scripted and charged; a cold user
does not get a guessed correct target or an oracle-provided old fragment for
free. A fallback is counted as an extra request, not a successful free read.
"""
from __future__ import annotations
import argparse
import importlib.metadata
import importlib.util
import json
from pathlib import Path
import re
import runpy
import shutil
import sys
import tempfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
import niral as nr
import ai_context as ac

def load(name,path):
    s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m

frag=load('fragment_measure',ROOT/'benchmarks/fragment-patches/measure.py')
prior=frag.prior;cross=frag.cross;std=frag.std
from programs import CASES,Source

PARENT='b71902ea61d4a77bb141906a110ccbd07bbec9f2'
FRONTEND='284d34939bf8fc6c1a38c76abb6151e7bd56f16758a90cf5fb9e63afe6083773'
INSTRUCTION=frag.INSTRUCTION['fragment']+'\n'
DISCOVERY='Select one target from this catalog; return only its identifier.\n'
FALLBACK='Retrieve full context before editing.'
SCOPES={
 'search':{'bound':set(),'first':{'bound'},'contains':{'first'},'count':{'bound'}},
 'signal':{'clip':set(),'normalize':{'clip'},'rolling':{'normalize'},'total':{'rolling'},'positive':{'normalize'}},
 'air':{'clamp':set(),'reading':{'clamp'},'mean':{'reading'},'rise':{'clamp'},'largest':{'rise'},
        'report_mean':{'mean'},'report_rise':{'largest'},'sample_count':set(),'calibrate':{'mean'}},
 'classifier':{'prepare':set(),'dotRow':set(),'activate':set(),'dense':{'dotRow','activate'},'merge':set(),
               'winner':set(),'predict':{'prepare','dense','merge','winner'}},
}

def tally(e,header,views,catalog,selection,reply,selector):
    def cost(input,output):
        i=len(e.encode_ordinary(input));o=len(e.encode_ordinary(output))
        return {'input':i,'output':o,'total':i+o}
    rows={k:cost(header+v+INSTRUCTION,reply) for k,v in views.items() if k!='cold_whole_unselected'}
    discover=cost(header+catalog+DISCOVERY,selection)
    cold=discover['total']+rows['slice']['total']
    fallback_first=cost(header+views['slice']+INSTRUCTION,FALLBACK)
    fallback= fallback_first['total']+rows['focused']['total']
    fallback_whole=fallback_first['total']+rows['whole']['total']
    try:chosen=json.loads(selection)
    except (ValueError,TypeError):chosen=selection
    cold_reply=frag.canonical([chosen,json.loads(reply)])
    cold_full=cost(header+views['cold_whole_unselected']+'Find the target; return JSON [target,[old,new]] (one exact token-aligned body replacement).\n',cold_reply)
    return {'warm':rows,'discovery':discover,'cold_slice_separate_requests':cold,
            'cold_whole_no_target':cold_full,'known_scope_adaptive_min':min(rows[k]['total'] for k in ('whole','focused','slice')),
            'known_scope_preferred':min(('whole','focused','slice'),key=lambda k:rows[k]['total']),
            'cold_slice_retained_history':cold+discover['total'],
            'cold_focused_separate_requests':discover['total']+rows['focused']['total'],
            'slice_then_focused_fallback':fallback,'slice_then_whole_fallback':fallback_whole,
            'cold_slice_then_focused_fallback':discover['total']+fallback,
            'cold_slice_then_whole_fallback':discover['total']+fallback_whole,
            'host_selector_tokens':len(e.encode_ordinary(frag.canonical(selector))),
            'host_selector_bytes':len(frag.canonical(selector).encode())}

def niral_packets(folder,roots,target,include):
    ctx=ac.Context(nr,[folder/r for r in roots],'checked')
    ids=ctx.targets([target]);related=ctx.targets(include)
    pkts={
      'whole':ctx.packet('whole',ids,'interface',True,related),
      'focused':ctx.packet('focused',ids,'interface',True,related),
      'slice':ctx.packet('slice',ids,'interface'),
      'slice_with_related':ctx.packet('slice',ids,'interface',True,related),
    }
    catalog=ctx.packet('slice-catalog',set(),'interface',False)
    old_catalog=ctx.packet('catalog',set(),'interface',False)
    for q in pkts.values():
        assert q['targets']==pkts['whole']['targets'] and q['snapshot_sha256']==ctx.snapshot_sha
    assert catalog['snapshot_sha256']==ctx.snapshot_sha
    host={'file':roots[0],'id':target,'also':list(roots[1:]),'ownership':'checked','expect_context':ctx.snapshot_sha,
          'expect':pkts['slice']['targets'][0]['sha256']}
    # Exercise the actual CLI retrieval, snapshot-bound re-retrieval and
    # editable catalog selection. IDs are explicit scripted target choices.
    args=[roots[0],'--ownership','checked','--json',*(x for r in roots[1:] for x in ('--also',r))]
    q=json.loads(std.cli(folder,'ai-context',*args,'--mode','slice-catalog'))
    if q['model_text']!=catalog['model_text'] or q['snapshot_sha256']!=ctx.snapshot_sha:raise ValueError('catalog CLI differs')
    q=json.loads(std.cli(folder,'ai-context',*args,'--mode','slice','--target',target,'--expect-context',ctx.snapshot_sha))
    if frag.canonical(q)!=frag.canonical(pkts['slice']):raise ValueError('slice CLI differs')
    q=json.loads(std.cli(folder,'ai-context',*args,'--mode','focused','--target',target,'--expect-context',ctx.snapshot_sha,
                         *(x for item in include for x in ('--include',item))))
    if frag.canonical(q)!=frag.canonical(pkts['focused']):raise ValueError('fallback CLI differs')
    views={k:v['model_text'] for k,v in pkts.items()}
    views['cold_whole_unselected']=ctx.packet('whole',set(),'interface')['model_text']
    return views,catalog['model_text'],old_catalog['model_text'],host,pkts['slice']

def count_niral(enc,header,views,catalog,old_catalog,target,reply,host):
    results={}
    for e in enc:
        r=tally(e,header,views,catalog,target,reply,host)
        i=len(e.encode_ordinary(header+old_catalog+DISCOVERY))
        o=len(e.encode_ordinary(target))
        r['ordinary_catalog_discovery']={'input':i,'output':o,'total':i+o}
        r['ordinary_catalog_plus_slice']=i+o+r['warm']['slice']['total']
        r['slice_human_text_note']='Semantic model_text; exact host envelope separately.'
        results[e.name]=r
    return results

def niral_fixed(case,enc,previous):
    spec=prior.REWRITE[case];role=CASES[case]['target'];pair=frag.PATCHES[case]['Niral']
    path,decl,updated,new=frag.exact_edit(spec,role,pair);roots=('report.nproj','calibrate.nproj') if case=='air' else (case+'.nproj',)
    target=frag.TARGETS[case];included=frag.ctxb.INCLUDE[case];reply=frag.canonical(list(pair));header=frag.header(case,'Niral')
    with tempfile.TemporaryDirectory() as t:
        d=Path(t);hidden=list(frag.drivers(case,d));base=d/'base';base.mkdir();std.materialize(spec,base);shutil.copytree(std.LIBRARY,base/'std-v2')
        for r in roots:std.cli(base,'lock',r,'--ownership','checked')
        views,catalog,old_catalog,host,q=niral_packets(base,roots,target,included)
        counts=count_niral(enc,header,views,catalog,old_catalog,target,reply,host)
        for e in enc:
            for mode in ('whole','focused'):
                if counts[e.name]['warm'][mode]!=previous['counts'][e.name]['counts'][mode+'_model_fragment']:
                    raise ValueError('previous exact complete packet count changed')
        out={}
        for mode in ('baseline','slice_patch'):
            folder=d/mode;shutil.copytree(base,folder)
            if mode!='baseline':
                std.cli(folder,'patch',roots[0],target,'--ownership','checked','--expect',q['targets'][0]['sha256'],
                        '--expect-context',q['snapshot_sha256'],'--replace',reply,*(x for r in roots[1:] for x in ('--also',r)))
            if (folder/path).read_text()!=frag.filetext(spec if mode=='baseline' else new,path):
                raise ValueError('slice fragment touched other bytes')
            out[mode]=frag.niral_run(folder,case,hidden,mode!='baseline')
            old=previous['oracle']['baseline' if mode=='baseline' else 'fragment']
            if out[mode]!=old:raise ValueError('prior source/packed/native oracles changed')
        return {'counts':counts,'oracle':out,'slice':q['slice'],'snapshot_sha256':q['snapshot_sha256'],
                'slice_model_sha256':cross.sha(views['slice']),'slice_body_ids':q['slice']['retained_body_ids']}

def dependencies(graph,target):
    todo=[target];seen=set()
    while todo:
        x=todo.pop()
        if x in seen:continue
        seen.add(x);todo.extend(graph[x])
    return seen

def affected(graph,target):
    out={target}
    while True:
        next_=out|{r for r,deps in graph.items() if deps&out}
        if next_==out:return out
        out=next_

def signature(text):
    """Fixture reference extraction, not a general parser. Keep exact header
    lines (including template/C-macro/context); omit only known body lines."""
    lines=text.strip().splitlines()
    n=2 if lines[0].startswith(('template<','#define ')) and len(lines)>1 else 1
    selected=lines[:n]
    if '{' in selected[-1]:selected[-1]=selected[-1].split('{',1)[0].rstrip()
    return '\n'.join(selected)

def uses(text,pattern):
    # Exact source statement/line fragments from the supplied verified bodies.
    # All fixture caller edges are explicitly named below. No inferred result
    # or hidden input is added. One-line callers can still expose small uses.
    found=[]
    for m in re.finditer(re.escape(pattern)+r'\s*\(',text):
        a=m.start();start=max(text.rfind(x,0,a) for x in ('\n','{',';'))+1
        j=m.end();depth=1
        while j<len(text) and depth:
            if text[j]=='(':depth+=1
            elif text[j]==')':depth-=1
            j+=1
        if depth:raise ValueError('unbalanced fixed call fragment')
        ends=[x for x in (text.find(';',j),text.find('\n',j),text.find('}',j)) if x>=0]
        end=min(ends) if ends else len(text)
        found.append(text[start:end].strip())
    if not found:raise ValueError('expected caller pattern not found: '+pattern)
    return found

def pattern(key,lang):
    if key=='search':return {'Python':'first_equal','JavaScript':'firstEqual','Rust':'first_equal','C++':'first_equal','C':'first_##S','Go':'firstEqual'}[lang]
    if key=='signal':return 'rollingMean' if lang in ('JavaScript','Go') else 'rolling_mean'
    if key=='air':return 'nonnegative'
    return 'winner'

def mainstream_projection(key,lang,spec,role):
    graph=SCOPES[key];bodies=dependencies(graph,role);consumers=affected(graph,role)-bodies
    byrole={r:(f.path,t) for f in spec for r,t in f.regions if r!='context'}
    if set(byrole)!=set(graph):raise ValueError('role graph mismatch')
    path=byrole[role][0]
    lines=['Known target '+path+' ('+role+'). Exact dependency bodies; consumer bodies summarized.']
    # Preserve real imports in all involved files and all target/callee bodies.
    for f in spec:
        if not any(r in bodies|consumers for r,_ in f.regions):continue
        lines.append('file '+f.path)
        for r,t in f.regions:
            if r=='context' or r in bodies:lines.append(t.rstrip())
    lines.append('Consumer signatures and paths to target (behavior omitted):')
    for r in sorted(consumers):
        file,t=byrole[r];lines.append(file+' '+signature(t)+' -> '+','.join(sorted(graph[r]&(consumers|{role}))))
        if role in graph[r]:
            lines.extend('  use '+v for v in uses(t,pattern(key,lang)))
    lines.append('These are only call-use excerpts; surrounding flow, effects and tests may require whole source. Retrieve complete source if needed.')
    # Same compact discovery concept, exact public fixture names/headers and
    # file paths. It does not disclose target, desired old substring or fix.
    cat=['Editable declarations (no bodies); select file/role.']
    for f in spec:
        cat.append('file '+f.path)
        for r,t in f.regions:
            if r!='context':cat.append(r+': '+signature(t))
    return '\n'.join(lines)+'\n','\n'.join(cat)+'\n',path,sorted(bodies),sorted(consumers)

def mainstream_fixed(case,lang,enc,previous):
    spec=CASES[case]['programs'][lang];role=CASES[case]['target'];pair=frag.PATCHES[case][lang]
    path,original,new,updated=frag.exact_edit(spec,role,pair)
    sliced,catalog,_,body,consumer=mainstream_projection(case,lang,spec,role)
    views={k:frag.plain_input(spec,CASES[case]['target_roles'],path,role,k=='focused') for k in ('whole','focused')}
    views['slice']=sliced
    views['cold_whole_unselected']=views['whole'].split('\n',1)[1]
    selection=frag.canonical({'file':path,'role':role});reply=frag.canonical(list(pair));header=frag.header(case,lang)
    host={'file':path,'target':role,'expect_context':cross.sha(frag.canonical({f.path:cross.sha(cross.file_text(f)) for f in spec})),
          'expect':cross.sha(original)}
    counts={e.name:tally(e,header,views,catalog,selection,reply,host) for e in enc}
    for e in enc:
        for mode in ('whole','focused'):
            if counts[e.name]['warm'][mode]!=previous['counts'][e.name]['counts'][mode+'_model_fragment']:
                raise ValueError('previous mainstream packet changed')
    with tempfile.TemporaryDirectory() as t:
        d=Path(t);results={}
        for mode in ('baseline','slice_patch'):
            dest=d/mode;dest.mkdir();std.materialize(spec,dest)
            if mode!='baseline':
                text=frag.host_check(dest,spec,path,original,host)
                (dest/path).write_text(text.replace(original,original.replace(*pair)))
                if (dest/path).read_text()!=frag.filetext(updated,path):raise ValueError('outside bytes changed')
            values=cross.BUILDERS[lang](dest,case)
            if values!=frag.expect(case,mode!='baseline'):raise ValueError('mainstream oracle')
            results[mode]={'outputs':len(values),'sha256':cross.sha(cross.json_text(values))}
            if results[mode]!=previous['oracle']['baseline' if mode=='baseline' else 'fragment']:
                raise ValueError('previous mainstream oracle changed')
    return {'counts':counts,'oracle':results,'body_roles':body,'consumer_roles':consumer,
            'slice_sha256':cross.sha(sliced)}

def independent_niral(enc,previous):
    fn=frag.classifier.NEW;src=':names\n'+'\n'.join(fn)+'\n';path='classifier.nr';target='winner'
    pair=('v[j]>v[best]','v[j]>=v[best]');reply=frag.canonical(list(pair));header='Language: Niral\n'+frag.classifier.TASK.replace(' Return the entire replacement declaration.','')
    with tempfile.TemporaryDirectory() as t:
        d=Path(t);p=d/path;p.write_text(src)
        views,catalog,old_catalog,host,q=niral_packets(d,[path],target,[])
        counts=count_niral(enc,header,views,catalog,old_catalog,target,reply,host)
        for e in enc:
            for k in ('whole','focused'):
                if counts[e.name]['warm'][k]!=previous['counts'][e.name]['counts'][k+'_model_fragment']:raise ValueError('prior classifier context')
        evidence={}
        for mode in ('baseline','slice_patch'):
            p.write_text(src)
            if mode!='baseline':
                std.cli(d,'patch',p,target,'--ownership','checked','--expect',q['targets'][0]['sha256'],
                        '--expect-context',q['snapshot_sha256'],'--replace',reply)
            if p.read_text()!=(src.replace(*pair) if mode!='baseline' else src):raise ValueError('classifier outside change')
            driver,want,ties=frag.classifier.generated(mode!='baseline')
            p.write_text(p.read_text()+driver+'\n');exe=d/'app';wire=d/'app.nb';images=[]
            std.cli(d,'pack',p,'--ownership','checked','-o',wire)
            for file in (p,wire):
                std.cli(d,'build',file,'--ownership','checked','-O2','-o',exe)
                got=list(map(int,cross.command(d,exe).split()))
                if got!=want:raise ValueError('classifier output')
                images.append(exe.read_bytes())
            if images[0]!=images[1]:raise ValueError('classifier packed image')
            evidence[mode]={'outputs':len(want),'sha256':cross.sha(cross.json_text(want)),'native':cross.sha(images[0]),'tie_edits':ties}
            if evidence[mode]!=previous['oracle']['baseline' if mode=='baseline' else 'fragment']:raise ValueError('prior classifier oracle')
        return {'counts':counts,'oracle':evidence,'slice':q['slice']}

def independent_other(lang,enc,previous):
    roles=list(SCOPES['classifier']);functions=frag.CLASSIFIER_OTHER[lang]
    file='classifier.'+('py' if lang=='Python' else 'rs');src='\n\n'.join(functions)+'\n'
    # Exact authored role bodies and real caller, no hidden tie index.
    spec=(Source(file,tuple(zip(roles,functions))),);target='winner'
    sliced,catalog,_,body,consumer=mainstream_projection('classifier',lang,spec,target)
    views={k:'Target '+target+' in '+file+'\n'+src for k in ('whole','focused')};views['slice']=sliced;views['cold_whole_unselected']='file '+file+'\n'+src
    pair=('v[j] > v[best]','v[j] >= v[best]');reply=frag.canonical(list(pair))
    header='Language: '+lang+'\n'+frag.classifier.TASK.replace(' Return the entire replacement declaration.','')
    host={'file':file,'target':target,'expect_context':cross.sha(frag.canonical({file:cross.sha(src)})),
          'expect':cross.sha(functions[5])}
    counts={e.name:tally(e,header,views,catalog,frag.canonical({'file':file,'role':target}),reply,host) for e in enc}
    for e in enc:
        for mode in ('whole','focused'):
            if counts[e.name]['warm'][mode]!=previous['counts'][e.name]['counts'][mode+'_model_fragment']:raise ValueError('previous classifier mainstream packet')
    # Reproduce the actual independent fragment applications in both languages.
    reproduced=frag.independent_other(lang,enc)
    if reproduced['oracle']!=previous['oracle']:raise ValueError('previous independent oracle changed')
    return {'counts':counts,'oracle':{'baseline':reproduced['oracle']['baseline'],'slice_patch':reproduced['oracle']['fragment']},
            'body_roles':body,'consumer_roles':consumer}

def main():
    import tiktoken
    ap=argparse.ArgumentParser();ap.add_argument('--output',required=True,type=Path);ap.add_argument('--baseline',type=Path);args=ap.parse_args()
    enc=[tiktoken.get_encoding(k) for k in ('o200k_base','cl100k_base')]
    old=json.loads((ROOT/'benchmarks/fragment-patches/verification.json').read_bytes())
    record={'parent':PARENT,'previous_receipt_sha256':cross.sha((ROOT/'benchmarks/fragment-patches/verification.json').read_bytes()),
            'tokenizer':importlib.metadata.version('tiktoken'),'cases':{},
            'scope':'Scripted exact successful edit, no model calls. Known-target warm comparison, charged cold catalog then target-selection then retrieval, separately charged full retrieval fallback. Mainstream semantic-role graph and actual source/call excerpts are fixed benchmark adapters, not production language analyzers. Niral slice contains real compiler effect summaries; common-language source scopes deliberately omit comparable static analysis not available in the adapter. Neither proves unchanged behavior.',
            'counts_policy':'Semantic model text plus complete original task/contract/output instruction plus exact reference output, separate host metadata for all languages. Cold separate requests charge full task again; retained-history adds catalog request+selection again. Fallback includes complete first request and scripted retrieval output, then full fallback request and edit.'}
    for case in frag.TASKS:
        rows={};record['cases'][case]=rows
        for l in cross.LANGUAGES:
            prev=old['cases'][case]['languages'][l]
            rows[l]=niral_fixed(case,enc,prev) if l=='Niral' else mainstream_fixed(case,l,enc,prev)
            print(case,l,'verified',flush=True)
    record['independent']={}
    for l in ('Niral','Python','Rust'):
        prev=old['independent'][l]
        record['independent'][l]=independent_niral(enc,prev) if l=='Niral' else independent_other(l,enc,prev)
        print('classifier',l,'verified',flush=True)
    if args.baseline:
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'controls.json';runpy.run_path(str(ROOT/'benchmarks/checked-ownership/verify.py'))['verify'](args.baseline,p,PARENT,FRONTEND)
            record['controls']=json.loads(p.read_bytes())
    record['totals']={}
    for e in enc:
        total={};record['totals'][e.name]=total
        for l in cross.LANGUAGES:
            rows=[r[l]['counts'][e.name] for r in record['cases'].values()]
            total[l]={k:sum(r[k] for r in rows) for k in rows[0] if isinstance(rows[0][k],int)}
            total[l]['warm']={k:{f:sum(r['warm'][k][f] for r in rows) for f in ('input','output','total')} for k in rows[0]['warm']}
            total[l]['discovery']={k:sum(r['discovery'][k] for r in rows) for k in ('input','output','total')}
            total[l]['cold_whole_no_target']={k:sum(r['cold_whole_no_target'][k] for r in rows) for k in ('input','output','total')}
    args.output.write_text(json.dumps(record,separators=(',',':'))+'\n')
    print(json.dumps(record['totals'],indent=2))

if __name__=='__main__':main()
