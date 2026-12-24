#!/usr/bin/env python3
"""General streaming windows/divmod: exact full meter and two image workloads."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import random
import runpy
import statistics
import subprocess
import sys
import tempfile
import time

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
B=ROOT/'benchmarks'
sys.path.insert(0,str(ROOT))
import niral as nr
base_tools=runpy.run_path(str(B/'value-iteration/verify.py'))
previous=runpy.run_path(str(B/'aggregate-updates/verify.py'))
PARENT='6c2b8fcb5211fee94fe790bcaf5db30c7425c477'
build=base_tools['build'];sha=base_tools['sha'];run=base_tools['run']
payload=base_tools['payload'];minified=base_tools['minified'];fixture=base_tools['fixture']
meter_oracle=base_tools['meter_oracle'];METER_TASK=base_tools['METER_TASK']
legacy_packed=previous['legacy_packed']

def replace(s,a,b):
    if s.count(a)!=1:raise ValueError('exact rewrite target changed: '+a)
    return s.replace(a,b)

def meter_divmod(s):
    s=replace(s,'day:=slot/96;quarter:=slot%96;','day,quarter:=divmod of slot,96;')
    return replace(s,'quarter:=slot%96;day:=slot/96;','day,quarter:=divmod of slot,96;')

def meter_blocks(s):
    s=replace(s,'for day in l(readings)/96{\n  ?day%7<5{\n   base:=day*96;','for day,base,end in blocks(readings,96){\n  ?day%7<5{')
    return replace(s,'map day in l(data)/96:sum of data[day*96:day*96+96]','map lo,hi in blocks(data,96):sum of data[lo:hi]')

def meter_adjacent(s):
    return replace(s,'''for j,total of totals{
  ?total>totals[peak]:peak=j;
  ?j>0{
   change:=total-totals[j-1];
   top rise,day:change,j;
  }''','''for j,prev,total in adjacent(totals){
  ?total>totals[peak]:peak=j;
  top rise,day:total-prev,j;''')

def meter_explicit(s):
    # Natural equivalent algorithms using only previously supported source:
    # a single quotient, cached previous read, complete blocks via induction.
    s=replace(s,'day:=slot/96;quarter:=slot%96;','day:i=slot/96;quarter:i=slot-day*96;')
    s=replace(s,'quarter:=slot%96;day:=slot/96;','day:i=slot/96;quarter:i=slot-day*96;')
    s=replace(s,''' for j,total of totals{
  ?total>totals[peak]:peak=j;
  ?j>0{
   change:=total-totals[j-1];
   top rise,day:change,j;
  }
  weekend+=i(j%7>=5)*total;
 }''',''' length:=l(totals);
 ?length>1{
  cached:=totals[0];
  for j in 1,length{
   prev:=cached;total:=totals[j];cached=total;
   ?total>totals[peak]:peak=j;
   top rise,day:total-prev,j;
   weekend+=i(j%7>=5)*total;
  }
 }''')
    s=replace(s,' for day in l(readings)/96{\n  ?day%7<5{\n   base:=day*96;',' base:=0;\n for day in l(readings)/96{\n  ?day%7<5{')
    s=replace(s,'  }\n }\n !days,volume,savings;^0;','  }\n  base+=96;\n }\n !days,volume,savings;^0;')
    s=replace(s,' using totals:I=map day in l(data)/96:sum of data[day*96:day*96+96];',
       ''' offset:=0;
 using totals:I=map day in l(data)/96{
  lo:=offset;hi:=lo+96;offset=hi;
  value:i=sum of data[lo:hi];yield value;
 };''')
    return s

def meter_sources():
    old=json.loads((B/'aggregate-updates/verification.json').read_text())['meter']['fused']['source']
    all_=meter_adjacent(meter_blocks(meter_divmod(old)))
    return {'previous':old,'divmod':meter_divmod(old),'blocks':meter_blocks(old),'adjacent':meter_adjacent(old),
            'explicit':meter_explicit(old),'combined':all_,'previous_minified':minified(old),'combined_minified':minified(all_)}

def verify_meter(parent):
    table={}
    for name,src in meter_sources().items():
        old=parent if name.startswith('previous') or name=='explicit' else None
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);p=d/'meter.cicada';p.write_text(src)
            row={'source':src,'counts':payload(old,p,'0',METER_TASK,['limit:=750','limit:=700']),'evidence':{}}
            for threshold in (750,700):
                s=src.replace('limit:=750','limit:='+str(threshold));want=meter_oracle(threshold)
                result=build(d,s,want,'023s')
                legacy_packed(parent,d,s,result,want)
                if old:
                    pp=d/'parent.cicada';pp.write_text(s);wb=d/'old.nb'
                    run(sys.executable,parent/'cicada.py','pack',pp,'--ownership','checked','-o',wb)
                    assert sha(wb.read_bytes())==result['wire']
                if name.endswith('_minified'):assert result==table[name.removesuffix('_minified')]['evidence'][str(threshold)]
                row['evidence'][str(threshold)]=result
            table[name]=row
            print('meter',name,'exact',flush=True)
    return table

# Adaptive scalar quantization of a real luminance stream: the preceding
# snapshot chooses a positive quantization step, then quotient and residual
# exactly reconstruct this pixel. We also report difference energy and a
# position-weighted quantization statistic. All four totals are exact.
QUANT_HEADER=""":names
@1:report(v:I){
 cut:=16;
 quotientTotal,remainderTotal,differenceEnergy,weighted:=0;
"""
QUANT_TERM="""step:=1+prev%cut;
  q:=x/step;rem:=x%step;
  quotientTotal+=q;remainderTotal+=rem;
  differenceEnergy+=(x-prev)*(x-prev);
  weighted+=j*(q+rem);
"""
QUANT_FOOT=""" !quotientTotal,remainderTotal,differenceEnergy,weighted;^0;
}
"""
QUANT_INDEX=QUANT_HEADER+''' for j in 1,l(v){
  prev:=v[j-1];x:=v[j];
  '''+QUANT_TERM+''' }
'''+QUANT_FOOT
QUANT_CACHED=QUANT_HEADER+''' length:=l(v);
 ?length>1{
  cached:=v[0];
  for j in 1,length{
   prev:=cached;x:=v[j];cached=x;
   '''+QUANT_TERM+'''  }
 }
'''+QUANT_FOOT
QUANT_ONE=QUANT_CACHED.replace('q:=x/step;rem:=x%step;','q:i=x/step;rem:i=x-q*step;')
QUANT_NEW=QUANT_HEADER+''' for j,prev,x in adjacent(v){
  '''+QUANT_TERM.replace('q:=x/step;rem:=x%step;','q,rem:=divmod of x,step;')+''' }
'''+QUANT_FOOT
QUANT={'indexed_two':QUANT_INDEX,'cached_two':QUANT_CACHED,'cached_one':QUANT_ONE,'stream_divmod':QUANT_NEW}
QUANT_TASK='Change the adaptive quantization step modulus from 16 to 24. Keep all four report fields and ordered pixel traversal unchanged.'

BLOCK_HEADER=""":names
@1:report(v:I)I{
 width:=1024;
"""
BLOCK_COUNT=""" length:=l(v);count:=0;?width>0:count=length/width;
"""
BLOCK_MULTIPLY=BLOCK_HEADER+BLOCK_COUNT+''' parts:I=map j in count:sum of v[j*width:j*width+width];
 ^parts;
}
'''
BLOCK_OFFSET=BLOCK_HEADER+BLOCK_COUNT+''' offset:=0;
 parts:I=map j in count{
  lo:=offset;hi:=lo+width;offset=hi;
  value:i=sum of v[lo:hi];yield value;
 };
 ^parts;
}
'''
BLOCK_NEW=BLOCK_HEADER+''' parts:I=map lo,hi in blocks(v,width):sum of v[lo:hi];
 ^parts;
}
'''
BLOCKS={'multiply':BLOCK_MULTIPLY,'offset':BLOCK_OFFSET,'blocks':BLOCK_NEW}
BLOCK_TASK='Change the full block width from 1024 to 512. Keep the partition order, complete-block-only tail rule and exact sums unchanged.'

def quant_oracle(values,cut):
    qt=rt=energy=weighted=0
    for j in range(1,len(values)):
        prev,x=values[j-1],values[j];q,r=divmod(x,1+prev%cut)
        qt+=q;rt+=r;energy+=(x-prev)**2;weighted+=j*(q+r)
    return [qt,rt,energy,weighted]
def block_oracle(values,width):
    return [sum(values[j:j+width]) for j in range(0,len(values)-width+1,width)] if width>0 else []
def samples():
    fixed=[[],[0],[255],[0,255],[255,0],[0]*8,[255]*8,list(range(32)),[0,16,24,15,23,1,254,255]]
    rng=random.Random(261225)
    return fixed+[[rng.randrange(256) for _ in range(n)] for n in range(1,45)]
def block_values(v,width):return [len(block_oracle(v,width)),*block_oracle(v,width)]
def image_driver(kind,repeats):
    body='report(data);' if kind=='quant' else 'out:=report(data);!l(out);for x of out{!x;}f(out);'
    return f'''@0(){{
 argc:=x10();?argc!=2:^2;
 input:=x11(1);raw:=x5(input);x4(input);
 n:=x1(raw);data:I=map j in n:x2(raw,j);x4(raw);
 for rep in {repeats}{{{body}}}
 f(data);^0;
}}
'''
def vector_driver(kind,vectors):
    body='@0(){\n'
    for v in vectors:
        body+='{using a:=I('+str(len(v))+');'+''.join(f'a[{j}]={x};' for j,x in enumerate(v))
        body+=('report(a);' if kind=='quant' else 'using b:=report(a);!l(b);for x of b{!x;}')+'for x of a{!x;}}\n'
    return body+'^0;}\n'
def bytes_(values):return ''.join(f'{x}\n' for x in values).encode()
def oracle(kind,values,param):
    return quant_oracle(values,param) if kind=='quant' else block_values(values,param)
def verify_report(parent,jpeg,kind):
    data=samples();reports=QUANT if kind=='quant' else BLOCKS
    literal='cut:=' if kind=='quant' else 'width:='
    full_values=(16,24) if kind=='quant' else (1024,512)
    vector_values=full_values if kind=='quant' else (3,5)
    task=QUANT_TASK if kind=='quant' else BLOCK_TASK
    table={'versions':{},'checked_vectors':len(data),'task':task,'full_params':list(full_values),'vector_params':list(vector_values)}
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);photo,values,meta=fixture(jpeg,d);table['fixture']=meta
        for name,src in reports.items():
            p=d/'report.cicada';p.write_text(src)
            old=parent if name not in ('stream_divmod','blocks') else None
            pair=[literal+str(full_values[0]),literal+str(full_values[1])]
            metrics=payload(old,p,'report',task,pair)
            row={'source':src,'counts':metrics,'checked':{},'photo':{}}
            for n in vector_values:
                case=src.replace(pair[0],literal+str(n))+vector_driver(kind,data)
                want=bytes_(q for v in data for q in [*oracle(kind,v,n),*v])
                result=build(d,case,want,'023s');legacy_packed(parent,d,case,result,want)
                row['checked'][str(n)]=result
            for n in full_values:
                source=d/'full.cicada';source.write_text(src.replace(pair[0],literal+str(n))+image_driver(kind,1))
                wire=d/'app.nb';run(sys.executable,ROOT/'cicada.py','pack',source,'--ownership','manual','-o',wire)
                if old:
                    prev=d/'old.nb';run(sys.executable,parent/'cicada.py','pack',source,'--ownership','manual','-o',prev)
                    assert prev.read_bytes()==wire.read_bytes()
                vals=oracle(kind,values,n);want=bytes_(vals)
                evidence={'wire':sha(wire.read_bytes()),'pixels':len(values),'output_values':len(vals),'output_sha256':sha(want),'native':{}}
                if kind=='quant':evidence['statistics']=vals
                for opt in '023s':
                    hashes=[]
                    for compiler,f in [(ROOT,source),(ROOT,wire),(parent,wire)]:
                        exe=d/'image'
                        run(sys.executable,compiler/'cicada.py','build',f,'--ownership','manual','-O'+opt,'-o',exe)
                        assert run(exe,photo)==want
                        hashes.append(sha(exe.read_bytes()))
                    assert len(set(hashes))==1
                    evidence['native']['-O'+opt]=hashes[0]
                row['photo'][str(n)]=evidence
            table['versions'][name]=row
            print(kind,name,'exact',flush=True)
    return table

def timing(parent,jpeg,cpus,rounds):
    allowed=os.sched_getaffinity(0)
    if not set(cpus)<=allowed or rounds<60 or rounds%60:raise ValueError('permitted CPUs; rounds >=60 divisible by 60')
    out={'method':'Fresh native -O3 full process pinned to one logical CPU, warmup and balanced rotation/reversal, every stdout independently checked. Full meter previous/explicit built by pinned parent, new syntax by current compiler; prior original source image remains identical. Real luminance input from fixed JPEG, byte I/O and array setup inside each process. Adjacent adaptive quantization comparison separates repeated reads/quotient from manually cached snapshot and quotient reuse. Block sums compare multiply endpoints, manually incremented endpoints and blocks syntax. Repeated reporting amortizes input/array setup, not isolated kernel timing.',
         'rounds':rounds,'workloads':{}}
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);photo,values,_=fixture(jpeg,d);cmd={}
        def compile_(name,src,pic=False,compiler=ROOT):
            p=d/(name+'.cicada');p.write_text(src);exe=d/name
            run(sys.executable,compiler/'cicada.py','build',p,'--ownership','manual' if pic else 'checked','-O3','-o',exe)
            return [exe,photo] if pic else [exe]
        meter=meter_sources()
        cmd['meter']={k:compile_('meter_'+k,meter[k],compiler=parent if k in ('previous','explicit') else ROOT)
                      for k in ('previous','divmod','blocks','adjacent','explicit','combined')}
        oldnew=compile_('meter_old_current',meter['previous'])
        assert oldnew[0].read_bytes()==cmd['meter']['previous'][0].read_bytes()
        for kind,reps,forms in [('quant',1,QUANT),('quant',8,QUANT),('block',1,BLOCKS),('block',4,BLOCKS)]:
            cmd[kind+'_'+str(reps)]={k:compile_(f'{kind}_{reps}_{k}',src+image_driver(kind,reps),True,parent if k not in ('stream_divmod','blocks') else ROOT)
                                     for k,src in forms.items()}
        for key,cmds in cmd.items():
            if key=='meter':want=meter_oracle(750)
            else:
                kind,reps=key.split('_');want=bytes_(oracle(kind,values,16 if kind=='quant' else 1024))*int(reps)
            keys=list(cmds);rows={}
            try:
                for cpu in cpus:
                    os.sched_setaffinity(0,{cpu});samples_={k:[] for k in keys}
                    def once(k):
                        start=time.perf_counter_ns();q=subprocess.run(list(map(str,cmds[k])),capture_output=True);end=time.perf_counter_ns()
                        if q.returncode or q.stdout!=want:raise ValueError(f'timed exact stdout differs {key}/{k}')
                        return end-start
                    for k in keys:once(k);once(k)
                    for j in range(rounds):
                        shift=j%len(keys);order=keys[shift:]+keys[:shift]
                        if (j//len(keys))%2:order.reverse()
                        for k in order:samples_[k].append(once(k))
                    stats={}
                    for k,ts in samples_.items():
                        ms=[x/1e6 for x in ts];q=statistics.quantiles(ms,n=4,method='inclusive')
                        stats[k]={'median_ms':statistics.median(ms),'q1_ms':q[0],'q3_ms':q[2],
                            'paired_base_over_variant':statistics.median(a/b for a,b in zip(samples_[keys[0]],ts)),
                            'faster_than_base_pairs':sum(b<a for a,b in zip(samples_[keys[0]],ts))}
                    variant=keys[-1];explicit='explicit' if key=='meter' else 'cached_one' if key.startswith('quant') else 'offset'
                    stats[variant]['paired_explicit_over_variant']=statistics.median(a/b for a,b in zip(samples_[explicit],samples_[variant]))
                    rows[str(cpu)]={'samples_ns':samples_,'summary':stats};print(key,cpu,stats,flush=True)
            finally:os.sched_setaffinity(0,allowed)
            out['workloads'][key]=rows
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',required=True,type=Path);p.add_argument('--photo',required=True,type=Path);p.add_argument('--output',required=True,type=Path)
    p.add_argument('--timing-only',action='store_true');p.add_argument('--cpus',nargs='+',type=int,default=[5,8]);p.add_argument('--rounds',type=int,default=60)
    a=p.parse_args();parent=a.baseline.resolve();photo=a.photo.resolve()
    if a.timing_only:
        out=json.loads(a.output.read_text());out['timing']=timing(parent,photo,a.cpus,a.rounds)
    else:
        out={'parent':PARENT,'method':'Complete exact meter outputs at 750 and 700, both public tokenizers and actual guarded literal patch plus complete warm/cold model text, scripted edits (no model inference/billing). Independent adaptive quantization and complete-block-sum image reports on 53 vector cases and all 587,776 Blue Marble luminance values at two parameter settings. New source/packed exact native image and old parent builds new packed images across four optimization levels.',
             'meter':verify_meter(parent),'quant':verify_report(parent,photo,'quant'),'blocks':verify_report(parent,photo,'block')}
    a.output.write_text(json.dumps(out,indent=2)+'\n')
if __name__=='__main__':main()
