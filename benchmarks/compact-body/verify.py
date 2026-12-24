#!/usr/bin/env python3
"""Matched compact syntax reports: exact native outputs, token payloads, and optional timing."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import random
import re
import runpy
import statistics
import subprocess
import sys
import tempfile
import time
import tiktoken

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
import ai_context as ac
import niral as nr
ref=runpy.run_path(str(ROOT/'benchmarks/scalar-queries/verify.py'))
build=ref['build'];sha=ref['sha'];run=ref['run'];ENC=ref['ENC'];counts=ref['counts']
oracle=runpy.run_path(str(ROOT/'benchmarks/ordered-reductions/oracle.py'))['output']
drivers=runpy.run_path(str(ROOT/'benchmarks/array-queries/verify.py'))
PARENT='c7120d96cc04a4487f4ae5d81f89d456a01f77c4'
METER=ROOT/'benchmarks/rolling-windows/meter.nr'
REPORT_OLD=""":names
@1:report(v:I)i{
 cut:=12;last,missing:=0;
 using filled:=I(l(v));
 for j in l(v){
  x:=v[j];
  ?x<0{missing+=1;x=last;}:{last=x;}
  filled[j]=x;
 }
 clipped,above:=0;
 using calibrated:=I(l(filled));
 for j in l(filled){
  y:=filled[j]*2+1;
  ?y>20{y=20;clipped+=1;}
  ?y>=cut{above+=1;}
  calibrated[j]=y;
 }
 streak,longest:=0;
 using alerts:=I(l(calibrated));
 for j in l(calibrated){
  ?calibrated[j]>=cut{streak+=1;}:{streak=0;}
  ?streak>longest{longest=streak;}
  alerts[j]=streak;
 }
 !missing,clipped,above,longest,l(v);
 for j in l(v){!filled[j],calibrated[j],alerts[j];}
 ^0;
}
"""
REPORT_NEW=""":names
@1:report(v:I){
 cut:=12;last,missing:=0;
 using filled:I=map j in l(v){
  x:=v[j];
  ?x<0{missing+=1;x=last;}:last=x;
  yield x;
 };
 clipped,above:=0;
 using calibrated:I=map j in l(filled){
  y:=filled[j]*2+1;
  ?y>20{y=20;clipped+=1;}
  ?y>=cut:above+=1;
  yield y;
 };
 streak,longest:=0;
 using alerts:I=map j in l(calibrated){
  ?calibrated[j]>=cut:streak+=1;:streak=0;
  ?streak>longest:longest=streak;
  yield streak;
 };
 !missing,clipped,above,longest,l(v);
 for j in l(v):!filled[j],calibrated[j],alerts[j];
 ^0;
}
"""
REPORT_PY="""def report(v):
    cut=12
    last=missing=0
    filled=[]
    for x in v:
        if x<0: missing+=1; x=last
        else: last=x
        filled.append(x)
    clipped=above=0
    calibrated=[]
    for x in filled:
        y=x*2+1
        if y>20: y=20; clipped+=1
        if y>=cut: above+=1
        calibrated.append(y)
    streak=longest=0
    alerts=[]
    for y in calibrated:
        if y>=cut: streak+=1
        else: streak=0
        longest=max(longest,streak)
        alerts.append(streak)
    print(missing,clipped,above,longest,len(v),sep="\\n")
    for x,y,s in zip(filled,calibrated,alerts): print(x,y,s,sep="\\n")
"""
REPORT_RS="""fn report(v:&[i64]){
    let cut=12;
    let (mut last,mut missing)=(0,0);
    let filled:Vec<_>=v.iter().map(|&x|{
        if x<0{missing+=1;last}else{last=x;x}
    }).collect();
    let (mut clipped,mut above)=(0,0);
    let calibrated:Vec<_>=filled.iter().map(|&x|{
        let mut y=x*2+1;
        if y>20{y=20;clipped+=1;}
        if y>=cut{above+=1;}
        y
    }).collect();
    let (mut streak,mut longest)=(0,0);
    let alerts:Vec<_>=calibrated.iter().map(|&y|{
        streak=if y>=cut{streak+1}else{0};
        longest=longest.max(streak);streak
    }).collect();
    println!("{}\\n{}\\n{}\\n{}\\n{}",missing,clipped,above,longest,v.len());
    for ((x,y),s) in filled.iter().zip(calibrated).zip(alerts){println!("{}\\n{}\\n{}",x,y,s);}
}
"""
def defaults(s):
    return re.sub(r'@\d+:\w+\([^)]*\)i(?=\{)',lambda m:m[0].replace(':i,',',').replace(':i)',')')[:-1],s)
def single(s):
    return re.sub(r'\?([^\n{}]+)\{([^{};]+;)\}(?::\{([^{};]+;)\})?',
        lambda m:'?'+m[1]+':'+m[2]+(':'+m[3] if m[3] else ''),s)
def blockmap(s):
    a='using data:=I(1344);last,missing:=0;\n for j in l(data){';b='  data[j]=last;\n }'
    assert s.count(a)==s.count(b)==1
    return s.replace(a,'last,missing:=0;\n using data:I=map j in 1344{').replace(b,'  yield last;\n };')
def minified(src):
    # Formatting-only control for this comment-free meter, not a new
    # language feature. Keep every lexer token, with mandatory separators.
    assert '#' not in src
    vals=[t.val for t in nr.Parser(src).ts[:-1]]
    out=':names\n'+vals[0]
    for a,b in zip(vals,vals[1:]):
        got=[m.group() for m in nr.NAME_TOKEN.finditer(a+b)]
        out+=('' if got==[a,b] else ' ')+b
    assert [t.val for t in nr.Parser(out).ts[:-1]]==vals
    return out

def sources():
    raw=METER.read_text();base=raw.replace('argmax j in','top j in').replace('argmin j in','bottom j in')
    combined=blockmap(single(defaults(base)))
    return {'previous':base,'default_i':defaults(base),'single_body':single(base),'map_block':blockmap(base),
            'combined':combined,'previous_minified':minified(base),'combined_minified':minified(combined)}

def payload(p,target,source,language,task,pair,patch=True,parent=None):
    reply=json.dumps(pair,separators=(',',':'))
    prefix=f'Language: {language}\nTask: {task}\n'
    instruction='Return JSON [old,new] for one exact unique-fragment replacement.\n'
    plain=prefix+'File: '+p.name+'\n'+source+'\n'+instruction
    model={}
    if language=='Cicada':
        ctx=ac.Context(nr,[p],'checked');targets=ctx.targets([target])
        packets={}
        for guide in ('full','compact'):
            for mode in ('whole','focused','slice'):
                q=ctx.packet(mode,targets,'interface',guide=guide)
                model[guide+'_'+mode]=prefix+q['model_text']+'\n'+instruction
                packets[guide+'_'+mode]=q
                if parent:
                    original=json.loads(run(sys.executable,parent/'cicada.py','ai-context',p,
                            '--target',target,'--mode',mode,'--guide',guide,'--ownership','checked','--json'))
                    if original['model_text']!=q['model_text']:
                        raise ValueError(('parent model payload changed',guide,mode))
        q=packets['compact_slice']
        host={'file':p.name,'target':target,'ownership':'checked','expect_context':ctx.snapshot_sha,'expect':q['targets'][0]['sha256']}
        if patch:
            run(sys.executable,ROOT/'cicada.py','patch',p,target,'--ownership','checked',
                '--expect-context',ctx.snapshot_sha,'--expect',q['targets'][0]['sha256'],'--replace',reply)
    elif patch:p.write_text(source.replace(*pair))
    if patch and p.read_text()!=source.replace(*pair):raise ValueError('actual edit differs')
    out={}
    for enc in ENC:
        n=lambda s:len(enc.encode_ordinary(s))
        row={'source':n(source),'plain_input':n(plain),'edit':n(reply),'plain_complete':n(plain)+n(reply),
            'model':{mode:{'input':n(s),'complete':n(s)+n(reply),'sha256':sha(s.encode())} for mode,s in model.items()}}
        if language=='Cicada':row['host_selector_tokens']=n(json.dumps(host,sort_keys=True,separators=(',',':')))
        if parent:row['parent_model_payload_byte_identical']=True
        out[enc.name]=row
    return out

def meter(parent):
    task='Change the meter demand threshold from 750 to 700. Leave all other behavior and report fields unchanged.'
    table={}
    for name,src in sources().items():
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);p=d/'meter.cicada';p.write_text(src)
            metrics=payload(p,'0',src,'Cicada',task,['limit:=750','limit:=700'],parent=parent if name in ('previous','previous_minified') else None)
            row={'source':src,'counts':metrics,'evidence':{}}
            for threshold in (750,700):
                changed=src.replace('limit:=750','limit:='+str(threshold));want=oracle(threshold)
                result=build(d,changed,want,'023s')
                if name=='previous':
                    oldwire=d/'legacy.nb';oldexe=d/'legacy'
                    p=d/'case.cicada';p.write_text(changed)
                    run(sys.executable,parent/'cicada.py','pack',p,'--ownership','checked','-o',oldwire)
                    if sha(oldwire.read_bytes())!=result['wire']:raise ValueError('previous packed changed')
                    for opt in '023s':
                        for compiler in (parent,ROOT):
                            run(sys.executable,compiler/'cicada.py','build',oldwire,'--ownership','checked','-O'+opt,'-o',oldexe)
                            if sha(oldexe.read_bytes())!=result['native']['-O'+opt] or run(oldexe)!=want:
                                raise ValueError('previous packed native changed')
                elif name in ('default_i','single_body','previous_minified') and result!=table['previous']['evidence'][str(threshold)]:
                    raise ValueError('default type, scoped body or formatting not AST/native identical')
                elif name=='combined_minified' and result!=table['combined']['evidence'][str(threshold)]:
                    raise ValueError('formatting changed combined AST/native')
                row['evidence'][str(threshold)]=result
            table[name]=row;print('meter',name,'verified',flush=True)
    return table

def samples():
    fixed=[[],[-1],[0],[5],[6],[9],[10],[30],[-1,-1,-1],[9,-1,7,0,20,12,-1],[5,5,5],[8,8,0,8,8]]
    rng=random.Random(20261224)
    return fixed+[[rng.randrange(-3,21) for _ in range(n)] for n in range(1,39)]
def expected(v,cut):
    # Independently define carry-forward, bounded calibration and run length.
    filled=[next((x for x in reversed(v[:j+1]) if x>=0),0) for j in range(len(v))]
    y=[min(2*x+1,20) for x in filled]
    alert=[next((k for k,z in enumerate(reversed(y[:j+1])) if z<cut),j+1) for j in range(len(y))]
    return [sum(x<0 for x in v),sum(2*x+1>20 for x in filled),sum(z>=cut for z in y),
            max(alert,default=0),len(v),*[q for row in zip(filled,y,alert) for q in row],*v]
def report(parent):
    task='Raise the calibrated alert threshold from 12 to 14. Leave carry-forward, calibration and the complete streak report unchanged.'
    data=samples();out={'arrays':len(data),'task':task,'versions':{}}
    for name,lang,src,pair in (('previous','Cicada',REPORT_OLD,['cut:=12','cut:=14']),
                               ('compact','Cicada',REPORT_NEW,['cut:=12','cut:=14']),
                               ('python','Python',REPORT_PY,['cut=12','cut=14']),
                               ('rust','Rust',REPORT_RS,['cut=12','cut=14'])):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);p=d/('report.cicada' if lang=='Cicada' else 'report.py' if lang=='Python' else 'report.rs');p.write_text(src)
            row={'source':src,'counts':payload(p,'report',src,lang,task,pair,parent=parent if name=='previous' else None),'exact_edit':pair,'evidence':{}}
            for cut in (12,14):
                changed=src if cut==12 else src.replace(*pair)
                want=''.join(f'{q}\n' for v in data for q in expected(v,cut)).encode()
                full=changed+drivers['driver'](data,lang)
                if lang=='Cicada':result=build(d,full,want,'023s')
                else:
                    p.write_text(full)
                    if lang=='Python':got=run(sys.executable,p)
                    else:
                        exe=d/'app';run('rustc','--edition=2021','-C','opt-level=3',p,'-o',exe);got=run(exe)
                    if got!=want:raise ValueError((name,cut,'independent report mismatch'))
                    result={'values':len(want.splitlines()),'output':sha(want)}
                row['evidence'][str(cut)]=result
            out['versions'][name]=row;print('report',name,'verified',flush=True)
    return out

def timing(cpus,rounds):
    allowed=os.sched_getaffinity(0)
    if not set(cpus)<=allowed or rounds<30 or rounds%6:raise ValueError('permitted CPUs, rounds >=30 divisible by six')
    out={'method':'Same 128-meter complete report verified every run, fresh native -O3 full processes, pinned CPU, balanced rotation and reversal including startup/allocation/compute/output. All forms same threshold and passes. Compile excluded; no cross-language timing.',
         'rounds':rounds,'cpus':{}}
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);cmds={};variants=sources();want=oracle(750)
        for k in ('previous','map_block','combined'):
            p=d/(k+'.cicada');p.write_text(variants[k]);exe=d/k
            run(sys.executable,ROOT/'cicada.py','build',p,'--ownership','checked','-O3','-o',exe);cmds[k]=exe
        keys=list(cmds)
        try:
            for cpu in cpus:
                os.sched_setaffinity(0,{cpu});times={k:[] for k in keys}
                def once(k):
                    start=time.perf_counter_ns();q=subprocess.run([cmds[k]],capture_output=True);end=time.perf_counter_ns()
                    if q.returncode or q.stdout!=want:raise ValueError('timed meter oracle mismatch')
                    return end-start
                for k in keys:once(k);once(k)
                for j in range(rounds):
                    order=keys[j%3:]+keys[:j%3]
                    if (j//3)%2:order.reverse()
                    for k in order:times[k].append(once(k))
                med={k:{'median_ms':statistics.median(v)/1e6,
                        'paired_speedup':statistics.median(a/b for a,b in zip(times[keys[0]],v)),
                        'faster_pairs':sum(b<a for a,b in zip(times[keys[0]],v))} for k,v in times.items()}
                out['cpus'][str(cpu)]={'samples_ns':times,'summary':med};print(cpu,med,flush=True)
        finally:os.sched_setaffinity(0,allowed)
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',required=True,type=Path)
    p.add_argument('--baseline',type=Path);p.add_argument('--timing-only',action='store_true')
    p.add_argument('--cpus',nargs='+',type=int,default=[5,8]);p.add_argument('--rounds',type=int,default=60);a=p.parse_args()
    if a.timing_only:
        out=json.loads(a.output.read_text());out['timing']=timing(a.cpus,a.rounds)
    else:
        if not a.baseline:raise ValueError('use pinned parent checkout')
        out={'parent':PARENT,'method':'Actual snapshot-bound compiler patch and full/compact model-view input + scripted successful exact JSON edit. Raw and plain counts also separately recorded. Same complete report algorithms, inputs and outputs; no model inference, actual billing or comprehension claimed.',
             'meter':meter(a.baseline.resolve()),'report':report(a.baseline.resolve())}
    a.output.write_text(json.dumps(out,indent=2)+'\n')
if __name__=='__main__':main()

