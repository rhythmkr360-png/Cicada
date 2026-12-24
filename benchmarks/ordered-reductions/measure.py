#!/usr/bin/env python3
"""General ordered reductions: exact prior meter audit and independent rows.

No timing or model inference. Source changes preserve all output fields and
the linear scans. Argmin/max cache each score instead of reloading the current
best, so do not attribute any future speed difference solely to syntax.
"""
from __future__ import annotations
import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import statistics
import time
from pathlib import Path
import random
import runpy
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
import niral as nr
import ai_context as ac
import oracle

PARENT='510e13041f4af12cfbf27786ddec7a2b2ca081aa'
FRONTEND='e956e524754a0ab2eeca32a699227742b7938ba4fb960c6a532d1051c05bc630'
TASK='Change the meter demand threshold from 750 to 700. Leave everything else unchanged.'
INSTR='Return JSON [old,new] for one exact unique fragment replacement.\n'
BASE_CARD='Niral script: implicit @0()i, fallthrough 0; :names @id:alias(arg:type)ret defines helpers. i wrap64; I integer array; := declares, +=/-= assigns, l length, f releases owned arrays; borrowed inputs stay borrowed. for j in [lo,]hi{body}: ascending integer half-open range, lo defaults 0, bounds evaluated once. ? cond{yes}:{no}: conditional branch. ! value; prints a scalar. ^ value; returns. fold acc=seed,j in [lo,]hi:E: ordered scalar accumulator, typed initializer/return.\nusing name:=owned; or using name:I=map...; releases owned aggregate at lexical exit/return. ^name transfers managed ownership. No rebind, other moves or manual f. Checked only.\ni(bool) casts false to 0, true to 1.\n'
REDUCED_CARD='Niral script: implicit @0()i, fallthrough 0; :names @id:alias(arg:type)ret defines helpers. i wrap64; I integer array; := declares, +=/-= assigns, l length, f releases owned arrays; borrowed inputs stay borrowed. for j in [lo,]hi{body}: ascending integer half-open range, lo defaults 0, bounds evaluated once. ? cond{yes}:{no}: conditional branch. ! a,b; prints each scalar in order. ^ value; returns. a,b:=scalar literal or a,b:i=E declares scalar copies, evaluate once. map j in n:E: fresh owned array, index 0..n-1, count once. sum j in [lo,]hi:E: typed i/d zero-seeded sequential addition; nested direct map/fold/sum term allowed. argmin/argmax j in [lo,]hi:E: i index, score once, first tie, -1 empty (can also be an index); strict ordered i/d comparisons (first NaN stays, later ignored). Typed map/sum/fold initializer or return.\nusing name:=owned; or using name:I=map...; releases owned aggregate at lexical exit/return. ^name transfers managed ownership. No rebind, other moves or manual f. Checked only.\ni(bool) casts false to 0, true to 1.\n'

def sha(v):return hashlib.sha256(v.encode() if isinstance(v,str) else v).hexdigest()
def canon(v):return json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=True)
def call(*args,cwd=None):
    p=subprocess.run(list(map(str,args)),cwd=cwd,capture_output=True,timeout=90)
    if p.returncode:raise ValueError((p.args,p.returncode,p.stderr.decode(errors='replace')[-6000:]))
    return p.stdout
def cli(d,*args,root=ROOT):return call(sys.executable,root/'niral.py',*args,cwd=d)
def packet(d,p,target):
    ctx=ac.Context(nr,[p],'checked');ids=ctx.targets([target])
    views={k:ctx.packet(k,ids,'interface') for k in ('whole','focused','slice')}
    host={'file':p.name,'id':target,'ownership':'checked','expect_context':ctx.snapshot_sha,
          'expect':views['whole']['targets'][0]['sha256']}
    return {k:v['model_text'] for k,v in views.items()},host
def patch(d,p,host,pair):
    cli(d,'patch',p,host['id'],'--ownership','checked','--expect-context',host['expect_context'],
        '--expect',host['expect'],'--replace',canon(list(pair)))
def native(d,p,want,root=ROOT,opts=('3',)):
    wire=d/'app.nb';exe=d/'app';cli(d,'pack',p,'--ownership','checked','-o',wire,root=root)
    images={}
    for opt in opts:
        bins=[]
        for src in (p,wire):
            cli(d,'build',src,'--ownership','checked','-O'+opt,'-o',exe,root=root)
            got=call(exe,cwd=d)
            if got!=want:
                a,b=got.splitlines(),want.splitlines()
                first=next((i for i,(x,y) in enumerate(zip(a,b)) if x!=y),min(len(a),len(b)))
                raise ValueError(('output differs',first,a[first:first+5],b[first:first+5],len(a),len(b)))
            bins.append(exe.read_bytes())
        if bins[0]!=bins[1]:raise ValueError('source/packed image mismatch')
        images['-O'+opt]=sha(bins[0])
    return {'outputs':len(want.splitlines()),'output_sha256':sha(want),'packed':sha(wire.read_bytes()),'images':images}

def counts(enc,src,lang,task,card,reply,views=None,host=None):
    n=lambda s:len(enc.encode_ordinary(s))
    h=f'Language: {lang}\nTask: {task}\n'
    prompt=h+card+'File: main\n'+src+'\n'+INSTR
    out={'source':n(src),'legend':n(card),'full_input':n(prompt),'edit_reply':n(reply),
         'complete':n(prompt)+n(reply)}
    if views:
        out['compiler_context']={}
        for k,v in views.items():
            a=n(h+v+INSTR);out['compiler_context'][k]={'input':a,'output':n(reply),'complete':a+n(reply)}
    if host:out['host_selector_tokens']=n(canon(host))
    return out

def meter(enc,baseline):
    prior=json.loads((HERE/'prior-verification.json').read_bytes())
    table={}
    for key,file,lang,card in (('baseline','meter-baseline.nr','Niral',BASE_CARD),
                               ('reduced','meter.nr','Niral',REDUCED_CARD),
                               ('python','meter.py','Python',''),
                               ('rust','meter.rs','Rust','')):
        src=(HERE/file).read_text();pair=('750','700');reply=canon(list(pair))
        if src.count(pair[0])!=1:raise ValueError('meter threshold not unique')
        changed=src.replace(*pair);niral=lang=='Niral'
        with tempfile.TemporaryDirectory() as t:
            d=Path(t);p=d/('meter.nr' if niral else file);p.write_text(src)
            views=None;host=None
            if niral:
                views,host=packet(d,p,'0');patch(d,p,host,pair)
            else:p.write_text(changed)
            if p.read_text()!=changed:raise ValueError('meter patch touched other source')
            row={e.name:counts(e,src,lang,TASK,card,reply,views,host) for e in enc}
            if key!='reduced':
                old=prior['tokens']['niral' if key=='baseline' else key]
                for e in enc:
                    for k in ('source','legend','full_input','edit_reply','complete'):
                        if row[e.name][k]!=old[e.name][k]:raise ValueError(('prior exact matched counts changed',key,k))
            evidence={}
            for edited,source in ((False,src),(True,changed)):
                label='after' if edited else 'before';p.write_text(source);want=oracle.output(700 if edited else 750)
                if niral:
                    value=native(d,p,want)
                    if key=='baseline' and baseline:
                        old=native(d,p,want,baseline)
                        if old!=value:raise ValueError('historical baseline changed')
                else:
                    if lang=='Python':got=call(sys.executable,p,cwd=d)
                    else:
                        exe=d/'rust';call('rustc','--edition=2021','-C','opt-level=3',p,'-o',exe,cwd=d);got=call(exe,cwd=d)
                    if got!=want:raise ValueError(('matched other oracle',lang,label))
                    value={'outputs':len(got.splitlines()),'output_sha256':sha(got)}
                expected=prior['correctness'][label]
                if value['outputs']!=expected['integer_outputs'] or value['output_sha256']!=expected['sha256']:
                    raise ValueError('previous oracle changed')
                evidence[label]=value
            table[key]={'counts':row,'oracle':evidence,'source_sha256':sha(src)}
        print('meter',key,'verified',flush=True)
    return table

OLD_ROWS=''' :names
@1:rowTotals(v:I,width:i)I{
 using out:=I(l(v)/width);
 for row in l(out){
  start:=row*width;
  total:i=fold s=0,j in start,start+width:s+v[j];
  out[row]=total;
 }
 ^out;
}
@2:report(v:I,width:i)i{
 using totals:=rowTotals(v,width);
 best:=-1;worst:=-1;
 ?l(totals)>0{
  best=0;worst=0;
  for j in 1,l(totals){
   ?totals[j]>totals[best]{best=j;}
   ?totals[j]<totals[worst]{worst=j;}
  }
 }
 total:i=fold s=0,j in l(totals):s+totals[j];
 count:=0;excess:=0;limit:=40;
 for j in l(totals){
  ?totals[j]>limit{count+=1;excess+=totals[j]-limit;}
 }
 !best;!worst;!total;!count;!excess;^0;
}
'''
NEW_ROWS=''' :names
@1:rowTotals(v:I,width:i)I{
 using out:I=map row in l(v)/width:sum j in row*width,(row+1)*width:v[j];
 ^out;
}
@2:report(v:I,width:i)i{
 using totals:=rowTotals(v,width);
 best:=argmax j in l(totals):totals[j];
 worst:=argmin j in l(totals):totals[j];
 total:i=sum j in l(totals):totals[j];
 count,excess:=0;limit:=40;
 for j in l(totals){
  ?totals[j]>limit{count+=1;excess+=totals[j]-limit;}
 }
 !best,worst,total,count,excess;^0;
}
'''
PY_ROWS='''def row_totals(v,width):
    return [sum(v[j:j+width]) for j in range(0,len(v),width)]
def report(v,width):
    totals=row_totals(v,width)
    best=max(range(len(totals)),key=totals.__getitem__,default=-1)
    worst=min(range(len(totals)),key=totals.__getitem__,default=-1)
    limit=40
    high=[v for v in totals if v>limit]
    print(best,worst,sum(totals),len(high),sum(v-limit for v in high),sep="\\n")
'''
RUST_ROWS='''fn row_totals(v:&[i64],width:usize)->Vec<i64>{v.chunks_exact(width).map(|r|r.iter().sum()).collect()}
fn report(v:&[i64],width:usize){
 let totals=row_totals(v,width);
 let best=(0..totals.len()).rev().max_by_key(|&j|totals[j]).map(|j|j as i64).unwrap_or(-1);
 let worst=(0..totals.len()).min_by_key(|&j|totals[j]).map(|j|j as i64).unwrap_or(-1);
 let limit=40;let mut count=0;let mut excess=0;
 for x in &totals{if *x>limit{count+=1;excess+=*x-limit;}}
 println!("{}\\n{}\\n{}\\n{}\\n{}",best,worst,totals.iter().sum::<i64>(),count,excess);
}
'''
ROW_TASK='Change high row-total threshold from 40 to 45; preserve least/greatest row index with first tie and -1 empty, total, high count, excess and input.'
def samples():
    rng=random.Random(8192);rows=[([],1),([],4),([1,1,1,1],2),([-2,-1,-2,-1],2),([40,45,46],1),([99,-1,8,5,99,-1],2)]
    for w in (1,2,3,8):
        for n in (1,2,7,18):
            rows.append(([rng.randrange(-100,101) for _ in range(w*n)],w))
    return rows
def expected_rows(edited):
    result=[]
    for v,w in samples():
        totals=[sum(v[i:i+w]) for i in range(0,len(v),w)]
        hi=max(range(len(totals)),key=totals.__getitem__,default=-1)
        lo=min(range(len(totals)),key=totals.__getitem__,default=-1)
        limit=45 if edited else 40
        over=[x for x in totals if x>limit]
        result.extend([hi,lo,sum(totals),len(over),sum(x-limit for x in over),*v])
    return ''.join(str(v)+'\n' for v in result)
def row_driver(niral,lang):
    if niral:
        pieces=[]
        for v,w in samples():
            init=f'v:=I({len(v)});'+''.join(f'v[{j}]={x};' for j,x in enumerate(v))
            init+=f'report(v,{w});'+''.join(f'!v[{j}];' for j in range(len(v)))+'f(v);'
            pieces.append('{'+init+'}')
        return '@0()i{'+''.join(pieces)+'^0;}'
    if lang=='Python':return '\nfor v,w in '+repr(samples())+':\n    report(v,w)\n    for x in v: print(x)\n'
    driver=['\nfn main(){']
    for v,w in samples():
        driver.append('{let v:&[i64]=&'+str(v)+';report(v,'+str(w)+');for x in v{println!("{}",x);}}')
    return ''.join(driver)+'}'

def independent(enc):
    table={}
    for key,src,lang in (('baseline',OLD_ROWS,'Niral'),('reduced',NEW_ROWS,'Niral'),('python',PY_ROWS,'Python'),('rust',RUST_ROWS,'Rust')):
        niral=lang=='Niral';pair=('40','45');reply=canon(list(pair));changed=src.replace(*pair)
        if src.count('40')!=1:raise ValueError('row threshold not unique')
        with tempfile.TemporaryDirectory() as t:
            d=Path(t);p=d/('rows.nr' if niral else 'rows.py' if lang=='Python' else 'rows.rs');p.write_text(src)
            if niral:
                views,host=packet(d,p,'report');patch(d,p,host,pair)
            else:
                views={k:'file '+p.name+'\n'+src for k in ('whole','focused','slice')}
                host={'file':p.name,'target':'report','expect':sha(src),'expect_context':sha(canon({p.name:sha(src)}))}
                p.write_text(changed)
            if p.read_text()!=changed:raise ValueError('row patch outside source')
            if niral:
                # Use actual compiler whole-context text as input, not an
                # artificially shorter guessed card.
                h=f'Language: Niral\nTask: {ROW_TASK}\n'
                rows={}
                for e in enc:
                    n=lambda x:len(e.encode_ordinary(x))
                    rows[e.name]={'source':n(src),'edit_reply':n(reply),'host_selector_tokens':n(canon(host)),
                                  'compiler_context':{k:{'input':n(h+v+INSTR),'output':n(reply),'complete':n(h+v+INSTR)+n(reply)} for k,v in views.items()}}
            else:
                rows={e.name:counts(e,src,lang,ROW_TASK,'',reply,views,host) for e in enc}
            evidence={}
            for edited,source in ((False,src),(True,changed)):
                p.write_text(source+row_driver(niral,lang));want=expected_rows(edited).encode()
                if niral:r=native(d,p,want,opts=('0','2','3','s'))
                else:
                    if lang=='Python':got=call(sys.executable,p,cwd=d)
                    else:
                        exe=d/'rows';call('rustc','--edition=2021','-C','opt-level=3',p,'-o',exe,cwd=d);got=call(exe,cwd=d)
                    if got!=want:raise ValueError('independent row report oracle')
                    r={'outputs':len(got.splitlines()),'output_sha256':sha(got)}
                evidence['after' if edited else 'before']=r
            table[key]={'source':src,'counts':rows,'oracle':evidence}
        print('rows',key,'verified',flush=True)
    return {'samples':len(samples()),'seed':8192,'languages':table}

def timing(cpus,rounds):
    """Interleaved fresh-process -O3 runs; exact full stdout checked."""
    if rounds<24:raise ValueError('timing requires at least 24 rounds')
    allowed=set(os.sched_getaffinity(0))
    if not cpus or not set(cpus)<=allowed:raise ValueError('choose allowed CPU IDs')
    want=oracle.output(750)
    result={'cpus':cpus,'rounds':rounds,'platform':platform.platform(),
            'cpu_model':next((x.split(':',1)[1].strip() for x in Path('/proc/cpuinfo').read_text().splitlines() if x.startswith('model name')),'unknown'),
            'method':'Fresh processes, warm filesystem, same full 2176-field output, -O3 checked source. Interleave balanced alternating order on each pinned logical CPU. Include startup, computation, allocation and output capture; exclude compilation. Check each full stdout after timer. No other-language timing claim.',
            'samples':{},'summary':{}}
    with tempfile.TemporaryDirectory() as t:
        d=Path(t);cmds={}
        for name,file in (('baseline','meter-baseline.nr'),('reduced','meter.nr')):
            out=d/name;cli(d,'build',HERE/file,'--ownership','checked','-O3','-o',out)
            if call(out,cwd=d)!=want:raise ValueError('timing image output')
            cmds[name]=out
        try:
            for cpu in cpus:
                os.sched_setaffinity(0,{cpu})
                samples={n:[] for n in cmds}
                def once(n):
                    t0=time.perf_counter_ns();p=subprocess.run([cmds[n]],capture_output=True,cwd=d);elapsed=time.perf_counter_ns()-t0
                    if p.returncode!=0 or p.stdout!=want:raise ValueError('timed output differs')
                    return elapsed
                for _ in range(2):
                    once('baseline');once('reduced')
                for r in range(rounds):
                    order=('baseline','reduced') if r%2==0 else ('reduced','baseline')
                    for n in order:samples[n].append(once(n))
                stats={}
                for n,ns in samples.items():
                    ms=[x/1e6 for x in ns];q=statistics.quantiles(ms,n=4,method='inclusive')
                    stats[n]={'min_ms':min(ms),'q1_ms':q[0],'median_ms':statistics.median(ms),'q3_ms':q[2],'max_ms':max(ms)}
                stats['paired_baseline_over_reduced']=statistics.median(a/b for a,b in zip(samples['baseline'],samples['reduced']))
                stats['reduced_faster_pairs']=sum(b<a for a,b in zip(samples['baseline'],samples['reduced']))
                result['samples'][str(cpu)]=samples;result['summary'][str(cpu)]=stats
                print('timing',cpu,{n:x['median_ms'] for n,x in stats.items() if isinstance(x,dict)},flush=True)
        finally:os.sched_setaffinity(0,allowed)
    return result

def main():
    import tiktoken
    p=argparse.ArgumentParser();p.add_argument('--output',required=True,type=Path);p.add_argument('--baseline',type=Path);p.add_argument('--timing',action='store_true');p.add_argument('--cpus',nargs='+',type=int,default=[5,8]);p.add_argument('--rounds',type=int,default=24);args=p.parse_args()
    enc=[tiktoken.get_encoding(k) for k in ('o200k_base','cl100k_base')]
    out={'parent':PARENT,'prior_receipt_sha256':sha((HERE/'prior-verification.json').read_bytes()),'tokenizer':importlib.metadata.version('tiktoken'),
         'scope':'Exact same matched fused meter algorithm/reports. Demand/trend single scans preserved; shift extremum cache avoids reloading best (pure indexed reads), row total nested reduction evaluates bounds per row; separate optional same-meter timing only. No model calls. Complete prior matched task and replacement plus full required legend; separate actual ai-context packets. Independent non-meter row report exercises empty/tie/negative values and both algorithms.'}
    out['meter']=meter(enc,args.baseline);out['independent']=independent(enc)
    if args.baseline:
        with tempfile.TemporaryDirectory() as t:
            file=Path(t)/'controls.json';runpy.run_path(str(ROOT/'benchmarks/checked-ownership/verify.py'))['verify'](args.baseline,file,PARENT,FRONTEND)
            out['controls']=json.loads(file.read_bytes())
    if args.timing:out['timing']=timing(args.cpus,args.rounds)
    args.output.write_text(json.dumps(out,indent=2)+'\n')
    print(json.dumps({k:v['counts'] for k,v in out['meter'].items()},indent=2))

if __name__=='__main__':main()
