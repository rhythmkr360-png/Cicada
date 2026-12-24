#!/usr/bin/env python3
"""Seeded accumulator shorthand: identical meter audit and real raster statistics."""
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
previous=runpy.run_path(str(B/'value-iteration/verify.py'))
PARENT='58cbff57ee4566704893612936a53477981bc324'
build=previous['build'];sha=previous['sha'];run=previous['run']
payload=previous['payload'];minified=previous['minified'];fixture=previous['fixture']
meter_oracle=previous['meter_oracle'];METER_TASK=previous['METER_TASK']
REPORT_TASK='Change the bright luminance threshold from 192 to 200. Keep all other statistics, ordering and input unchanged.'
THRESHOLDS=(192,200)

def meter_sources():
    base=json.loads((B/'value-iteration/verification.json').read_text())['meter']['values']['source']
    new=base.replace('?rolling>best{best=rolling;start=j;}','top best,start:rolling,j;').replace(
        '''?rolling>=4*limit{
   events+=i(streak==0);
   streak+=1;
   ?streak>longest:longest=streak;
   excess+=rolling-4*limit;
  }:{streak=0;}''',
        'runs streak,events,longest:rolling>=4*limit{excess+=rolling-4*limit;}').replace(
        '?change>rise{rise=change;day=j;}','top rise,day:change,j;')
    assert new!=base and new.count('top best,start:')==1 and new.count('runs streak,events,longest:')==1
    return {'previous':base,'previous_minified':minified(base),'fused':new,'fused_minified':minified(new)}

def legacy_packed(parent,d,src,result,want,checked=True):
    # Both newly introduced statements lower entirely to historical NRL1
    # primitives. The unchanged parent must compile their packed bodies.
    mode='checked' if checked else 'manual';wire=d/'case.nb';p=d/'legacy.cicada'
    p.write_text(src)
    run(sys.executable,ROOT/'cicada.py','pack',p,'--ownership',mode,'-o',wire)
    assert sha(wire.read_bytes())==result['wire']
    exe=d/'legacy'
    for opt in '023s':
        run(sys.executable,parent/'cicada.py','build',wire,'--ownership',mode,'-O'+opt,'-o',exe)
        assert sha(exe.read_bytes())==result['native']['-O'+opt] and run(exe)==want

def verify_meter(parent):
    table={}
    for name,src in meter_sources().items():
        old=parent if name.startswith('previous') else None
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);p=d/'meter.cicada';p.write_text(src)
            row={'source':src,'counts':payload(old,p,'0',METER_TASK,['limit:=750','limit:=700']),'evidence':{}}
            for threshold in (750,700):
                s=src.replace('limit:=750','limit:='+str(threshold));want=meter_oracle(threshold)
                result=build(d,s,want,'023s')
                legacy_packed(parent,d,s,result,want)
                if old:
                    pp=d/'parent.cicada';pp.write_text(s);wb=d/'old.nb';run(sys.executable,parent/'cicada.py','pack',pp,'--ownership','checked','-o',wb)
                    assert sha(wb.read_bytes())==result['wire']
                if name.endswith('_minified'):assert result==table[name.removesuffix('_minified')]['evidence'][str(threshold)]
                if name.startswith('fused'):
                    for opt in ('-O2','-O3','-Os'):
                        assert result['native'][opt]==table['previous']['evidence'][str(threshold)]['native'][opt]

                row['evidence'][str(threshold)]=result
            table[name]=row
            print('meter',name,'exact',flush=True)
    return table

HEADER=""":names
@1:report(v:I){
 cut:=192;
 best,idx,streak,events,longest,count,excess:=0;
"""
OUTPUT=""" !best,idx,events,longest,total,count,excess;^0;
}
"""
MAX='?x>best{best=x;idx=j;}'
RUN='''?x>=cut{
   events+=i(streak==0);streak+=1;
   ?streak>longest:longest=streak;
   count+=1;excess+=x-cut;
  }:{streak=0;}'''
SEPARATE=HEADER+f''' for j,x of v{{{MAX}}}
 for x of v{{{RUN}}}
 total:i=sum of v;
'''+OUTPUT
FUSED_EXPLICIT=HEADER+f''' total:=0;
 for j,x of v{{
  {MAX}
  total+=x;
  {RUN}
 }}
'''+OUTPUT
# Same ordinary typed statement graph as the shorthand: +0 enforces i
# even on packed input, and optimizes away. Natural direct assignment above
# is also a comparison, not inflated by a needless copy.
FUSED_IDENTITY=FUSED_EXPLICIT.replace('idx=j;','idx=j+0;').replace(
    '?streak>longest:longest=streak;','?streak>longest{longest=streak;}')
FUSED=HEADER+''' total:=0;
 for j,x of v{
  top best,idx:x,j;
  total+=x;
  runs streak,events,longest:x>=cut{count+=1;excess+=x-cut;}
 }
'''+OUTPUT

def image_driver(repeats):
    return f'''@0(){{
 argc:=x10();?argc!=2:^2;
 input:=x11(1);raw:=x5(input);x4(input);
 n:=x1(raw);data:I=map j in n:x2(raw,j);x4(raw);
 for rep in {repeats}{{report(data);}}
 f(data);^0;
}}
'''
def wrap(x):return (x+(1<<63))%(1<<64)-(1<<63)
def oracle(values,cut):
    best=idx=events=longest=streak=total=count=excess=0
    for j,x in enumerate(values):
        if x>best:best,idx=x,j
        total=wrap(total+x)
        if x>=cut:
            events=wrap(events+int(streak==0));streak=wrap(streak+1)
            longest=max(longest,streak);count=wrap(count+1);excess=wrap(excess+wrap(x-cut))
        else:streak=0
    return [best,idx,events,longest,total,count,excess]
def samples():
    fixed=[[],[0],[-1],[-3,-1,-2],[-9223372036854775808,9223372036854775807,9223372036854775807],
        [191,192,199,200,255,192,0,0,255],[255,0,255],[192]*8,[0]*16,[200]*4]
    rng=random.Random(261224)
    return fixed+[[rng.randrange(-128,384) for _ in range(n)] for n in range(1,44)]
def checked_driver(vectors):
    body='@0(){\n'
    for v in vectors:
        body+='{using a:=I('+str(len(v))+');'+''.join(f'a[{j}]={x};' for j,x in enumerate(v))+'report(a);for x of a{!x;}}\n'
    return body+'^0;}\n'
def summary_bytes(values,cut):
    return ''.join(f'{q}\n' for q in oracle(values,cut)).encode()
def want_vectors(vectors,cut):
    return ''.join(f'{q}\n' for v in vectors for q in [*oracle(v,cut),*v]).encode()
REPORTS={'separate':SEPARATE,'fused_explicit':FUSED_EXPLICIT,'fused_identity':FUSED_IDENTITY,'fused':FUSED}

def verify_report(parent,jpeg):
    data=samples();table={'versions':{},'checked_vectors':len(data),'task':REPORT_TASK}
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);photo,values,meta=fixture(jpeg,d)
        table['fixture']=meta
        for name,src in REPORTS.items():
            p=d/'report.cicada';p.write_text(src);old=parent if name!='fused' else None
            metrics=payload(old,p,'report',REPORT_TASK,['cut:=192','cut:=200'])
            row={'source':src,'counts':metrics,'checked':{},'photo':{}}
            for cut in THRESHOLDS:
                edited=src.replace('cut:=192','cut:='+str(cut))
                case=edited+checked_driver(data);want=want_vectors(data,cut)
                result=build(d,case,want,'023s')
                legacy_packed(parent,d,case,result,want)
                row['checked'][str(cut)]=result
                source=d/'full.cicada';source.write_text(edited+image_driver(1))
                wire=d/'app.nb';run(sys.executable,ROOT/'cicada.py','pack',source,'--ownership','manual','-o',wire)
                if old:
                    prev=d/'old.nb';run(sys.executable,parent/'cicada.py','pack',source,'--ownership','manual','-o',prev)
                    assert prev.read_bytes()==wire.read_bytes()
                want=summary_bytes(values,cut)
                evidence={'wire':sha(wire.read_bytes()),'pixels':len(values),'values':oracle(values,cut),'output_sha256':sha(want),'native':{}}
                for opt in '023s':
                    hashes=[]
                    for compiler,f in [(ROOT,source),(ROOT,wire),(parent,wire)]:
                        exe=d/'image'
                        run(sys.executable,compiler/'cicada.py','build',f,'--ownership','manual','-O'+opt,'-o',exe)
                        assert run(exe,photo)==want
                        hashes.append(sha(exe.read_bytes()))
                    assert len(set(hashes))==1
                    evidence['native']['-O'+opt]=hashes[0]
                row['photo'][str(cut)]=evidence
            if name=='fused':
                # Integer identity enforces i in source and packed input.
                # At optimized levels it disappears: the shorthand must
                # have exactly the natural ordinary fused machine code.
                for k in ('checked','photo'):
                    assert row[k]==table['versions']['fused_identity'][k]
                    for cut in THRESHOLDS:
                        for opt in ('-O2','-O3','-Os'):
                            assert row[k][str(cut)]['native'][opt]==table['versions']['fused_explicit'][k][str(cut)]['native'][opt]
            table['versions'][name]=row
            print('report',name,'exact',flush=True)
    return table

def timing(parent,jpeg,cpus,rounds):
    allowed=os.sched_getaffinity(0)
    if not set(cpus)<=allowed or rounds<30 or rounds%6:raise ValueError('permitted CPUs; rounds >=30 divisible by 6')
    out={'method':'Fresh native -O3 full process pinned to one logical CPU, warmup and balanced rotation/reversal, stdout independently checked on every run. Meter baseline built by pinned parent; old source under new compiler is byte-identical. Real raster report has a natural former three-pass implementation, an ordinary manually fused one-pass implementation, and one-pass shorthand. Full image input/decode-to-luma done once outside process; byte read/array allocation and report(s) inside process. Single and eight consecutive reports use same input in each process; repeated reporting amortizes buffer setup, not pure kernel timing. No cross-language or full-compiler performance claim.',
         'rounds':rounds,'workloads':{}}
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);photo,values,_=fixture(jpeg,d);cmd={}
        meter=meter_sources()
        def compile_(name,src,pic=False,compiler=ROOT):
            p=d/(name+'.cicada');p.write_text(src);exe=d/name
            run(sys.executable,compiler/'cicada.py','build',p,'--ownership','manual' if pic else 'checked','-O3','-o',exe)
            return [exe,photo] if pic else [exe]
        cmd['meter']={'previous':compile_('meter_old',meter['previous'],compiler=parent),
                      'fused':compile_('meter_new',meter['fused'])}
        oldnew=compile_('meter_old_current',meter['previous'])
        assert oldnew[0].read_bytes()==cmd['meter']['previous'][0].read_bytes()==cmd['meter']['fused'][0].read_bytes()
        for repeat in (1,8):
            cmds={}
            for k in ('separate','fused_explicit','fused'):
                cmds[k]=compile_(f'photo_{repeat}_{k}',REPORTS[k]+image_driver(repeat),True,parent if k!='fused' else ROOT)
            control=compile_(f'photo_{repeat}_identity',FUSED_IDENTITY+image_driver(repeat),True,parent)
            assert cmds['fused'][0].read_bytes()==control[0].read_bytes()==cmds['fused_explicit'][0].read_bytes()
            cmd['photo_'+str(repeat)]=cmds
        for key,cmds in cmd.items():
            want=meter_oracle(750) if key=='meter' else summary_bytes(values,192)*int(key.split('_')[1])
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
                    if key.startswith('photo'):
                        stats['fused']['paired_explicit_over_fused']=statistics.median(a/b for a,b in zip(samples_['fused_explicit'],samples_['fused']))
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
        out={'parent':PARENT,'method':'Exact full meter source and outputs at both thresholds, independent exposure run/statistics on 53 vector cases and full Blue Marble raster at both thresholds. Compare raw tokenizers, real CLI literal edit and complete warm/cold model text (scripted edit protocol, no inference/billing). New source/packed same image, historical parent builds new packed images, original source/packed unaffected. O0/O2/O3/Os.',
             'meter':verify_meter(parent),'photo':verify_report(parent,photo)}
    a.output.write_text(json.dumps(out,indent=2)+'\n')
if __name__=='__main__':main()
