#!/usr/bin/env python3
"""Matched full meter and independent rolling-window reports; no model calls."""
from __future__ import annotations
import argparse
import importlib.util
import importlib.metadata
import json
import random
from pathlib import Path
import runpy
import sys
import tempfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
OLD=ROOT/'benchmarks/ordered-reductions'
spec=importlib.util.spec_from_file_location('previous_reductions',OLD/'measure.py')
m=importlib.util.module_from_spec(spec)
sys.path.insert(0,str(OLD));spec.loader.exec_module(m)

PARENT='0e7087479b3dcc20d2011a6a8ff555763b43e3ac'
FRONTEND='dd81091684d64b5e0b3ff7a8741b3145a2a38233c0c1663d20c38db46ac4cc4d'
NEW_FORMS='for j,total in rolling(A,width){body}: checked I array, width once; no windows when <=0 or >length; readonly start/sum, modular i64; source cannot be written, rebound or passed to writer in body. ?/~ a<b<=c: ordered chain, evaluate each operand once LTR, short-circuit; &&/||/! allowed in condition. min/max of a,b: numeric, same type, evaluate once LTR, first on tie/unordered.\n'
BASE_CARD=m.REDUCED_CARD
NEW_CARD=BASE_CARD+NEW_FORMS

def meter(enc,baseline):
    prior=json.loads((OLD/'verification.json').read_bytes())
    table={}
    for key,file,lang,card,oldkey in (
        ('baseline',HERE/'meter-baseline.nr','Niral',BASE_CARD,'reduced'),
        ('reduced',HERE/'meter.nr','Niral',NEW_CARD,None),
        ('python',OLD/'meter.py','Python','','python'),
        ('rust',OLD/'meter.rs','Rust','','rust')):
        src=file.read_text();pair=('750','700');reply=m.canon(list(pair));changed=src.replace(*pair)
        if src.count(pair[0])!=1:raise ValueError('meter edit not unique')
        with tempfile.TemporaryDirectory() as t:
            d=Path(t);p=d/('meter.nr' if lang=='Niral' else file.name);p.write_text(src)
            views=None;host=None
            if lang=='Niral':
                views,host=m.packet(d,p,'0');m.patch(d,p,host,pair)
            else:p.write_text(changed)
            if p.read_text()!=changed:raise ValueError('patch touched other source')
            rows={e.name:m.counts(e,src,lang,m.TASK,card,reply,views,host) for e in enc}
            if oldkey:
                old=prior['meter'][oldkey]
                if old['source_sha256']!=m.sha(src):raise ValueError('input changed')
                for e in enc:
                    for k in ('source','legend','full_input','edit_reply','complete'):
                        if rows[e.name][k]!=old['counts'][e.name][k]:raise ValueError(('prior matched counts changed',key,k))
            evidence={}
            for edited,source in ((False,src),(True,changed)):
                label='after' if edited else 'before';p.write_text(source);want=m.oracle.output(700 if edited else 750)
                if lang=='Niral':
                    value=m.native(d,p,want)
                    if key=='baseline' and baseline:
                        if m.native(d,p,want,baseline)!=value:raise ValueError('pinned prior native/packed changed')
                else:
                    if lang=='Python':got=m.call(sys.executable,p,cwd=d)
                    else:
                        exe=d/'rust';m.call('rustc','--edition=2021','-C','opt-level=3',p,'-o',exe,cwd=d);got=m.call(exe,cwd=d)
                    if got!=want:raise ValueError('other-language meter output mismatch')
                    value={'outputs':len(got.splitlines()),'output_sha256':m.sha(got)}
                expected=prior['meter']['reduced']['oracle'][label]
                if value['outputs']!=expected['outputs'] or value['output_sha256']!=expected['output_sha256']:
                    raise ValueError('previous oracle changed')
                evidence[label]=value
            table[key]={'counts':rows,'oracle':evidence,'source_sha256':m.sha(src)}
        print('meter',key,'verified',flush=True)
    return table

OLD_WINDOW=''' :names
@1:report(v:I,width:i)i{
 total,best,band,excess:=0;start:=-1;limit:=40;
 ?width>0&&width<=l(v){
  for end in l(v){
   total+=v[end];
   ?end>=width{total-=v[end-width];}
   ?end>=width-1{
    ?start<0||total>best{best=total;start=end-width+1;}
    ?10<=total&&total<limit{band+=1;}
    ?total>=limit{excess+=total-limit;}
   }
  }
 }
 !start,best,band,excess;^0;
}
'''
NEW_WINDOW=''' :names
@1:report(v:I,width:i)i{
 best,band,excess:=0;start:=-1;limit:=40;
 for j,total in rolling(v,width){
  ?start<0||total>best{best=total;start=j;}
  ?10<=total<limit{band+=1;}
  ?total>=limit{excess+=total-limit;}
 }
 !start,best,band,excess;^0;
}
'''
PY_WINDOW='''def report(v,w):
    best=band=excess=0
    start=-1
    limit=40
    if 0<w<=len(v):
        total=sum(v[:w])
        for j in range(len(v)-w+1):
            if j: total+=v[j+w-1]-v[j-1]
            if start<0 or total>best: best,start=total,j
            if 10<=total<limit: band+=1
            if total>=limit: excess+=total-limit
    print(start,best,band,excess,sep="\\n")
'''
RUST_WINDOW='''fn report(v:&[i64],width:i64){
 let(mut best,mut band,mut excess,mut start)=(0,0,0,-1);
 let limit=40;
 if width>0 && width<=v.len() as i64{
  let w=width as usize;let mut total=v[..w].iter().sum::<i64>();
  for j in 0..=v.len()-w{
   if j>0{total+=v[j+w-1]-v[j-1];}
   if start<0||total>best{best=total;start=j as i64;}
   if 10<=total&&total<limit{band+=1;}
   if total>=limit{excess+=total-limit;}
  }
 }
 println!("{}\\n{}\\n{}\\n{}",start,best,band,excess);
}
'''
W_TASK='Change the upper band/high excess threshold from 40 to 45. Preserve first greatest window start, greatest sum, count in [10,limit), total excess, empty/invalid handling and original array.'
W_CARD=':names @id:alias(arg:type)ret. i wrap64, I integer array, l length; params borrowed. := declares, +=/-= updates, a,b:=scalar literal; scalar copies. for j in [lo,]hi{body} ascending integer range, bounds once. ? cond{yes}:{no} branch, ^ return, !a,b; prints each sequentially. &&/|| short-circuit. Checked ownership.\n'
W_NEW=W_CARD+NEW_FORMS.split(' min/max')[0]+'\n'
def samples():
    r=random.Random(20261224)
    fixed=[([],0),([],1),([1],-1),([1],0),([7],1),([7],2),([-5]*6,3),([5]*6,2),([10,30,15,-5,50],2),([7,10,39,40,45,46],1)]
    for n in (1,2,7,31,128):
        v=[r.randrange(-100,101) for _ in range(n)]
        for w in (0,1,2,5,n,n+1):fixed.append((v,w))
    return fixed

def expected(edited):
    limit=45 if edited else 40;outputs=[]
    for v,w in samples():
        sums=[sum(v[j:j+w]) for j in range(len(v)-w+1)] if 0<w<=len(v) else []
        start=max(range(len(sums)),key=sums.__getitem__,default=-1)
        outputs.extend([start,sums[start] if sums else 0,sum(10<=s<limit for s in sums),sum(max(s-limit,0) for s in sums),*v])
    return ''.join(f'{x}\n' for x in outputs).encode()

def driver(lang):
    if lang=='Niral':
        return '\n@0()i{'+''.join('{using v:=I('+str(len(v))+');'+''.join(f'v[{j}]={x};' for j,x in enumerate(v))+f'report(v,{w});' + ''.join(f'!v[{j}];' for j in range(len(v)))+'}' for v,w in samples())+'^0;}'
    if lang=='Python':
        return '\nfor v,w in '+repr(samples())+':\n    report(v,w)\n    for x in v: print(x)\n'
    parts=['\nfn main(){']
    for v,w in samples():parts.append('{let v:Vec<i64>=vec!['+','.join(map(str,v))+f'];report(&v,{w});for x in v{{println!("{{}}",x);}}}}')
    return '\n'.join(parts)+'\n}\n'

def independent(enc,baseline):
    table={}
    for key,src,lang,card in (('baseline',OLD_WINDOW,'Niral',W_CARD),('reduced',NEW_WINDOW,'Niral',W_NEW),('python',PY_WINDOW,'Python',''),('rust',RUST_WINDOW,'Rust','')):
        # The task-visible report is the same for each language. The fixed
        # driver is unchanged, separately generated and not part of the edit.
        pair=('40','45');reply=m.canon(list(pair))
        if src.count(pair[0])!=1:raise ValueError('window edit not unique')
        changed=src.replace(*pair)
        with tempfile.TemporaryDirectory() as t:
            d=Path(t);p=d/('report.nr' if lang=='Niral' else 'report.py' if lang=='Python' else 'report.rs');p.write_text(src)
            views=host=None
            if lang=='Niral':
                views,host=m.packet(d,p,'report');m.patch(d,p,host,pair)
            else:p.write_text(changed)
            if p.read_text()!=changed:raise ValueError('window patch touched other source')
            rows={e.name:m.counts(e,src,lang,W_TASK,card,reply,views,host) for e in enc}
            evidence={}
            for edited,source in ((False,src),(True,changed)):
                p.write_text(source+driver(lang));want=expected(edited)
                if lang=='Niral':
                    value=m.native(d,p,want,opts=('3',))
                    if key=='baseline' and baseline and m.native(d,p,want,baseline)!=value:
                        raise ValueError('prior independent baseline changed')
                else:
                    if lang=='Python':got=m.call(sys.executable,p,cwd=d)
                    else:
                        exe=d/'rust';m.call('rustc','--edition=2021','-C','opt-level=3',p,'-o',exe,cwd=d);got=m.call(exe,cwd=d)
                    if got!=want:raise ValueError(('independent oracle mismatch',lang))
                    value={'outputs':len(got.splitlines()),'output_sha256':m.sha(got)}
                evidence['after' if edited else 'before']=value
            table[key]={'source':src,'counts':rows,'oracle':evidence}
        print('windows',key,'verified',flush=True)
    return {'samples':len(samples()),'seed':20261224,'languages':table}

def main():
    import tiktoken
    p=argparse.ArgumentParser();p.add_argument('--output',required=True,type=Path);p.add_argument('--baseline',type=Path)
    p.add_argument('--timing',action='store_true');p.add_argument('--timing-only',action='store_true')
    p.add_argument('--cpus',nargs='+',type=int,default=[5,8]);p.add_argument('--rounds',type=int,default=24);args=p.parse_args()
    if args.timing_only:
        out=json.loads(args.output.read_bytes())
    else:
        enc=[tiktoken.get_encoding(k) for k in ('o200k_base','cl100k_base')]
        out={'parent':PARENT,'prior_receipt_sha256':m.sha((OLD/'verification.json').read_bytes()),'tokenizer':importlib.metadata.version('tiktoken'),
             'scope':'All 17 original meter fields, inputs and thresholds retained; both old/new linear demand scans, rolling updates subtract outgoing then add incoming instead of previous opposite order (identical integer wrap64), no extra buffer. Same shift min and chain bounds. Independent bounded integers, direct sliding-window oracle, no model inference. Cards and host selectors counted separately.'}
        out['meter']=meter(enc,args.baseline);out['independent']=independent(enc,args.baseline)
        if args.baseline:
            with tempfile.TemporaryDirectory() as t:
                f=Path(t)/'controls.json';runpy.run_path(str(ROOT/'benchmarks/checked-ownership/verify.py'))['verify'](args.baseline,f,PARENT,FRONTEND)
                out['controls']=json.loads(f.read_bytes())
    if args.timing or args.timing_only:
        m.HERE=HERE;out['timing']=m.timing(args.cpus,args.rounds)
    args.output.write_text(json.dumps(out,indent=2)+'\n')
    print(json.dumps({k:v['counts'] for k,v in out['meter'].items()},indent=2))

if __name__=='__main__':main()
