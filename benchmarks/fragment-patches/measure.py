#!/usr/bin/env python3
"""Fixed-task and independent scripted correct edits: whole, anchored fragment, unified diff.

All candidate edits are authored; no model request or token-billing claim.
The mainstream anchored replacement is a benchmark adapter, not another Niral
capability. It receives identical target scope, snapshot and exact-content
guards, applies a unique raw substring in the known target region, and tests
the result with the same independent data. Unified diffs are also actually
applied, with fuzz disabled. File/target/digests are counted separately as
host-carried machine selectors for *both* approaches.
"""
from __future__ import annotations
import argparse
import difflib
import importlib.metadata
import importlib.util
import json
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
import niral as nr
import ai_context as ac

def load(name,path):
    s=importlib.util.spec_from_file_location(name,path)
    m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m

prior=load('iteration_measure',ROOT/'benchmarks/declarative-iteration/measure.py')
classifier=load('classifier',ROOT/'benchmarks/declarative-iteration/classifier.py')
ctxb=prior.ctxb;std=prior.std;cross=prior.cross
from programs import CASES, Source

PARENT='f81af5dde67018678a7d574b299ff0e1d58ba4b0'
FRONTEND='0460bba3652a680c41d5ca4c3de6bbbcae8f1137fa711d2286bd3e0e1ede291f'
TASKS={
 'search':'Change the absent-key sentinel returned by first exact match from -1 to -2. Preserve every successful index, insertion positions, membership and duplicate counts, including empty arrays.',
 'signal':'Round each nonnegative trailing-window mean to nearest integer, ties upward. Keep clipping, window widths, prefix windows, normalized counts, total of smoothed values and empty-array behavior.',
 'air':'Cap the shared nonnegative normalizer at 10, preserving both consumers and existing in-range behavior. Keep import boundaries.',
}
CONTRACTS={
 'search':'Sorted finite integer or binary64 arrays, integers in safe JS range. New absent result -2; all other outputs unchanged.',
 'signal':'Readings [-10000,10000], cap 0..10000, positive width. No overflow for the tested intermediate sums; empty arrays give empty results/zero totals.',
 'air':CASES['air']['contract'],
}
TARGETS={'search':'app.first.i','signal':'app.rolling','air':'math.nonnegative'}
PATCHES={
 'search':{
 'Niral':('seq.first.t(v,key)','seq.first.t(v,key)-i(seq.first.t(v,key)<0)'),
 'Python':('else -1','else -2'),'JavaScript':(': -1',': -2'),'Rust':('{ -1 }','{ -2 }'),
 'C++':(': -1',': -2'),'C':(': -1',': -2'),'Go':('return -1','return -2'),
 },
 'signal':{
 'Niral':('total/num.min.i(j+1,width)','(total+num.min.i(j+1,width)/2)/num.min.i(j+1,width)'),
 'Python':('running // min(i + 1, width)','(running + min(i + 1, width)//2) // min(i + 1, width)'),
 'JavaScript':('Math.floor(running / Math.min(i + 1, width))','Math.round(running / Math.min(i + 1, width))'),
 'Rust':('running / (i + 1).min(width) as i64','(running + (i + 1).min(width) as i64 / 2) / (i + 1).min(width) as i64'),
 'C++':('running / static_cast<int64_t>(std::min(i + 1, width))','(running + static_cast<int64_t>(std::min(i + 1, width))/2) / static_cast<int64_t>(std::min(i + 1, width))'),
 'C':('running / (int64_t)(i < width ? i + 1 : width)','(running + (int64_t)(i < width ? i + 1 : width)/2) / (int64_t)(i < width ? i + 1 : width)'),
 'Go':('running / int64(min(i+1, width))','(running + int64(min(i+1,width))/2) / int64(min(i+1,width))'),
 },
 'air':{
 'Niral':('num.max.i(v,0)','num.clamp.i(v,0,10)'),
 'Python':('max(0, v)','max(0, min(10, v))'),'JavaScript':('Math.max(0, v)','Math.max(0, Math.min(10, v))'),
 'Rust':('v.max(0)','v.clamp(0, 10)'),'C++':('v < 0 ? 0 : v','v < 0 ? 0 : v > 10 ? 10 : v'),
 'C':('v < 0 ? 0 : v','v < 0 ? 0 : v > 10 ? 10 : v'),'Go':('max(0, v)','max(0, min(10, v))'),
 }}
INSTRUCTION={
 'whole':'Return just the complete replacement target declaration/region.',
 'fragment':'Return JSON [old,new]: one exact, unique fragment substitution in the target body (token-aligned).',
 'diff':'Return only a unified diff for the target file. No prose.',
 'diff0':'Return only a zero-context unified diff for the target file. No prose.',
}

def sha(v):return cross.sha(v)
def canonical(obj):return json.dumps(obj,separators=(',',':'),ensure_ascii=True,sort_keys=True)
def count(e,v):return len(e.encode_ordinary(v))
def expect(case,edited):
    if not edited:return cross.expected(case)
    if case=='search':
        return [v for _,_,_,row in cross.search_cases() for v in [row[0],row[1],-2 if row[2]==-1 else row[2],*row[3:]]]
    if case=='signal':
        parts=[]
        for a,cap,w,row in cross.signals():
            clean=[max(0,min(v,cap)) for v in a]
            means=[]
            for i in range(len(a)):
                window=clean[max(0,i-w+1):i+1]
                means.append((sum(window)+len(window)//2)//len(window))
            parts.extend([len(clean),*clean,*means,sum(means),sum(v>0 for v in clean)])
        return parts
    return cross.expected(case,10)

def exact_edit(spec,role,pair):
    found=[(f.path,text) for f in spec for r,text in f.regions if r==role]
    if len(found)!=1:raise ValueError('target region not unique')
    path,original=found[0]
    if original.count(pair[0])!=1:raise ValueError('old fragment not unique')
    updated=original.replace(*pair)
    out=tuple(Source(f.path,tuple((r,updated if f.path==path and r==role else text) for r,text in f.regions)) for f in spec)
    return path,original,updated,out

def filetext(files,path):return cross.file_text(next(f for f in files if f.path==path))

def header(case,lang):
    return f'Language: {lang}\nTask: {TASKS[case]}\nContract: {CONTRACTS[case]}\nPreserve target signatures and unrelated behavior.\n'

def plain_input(spec,roles,path,role,focused):
    # Same human-readable envelope for *all* languages; file path/target known
    # equally. Full hashes remain in host metadata.
    text='Target '+path+' ('+role+')\n'
    for f in spec:
        text+='file '+f.path+'\n'
        text+=''.join(t+'\n' for r,t in f.regions if not focused or r in roles or r=='context')
    return text

def diff_text(path,before,after,n=3):
    result=''.join(difflib.unified_diff(before.splitlines(True),after.splitlines(True),fromfile=path,tofile=path,n=n))
    if not result:raise ValueError('empty unified diff')
    return result

def apply_diff(folder,path,diff,expected):
    proc=subprocess.run(['patch','-p0','--batch','--fuzz=0','--no-backup-if-mismatch'],cwd=folder,input=diff.encode(),
                        capture_output=True,timeout=20)
    if proc.returncode or (folder/path).read_text()!=expected:
        raise RuntimeError('unified diff failed: '+proc.stdout.decode(errors='replace')+proc.stderr.decode(errors='replace'))

def tally(encoders,h,semantic,plain,selector,outputs):
    counts={}
    for e in encoders:
        rows={}
        for scope in ('whole','focused'):
            for env,inputs in (('model',semantic),('plain',plain)):
                for style,v in outputs.items():
                    prompt=h+inputs[scope]+INSTRUCTION[style]+'\n'
                    a,b=count(e,prompt),count(e,v)
                    rows[scope+'_'+env+'_'+style]={'input':a,'output':b,'total':a+b}
        m=count(e,canonical(selector))
        counts[e.name]={'counts':rows,'host_selector_tokens':m,'host_selector_bytes':len(canonical(selector).encode())}
    return counts

def host_check(folder,spec,path,original,selector):
    actual={f.path:sha((folder/f.path).read_bytes()) for f in spec}
    if sha(canonical(actual))!=selector['expect_context'] or sha(original)!=selector['expect']:
        raise ValueError('host snapshot/target guard failed')
    text=(folder/path).read_text()
    if text.count(original)!=1:raise ValueError('selected target region not unique')
    return text

def mainstream(case,lang,encoders):
    c=CASES[case];spec=c['programs'][lang];role=c['target']
    pair=PATCHES[case][lang];path,original,updated,new=exact_edit(spec,role,pair)
    oldtext=filetext(spec,path);newtext=filetext(new,path)
    diff=diff_text(path,oldtext,newtext)
    selector={'file':path,'target':role,'expect_context':sha(canonical({f.path:sha(cross.file_text(f)) for f in spec})),
              'expect':sha(original)}
    plain={k:plain_input(spec,c['target_roles'],path,role,k=='focused') for k in ('whole','focused')}
    outputs={'whole':updated.strip(),'fragment':canonical(list(pair)),'diff':diff,'diff0':diff_text(path,oldtext,newtext,0)}
    with tempfile.TemporaryDirectory() as t:
        d=Path(t);results={}
        for mode in ('baseline','whole','fragment','diff','diff0'):
            folder=d/mode;folder.mkdir()
            std.materialize(spec,folder)
            if mode!='baseline':
                text=host_check(folder,spec,path,original,selector)
                if mode=='whole':(folder/path).write_text(text.replace(original,updated))
                elif mode=='fragment':
                    (folder/path).write_text(text.replace(original,original.replace(*pair)))
                else:apply_diff(folder,path,outputs[mode],newtext)
                if (folder/path).read_text()!=newtext:raise ValueError('outside bytes changed')
            values=cross.BUILDERS[lang](folder,case)
            if values!=expect(case,mode!='baseline'):raise ValueError((case,lang,mode,'oracle mismatch'))
            results[mode]={'outputs':len(values),'sha256':sha(cross.json_text(values))}
    return {'counts':tally(encoders,header(case,lang),plain,plain,selector,outputs),
            'edits':outputs,'oracle':results,'source_sha256':sha(oldtext)}

def drivers(case,folder):
    old=folder/'legacy';old.mkdir();std.materialize(CASES[case]['programs']['Niral'],old)
    if cross.build_niral(old,case)!=expect(case,False):raise ValueError('legacy driver baseline')
    names=('report','calibrate') if case=='air' else (case,)
    for name in names:
        raw=(old/(name+'.nr')).read_text()
        main=next(f for f in nr.Parser(raw).program() if f.id==0)
        yield name+'.nr',re.sub(r'\$([0-9]+)',lambda m:'slot'+m[1],nr.fmtfn(main))

def niral_run(folder,case,hidden,edited):
    for path,driver in hidden:
        p=folder/path;p.write_text(p.read_text()+'\n'+driver+'\n')
    got=[];images={}
    names=('report','calibrate') if case=='air' else (case,)
    for name in names:
        root=name+'.nproj';wire=folder/'app.nb';exe=folder/'app';builds=[]
        std.cli(folder,'pack',root,'--ownership','checked','-o',wire)
        for path in (root,wire):
            std.cli(folder,'build',path,'--ownership','checked','-O2','-o',exe)
            builds.append((exe.read_bytes(),list(map(int,cross.command(folder,exe).split()))))
        if builds[0]!=builds[1]:raise ValueError('source/packed mismatch')
        got.extend(builds[0][1]);images[name]=sha(builds[0][0])
    if got!=expect(case,edited):raise ValueError((case,edited,'Niral oracle'))
    return {'outputs':len(got),'sha256':sha(cross.json_text(got)),'native_images':images}

def niral_fixed(case,encoders):
    spec=prior.REWRITE[case];role=CASES[case]['target'];target=TARGETS[case];pair=PATCHES[case]['Niral']
    path,decl,updated,new=exact_edit(spec,role,pair);diff=diff_text(path,filetext(spec,path),filetext(new,path))
    roots=('report.nproj','calibrate.nproj') if case=='air' else (case+'.nproj',)
    outputs={'whole':updated.strip(),'fragment':canonical(list(pair)),'diff':diff,'diff0':diff_text(path,filetext(spec,path),filetext(new,path),0)}
    with tempfile.TemporaryDirectory() as t:
        d=Path(t);hidden=list(drivers(case,d));base=d/'base';base.mkdir()
        std.materialize(spec,base);shutil.copytree(std.LIBRARY,base/'std-v2')
        for r in roots:std.cli(base,'lock',r,'--ownership','checked')
        ctx=ac.Context(nr,[base/r for r in roots],'checked');ids=ctx.targets([target]);include=ctx.targets(ctxb.INCLUDE[case])
        packets={k:ctx.packet(k,ids,'interface',True,include) for k in ('whole','focused')}
        semantic={k:v['model_text'] for k,v in packets.items()}
        plain={k:plain_input(spec,CASES[case]['target_roles'],path,role,k=='focused') for k in ('whole','focused')}
        host={'file':roots[0],'id':target,'also':list(roots[1:]),'ownership':'checked','expect_context':ctx.snapshot_sha,
              'expect':packets['whole']['targets'][0]['sha256']}
        results={}
        for mode in ('baseline','whole','fragment','diff','diff0'):
            folder=d/mode;shutil.copytree(base,folder)
            if mode in ('whole','fragment'):
                args=['--definition',updated.strip()] if mode=='whole' else ['--replace',outputs['fragment']]
                std.cli(folder,'patch',roots[0],target,'--ownership','checked','--expect',host['expect'],
                        '--expect-context',host['expect_context'],*args,*(x for r in roots[1:] for x in ('--also',r)))
            elif mode in ('diff','diff0'):
                apply_diff(folder,path,outputs[mode],filetext(new,path))
            if (folder/path).read_text()!=filetext(spec if mode=='baseline' else new,path):raise ValueError('outside source bytes changed')
            results[mode]=niral_run(folder,case,hidden,mode!='baseline')
        if not results['whole']==results['fragment']==results['diff']==results['diff0']:raise ValueError('edit paths differ')
        # Plain envelope remains an explicitly incomplete Niral grammar/API
        # measurement. The model view carries all required grammar/contracts.
        c=tally(encoders,header(case,'Niral'),semantic,plain,host,outputs)
        return {'counts':c,'edits':outputs,'oracle':results,'source_sha256':sha(filetext(spec,path))}

def independent(encoders):
    # Reuse the seven-function classifier, unchanged data, semantics, types,
    # and actual tie-breaking patch from the independent iteration benchmark.
    functions=classifier.NEW;src=':names\n'+'\n'.join(functions)+'\n';role='winner';path='classifier.nr'
    pair=('v[j]>v[best]','v[j]>=v[best]')
    original=functions[5];updated=original.replace(*pair)
    if original.count(pair[0])!=1:raise ValueError('ambiguous classifier operand')
    after=src.replace(original,updated)
    outputs={'whole':updated,'fragment':canonical(list(pair)),'diff':diff_text(path,src,after),'diff0':diff_text(path,src,after,0)}
    with tempfile.TemporaryDirectory() as t:
        d=Path(t);p=d/path;p.write_text(src);ctx=ac.Context(nr,[p],'checked');ids=ctx.targets([role])
        pkts={k:ctx.packet(k,ids,'interface') for k in ('whole','focused')}
        host={'file':path,'id':role,'also':[],'ownership':'checked','expect_context':ctx.snapshot_sha,
              'expect':pkts['whole']['targets'][0]['sha256']}
        texts={k:v['model_text'] for k,v in pkts.items()}
        plain={k:'Target '+role+' in '+path+'\n'+src for k in ('whole','focused')} # transitive caller needs all stages
        h='Language: Niral\n'+classifier.TASK.replace(' Return the entire replacement declaration.','')
        counts=tally(encoders,h,texts,plain,host,outputs)
        evidence={}
        for mode in ('baseline','whole','fragment','diff','diff0'):
            p.write_text(src)
            if mode in ('whole','fragment'):
                args=['--definition',outputs['whole']] if mode=='whole' else ['--replace',outputs['fragment']]
                std.cli(d,'patch',p,role,'--ownership','checked','--expect',host['expect'],
                        '--expect-context',host['expect_context'],*args)
            elif mode in ('diff','diff0'):apply_diff(d,path,outputs[mode],after)
            if p.read_text()!=(src if mode=='baseline' else after):raise ValueError('classifier touched another declaration')
            drv,want,ties=classifier.generated(mode!='baseline')
            p.write_text(p.read_text()+drv+'\n');wire=d/'app.nb';exe=d/'app';builds=[]
            std.cli(d,'pack',p,'--ownership','checked','-o',wire)
            for file in (p,wire):
                std.cli(d,'build',file,'--ownership','checked','-O2','-o',exe)
                builds.append((exe.read_bytes(),list(map(int,cross.command(d,exe).split()))))
            if builds[0]!=builds[1] or builds[0][1]!=want:raise ValueError('classifier oracle')
            evidence[mode]={'outputs':len(want),'sha256':sha(cross.json_text(want)),'native':sha(builds[0][0]),'tie_edits':ties}
        if not evidence['whole']==evidence['fragment']==evidence['diff']==evidence['diff0']:raise ValueError('different classifier edits')
    return {'counts':counts,'edits':outputs,'oracle':evidence,'oracle_notes':'24 seeded samples; Python oracle checks every intermediate and five changed tied cases.'}


CLASSIFIER_OTHER={
 'Python':(
  'def prepare(v, center, scale):\n    return [(x - c) * s for x,c,s in zip(v,center,scale)]',
  'def dotRow(v, w, base):\n    return sum(x * w[base+k] for k,x in enumerate(v))',
  'def activate(value, hidden):\n    return max(0,value) if hidden else value',
  'def dense(v, w, bias, hidden):\n    return [activate(dotRow(v,w,j*len(v))+b,hidden) for j,b in enumerate(bias)]',
  'def merge(v, skip):\n    return [x + y for x,y in zip(v,skip)]',
  'def winner(v):\n    if not v: return -1\n    best = 0\n    for j in range(1, len(v)):\n        if v[j] > v[best]: best = j\n    return best',
  'def predict(v,center,scale,w1,b1,w2,b2,skip):\n    p=prepare(v,center,scale)\n    h=dense(p,w1,b1,True)\n    q=dense(h,w2,b2,False)\n    return winner(merge(q,skip))',
 ),
 'Rust':(
  'fn prepare(v:&[i64], center:&[i64], scale:&[i64])->Vec<i64>{v.iter().zip(center).zip(scale).map(|((x,c),s)|(x-c)*s).collect()}',
  'fn dot_row(v:&[i64],w:&[i64],base:usize)->i64{v.iter().zip(&w[base..base+v.len()]).map(|(x,y)|x*y).sum()}',
  'fn activate(value:i64,hidden:bool)->i64{if hidden {value.max(0)} else {value}}',
  'fn dense(v:&[i64],w:&[i64],bias:&[i64],hidden:bool)->Vec<i64>{bias.iter().enumerate().map(|(j,b)|activate(dot_row(v,w,j*v.len())+b,hidden)).collect()}',
  'fn merge(v:&[i64],skip:&[i64])->Vec<i64>{v.iter().zip(skip).map(|(x,y)|x+y).collect()}',
  'fn winner(v:&[i64])->i64{if v.is_empty(){return -1;}let mut best=0;for j in 1..v.len(){if v[j] > v[best]{best=j;}}best as i64}',
  'fn predict(v:&[i64],center:&[i64],scale:&[i64],w1:&[i64],b1:&[i64],w2:&[i64],b2:&[i64],skip:&[i64])->i64{let p=prepare(v,center,scale);let h=dense(&p,w1,b1,true);let q=dense(&h,w2,b2,false);winner(&merge(&q,skip))}',
 ),
}

def independent_other(lang,encoders):
    functions=CLASSIFIER_OTHER[lang];src='\n\n'.join(functions)+'\n';role='winner';path='classifier.'+('py' if lang=='Python' else 'rs')
    original=functions[5];pair=('v[j] > v[best]','v[j] >= v[best]');updated=original.replace(*pair)
    assert original.count(pair[0])==1
    after=src.replace(original,updated)
    diff=diff_text(path,src,after);outputs={'whole':updated,'fragment':canonical(list(pair)),'diff':diff,'diff0':diff_text(path,src,after,0)}
    host={'file':path,'target':role,'expect_context':sha(canonical({path:sha(src)})),'expect':sha(original)}
    inputs={k:'Target '+role+' in '+path+'\n'+src for k in ('whole','focused')}
    h='Language: '+lang+'\n'+classifier.TASK.replace(' Return the entire replacement declaration.','')
    counts=tally(encoders,h,inputs,inputs,host,outputs)
    with tempfile.TemporaryDirectory() as t:
        d=Path(t);p=d/path;evidence={}
        for mode in ('baseline','whole','fragment','diff','diff0'):
            p.write_text(src)
            if sha(canonical({path:sha(p.read_bytes())}))!=host['expect_context'] or sha(original)!=host['expect']:raise ValueError('classifier host guard')
            if mode=='whole':p.write_text(src.replace(original,updated))
            elif mode=='fragment':p.write_text(src.replace(original,original.replace(*pair)))
            elif mode in ('diff','diff0'):apply_diff(d,path,outputs[mode],after)
            if p.read_text()!=(src if mode=='baseline' else after):raise ValueError('classifier outside change')
            _,want,ties=classifier.generated(mode!='baseline')
            if lang=='Python':
                code='\nfor v,c,sc,w1,b1,w2,b2,sk in '+repr(classifier.samples())+':\n'
                code+='    p=prepare(v,c,sc);h=dense(p,w1,b1,True);q=dense(h,w2,b2,False);l=merge(q,sk)\n'
                code+='    print(*p,*h,*q,*l,winner(l),predict(v,c,sc,w1,b1,w2,b2,sk),*v)\n'
                p.write_text(p.read_text()+code)
                got=list(map(int,cross.command(d,sys.executable,p).split()))
            else:
                driver=['\nfn main(){']
                for row in classifier.samples():
                    driver.append('{'+''.join(f'let {n}: &[i64]=&{v};' for n,v in zip(('v','c','sc','w1','b1','w2','b2','sk'),row)))
                    driver.append('let p=prepare(v,c,sc);let h=dense(&p,w1,b1,true);let q=dense(&h,w2,b2,false);let l=merge(&q,sk);')
                    driver.append('for v in p.iter().chain(&h).chain(&q).chain(&l){print!("{} ",v);}print!("{} {} ",winner(&l),predict(v,c,sc,w1,b1,w2,b2,sk));for x in v{print!("{} ",x);}}')
                p.write_text(p.read_text()+''.join(driver)+'}')
                got=cross.compile_and_run(d,'Rust',p)
            if got!=want:raise ValueError((lang,'classifier oracle'))
            evidence[mode]={'outputs':len(got),'sha256':sha(cross.json_text(got)),'tie_edits':ties}
    return {'counts':counts,'edits':outputs,'oracle':evidence}

def main():
    import tiktoken
    a=argparse.ArgumentParser();a.add_argument('--output',required=True,type=Path);a.add_argument('--baseline',type=Path)
    args=a.parse_args();enc=[tiktoken.get_encoding(k) for k in ('o200k_base','cl100k_base')]
    record={'parent':PARENT,'tokenizer':importlib.metadata.version('tiktoken'),'cases':{},
            'scope':'No model inference. Scripted edits with actual CLI/file application and independent scalar-oracle results. Plain matched context lacks detailed Niral grammar/API contracts; model view includes them. Host selector is a separate counted JSON payload, not silently omitted or counted as a model request.'}
    for case in TASKS:
        row={};record['cases'][case]={'task':TASKS[case],'contract':CONTRACTS[case],'languages':row}
        for lang in cross.LANGUAGES:
            row[lang]=niral_fixed(case,enc) if lang=='Niral' else mainstream(case,lang,enc)
            print(case,lang,'verified',flush=True)
    record['independent']={'Niral':independent(enc),**{l:independent_other(l,enc) for l in CLASSIFIER_OTHER}}
    if args.baseline:
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'controls.json';runpy.run_path(str(ROOT/'benchmarks/checked-ownership/verify.py'))['verify'](args.baseline,p,PARENT,FRONTEND)
            record['controls']=json.loads(p.read_bytes())
    record['totals']={}
    for e in enc:
        out={};record['totals'][e.name]=out
        for lang in cross.LANGUAGES:
            rows=[k['languages'][lang]['counts'][e.name] for k in record['cases'].values()]
            out[lang]={'host_selector_tokens':sum(r['host_selector_tokens'] for r in rows),
                       'counts':{k:{f:sum(r['counts'][k][f] for r in rows) for f in ('input','output','total')} for k in rows[0]['counts']}}
    args.output.write_text(json.dumps(record,separators=(',',':'))+'\n')
    print(json.dumps(record['totals'],indent=2))

if __name__=='__main__':main()
