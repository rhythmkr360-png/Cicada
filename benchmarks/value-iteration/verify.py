#!/usr/bin/env python3
"""Array value iteration: exact meter, independent image analysis and literal context."""
from __future__ import annotations
import argparse
import hashlib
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

import tiktoken
from PIL import Image
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
B=ROOT/'benchmarks'
sys.path.insert(0,str(ROOT))
import niral as nr
ref=runpy.run_path(str(B/'scalar-queries/verify.py'))
build=ref['build'];sha=ref['sha'];run=ref['run'];ENC=ref['ENC']
meter_oracle=runpy.run_path(str(B/'ordered-reductions/oracle.py'))['output']
PARENT='7efe0f2fb8e3bb42ac05686674bb5ce6ac91c50c'
METER_TASK='Change the meter demand threshold from 750 to 700. Leave all other behavior and report fields unchanged.'
REPORT_TASK='Raise the shadow exposure boundary from 64 to 72. Leave the highlight boundary, luminance statistics and exposure mask unchanged except for the category boundary.'
ENDING='\nReturn JSON [old,new] for one exact unique-fragment replacement.\n'
DISCOVERY='Select one target from this catalog; return only its identifier.\n'
OLD_REPORT=""":names
@1:report(v:I)I{
 low:=64;high:=192;
 dark,mid,bright,usable,total,squared:=0;
 mask:=I(l(v));
 for j in l(v){
  flag:=2;
  ?v[j]<low{flag=1;dark+=1;}:{?v[j]>=high{flag=3;bright+=1;}:{mid+=1;}}
  ?0<v[j]<255:usable+=1;
  total+=v[j];squared+=v[j]*v[j];
  mask[j]=flag;
 }
 !dark,mid,bright,usable,total,squared;
 ^mask;
}
"""
CACHED_REPORT=OLD_REPORT.replace('v[j]','x').replace('for j in l(v){','for j in l(v){\n  x:=v[j];')
VALUE_REPORT=CACHED_REPORT.replace('for j in l(v){\n  x:=v[j];','for j,x of v{')
PHOTO_DRIVER="""@0(){
 argc:=x10();?argc!=2&&argc!=3:^2;
 input:=x11(1);raw:=x5(input);x4(input);
 n:=x1(raw);data:I=map j in n:x2(raw,j);x4(raw);
 mask:=report(data);
 ?argc==3{
  bytes:=x0(n);for j in n:x3(bytes,j,mask[j]);
  dest:=x11(2);x6(dest,bytes);x4(dest);x4(bytes);
 }
 f(mask);f(data);^0;
}
"""
def previous_meter():
    return json.loads((B/'compact-body/verification.json').read_text())['meter']['combined']['source']
def minified(src):
    # Formatting-only control, identical lexer token sequence.
    vals=[t.val for t in nr.Parser(src).ts[:-1]]
    out=':names\n'+vals[0]
    for a,b in zip(vals,vals[1:]):
        got=[m.group() for m in nr.NAME_TOKEN.finditer(a+b)]
        out+=('' if got==[a,b] else ' ')+b
    assert [t.val for t in nr.Parser(out).ts[:-1]]==vals
    return out
def value_meter(s):
    return s.replace('sum j in l(totals):totals[j]','sum of totals').replace(
        'sum j in l(data):data[j]*tariff(j)','sum j,reading of data:reading*tariff(j)').replace(
        'bottom j in base,base+24:readings[j]','bottom of readings[base:base+24]').replace(
        'top j in base+64,base+84:readings[j]','top of readings[base+64:base+84]').replace(
        'sum j in day*96,day*96+96:data[j]','sum of data[day*96:day*96+96]')
def cached_trends(s,new=False):
    return s.replace('for j in l(totals){','for j,total of totals{' if new else 'for j in l(totals){\n  total:=totals[j];').replace(
        '?totals[j]>totals[peak]','?total>totals[peak]').replace('change:=totals[j]-totals[j-1]','change:=total-totals[j-1]').replace(
        'i(j%7>=5)*totals[j]','i(j%7>=5)*total')
def meter_sources():
    base=previous_meter();new=cached_trends(value_meter(base),True)
    return {'previous':base,'reducers':value_meter(base),'cached':cached_trends(base),'values':new,
            'previous_minified':minified(base),'values_minified':minified(new)}

def payload(parent,p,target,task,pair):
    src=p.read_text();header='Language: Cicada\nTask: '+task+'\n';reply=json.dumps(pair,separators=(',',':'))
    flags=['ai-context',p,'--ownership','checked','--json','--model-payload']
    views={};packets={}
    for mode,targeted in (('whole',True),('focused',True),('slice',True),('literal',True),('cold_whole',False),('catalog',False)):
        args=flags+['--mode','whole' if mode=='cold_whole' else 'slice-catalog' if mode=='catalog' else mode]+(['--target',target] if targeted else [])
        q=json.loads(run(sys.executable,ROOT/'cicada.py',*args));packets[mode]=q;views[mode]=q['model_text']
        if parent:
            before=json.loads(run(sys.executable,parent/'cicada.py',*args))
            if before['model_text']!=views[mode]:raise ValueError(('parent packet changed',mode))
    q=packets['literal']
    assert q['literal_only'] and q['targets']==packets['slice']['targets'] and q['snapshot_sha256']==packets['slice']['snapshot_sha256']
    full=json.loads(run(sys.executable,ROOT/'cicada.py',*flags,'--mode','whole','--target',target,'--guide','full'))['model_text']
    if parent:
        orig=json.loads(run(sys.executable,parent/'cicada.py',*flags,'--mode','whole','--target',target,'--guide','full'))
        assert orig['model_text']==full
    run(sys.executable,ROOT/'cicada.py','patch',p,target,'--ownership','checked','--literal-only',
        '--expect-context',q['snapshot_sha256'],'--expect',q['targets'][0]['sha256'],'--replace',reply)
    assert p.read_text()==src.replace(*pair)
    row={}
    host={'file':p.name,'target':target,'also':[],'ownership':'checked','expect_context':q['snapshot_sha256'],'expect':q['targets'][0]['sha256']}
    for enc in ENC:
        n=lambda x:len(enc.encode_ordinary(x))
        def cost(prompt,answer):return {'input':n(prompt),'output':n(answer),'total':n(prompt)+n(answer),'prompt_sha256':sha(prompt.encode())}
        rec={'source':n(src),'parent_model_payload_equal':bool(parent),'host_selector_tokens':n(json.dumps(host,separators=(',',':')))}
        for mode in ('whole','focused','slice','literal'):
            rec[mode]=cost(header+views[mode]+ENDING,reply)
        rec['full_whole']=cost(header+full+ENDING,reply)
        rec['cold_whole']=cost(header+views['cold_whole']+'Find the target; return JSON [target,[old,new]] (one exact token-aligned body replacement).\n',
                               json.dumps([target,pair],separators=(',',':')))
        rec['discovery']=cost(header+views['catalog']+DISCOVERY,target)
        rec['warm_best']=min(rec[x]['total'] for x in ('whole','focused','slice','literal'))
        rec['cold_best']=min(rec['cold_whole']['total'],rec['discovery']['total']+rec['warm_best'])
        rec['cold_catalog_then_literal']=rec['discovery']['total']+rec['literal']['total']
        row[enc.name]=rec
    return row

def verify_meter(parent):
    table={}
    for name,src in meter_sources().items():
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);p=d/'meter.cicada';p.write_text(src)
            old=parent if name in ('previous','cached','previous_minified') else None
            metric=payload(old,p,'0',METER_TASK,['limit:=750','limit:=700'])
            row={'source_sha256':sha(src.encode()),'source':src,'counts':metric,'evidence':{}}
            for threshold in (750,700):
                changed=src.replace('limit:=750','limit:='+str(threshold));want=meter_oracle(threshold)
                result=build(d,changed,want,'023s')
                if old:
                    source=d/'case.cicada';source.write_text(changed);wire=d/'old.nb';exe=d/'old.bin'
                    run(sys.executable,old/'cicada.py','pack',source,'--ownership','checked','-o',wire)
                    assert sha(wire.read_bytes())==result['wire']
                    for opt in '023s':
                        for compiler in (old,ROOT):
                            run(sys.executable,compiler/'cicada.py','build',wire,'--ownership','checked','-O'+opt,'-o',exe)
                            assert sha(exe.read_bytes())==result['native']['-O'+opt] and run(exe)==want
                if name in ('reducers','previous_minified'):assert result==table['previous']['evidence'][str(threshold)],'identity/leading projection or whitespace changed meter'
                if name=='values':assert result==table['cached']['evidence'][str(threshold)],'of loop not identical to explicit cached meter'
                if name=='values_minified':assert result==table['values']['evidence'][str(threshold)],'formatting changed new AST/native'
                row['evidence'][str(threshold)]=result
            table[name]=row
            print('meter',name,'verified',flush=True)
    return table

def oracle(values,cut):
    mask=[1 if x<cut else 3 if x>=192 else 2 for x in values]
    summary=[mask.count(1),mask.count(2),mask.count(3),sum(0<x<255 for x in values),sum(values),sum(x*x for x in values)]
    return mask,summary
def samples():
    fixed=[[],[0],[63,64,71,72,191,192,254,255],[255,0,255],[64]*8,[0]*16,[192]*4]
    rng=random.Random(241226)
    return fixed+[[rng.randrange(256) for _ in range(n)] for n in range(1,44)]
def checked_driver(vectors):
    body='@0(){\n'
    for v in vectors:
        body+='{using a:=I('+str(len(v))+');'+''.join(f'a[{j}]={x};' for j,x in enumerate(v))+'using m:=report(a);for j in l(a){!m[j],a[j];}}\n'
    return body+'^0;}\n'
def report_want(data,cut):
    out=[]
    for v in data:
        mask,summary=oracle(v,cut);out.extend(summary);out.extend(q for pair in zip(mask,v) for q in pair)
    return ''.join(f'{q}\n' for q in out).encode()
def fixture(jpeg,d):
    image=Image.open(jpeg).convert('RGB')
    values=bytes((77*r+150*g+29*b+128)//256 for r,g,b in image.getdata())
    p=d/'luma.bin';p.write_bytes(values)
    return p,values,{'width':image.width,'height':image.height,'pixels':len(values),
        'jpeg_sha256':sha(jpeg.read_bytes()),'input_luma_sha256':sha(values)}

def verify_photo(parent,jpeg):
    table={'versions':{},'checked_vectors':len(samples()),'task':REPORT_TASK}
    data=samples()
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);photo,values,meta=fixture(jpeg,d);table['fixture']=meta
        for name,src in (('repeated',OLD_REPORT),('cached',CACHED_REPORT),('values',VALUE_REPORT)):
            p=d/'report.cicada';p.write_text(src)
            old=parent if name!='values' else None
            metrics=payload(old,p,'report',REPORT_TASK,['low:=64','low:=72'])
            row={'source':src,'counts':metrics,'checked':{},'photo':{}}
            for cut in (64,72):
                edited=src.replace('low:=64','low:='+str(cut))
                result=build(d,edited+checked_driver(data),report_want(data,cut),'023s')
                row['checked'][str(cut)]=result
                if name=='values' and result!=table['versions']['cached']['checked'][str(cut)]:
                    raise ValueError('checked report not identical to explicit cached loop')
                mask,summary=oracle(values,cut);want=''.join(f'{x}\n' for x in summary).encode();pixels=bytes(mask)
                source=d/'full.cicada';source.write_text(edited+PHOTO_DRIVER)
                wire=d/'app.nb';run(sys.executable,ROOT/'cicada.py','pack',source,'--ownership','manual','-o',wire)
                if old:
                    prev=d/'old.nb';run(sys.executable,old/'cicada.py','pack',source,'--ownership','manual','-o',prev)
                    assert prev.read_bytes()==wire.read_bytes()
                evidence={'packed_sha256':sha(wire.read_bytes()),'pixels':len(pixels),'mask_sha256':sha(pixels),'summary_sha256':sha(want),'native':{}}
                for opt in '023s':
                    hashes=[]
                    for compiler,f in [(ROOT,source),(ROOT,wire)]+([(old,wire)] if old else []):
                        exe=d/'image';out=d/'mask.bin'
                        run(sys.executable,compiler/'cicada.py','build',f,'--ownership','manual','-O'+opt,'-o',exe)
                        got=run(exe,photo,out)
                        if got!=want or out.read_bytes()!=pixels:raise ValueError((name,opt,cut,'pixel oracle mismatch'))
                        out.unlink();hashes.append(sha(exe.read_bytes()))
                    if len(set(hashes))!=1:raise ValueError('photo source/packed/legacy mismatch')
                    evidence['native']['-O'+opt]=hashes[0]
                row['photo'][str(cut)]=evidence
                if name=='values' and evidence!=table['versions']['cached']['photo'][str(cut)]:raise ValueError('new photo not byte identical to cached indexed old source')
            row['input_element_read_sites']=input_read_sites(src)
            table['versions'][name]=row;print('report/photo',name,'verified',flush=True)
    return table

def input_read_sites(src):
    from aggregate_types import walk
    f=nr.Parser(src).program()[0]
    return sum(x.op=='element' and x.a[0].op=='var' and x.a[0].a[0]==0 for x in walk(f.body))

def timing(jpeg,cpus,rounds):
    allowed=os.sched_getaffinity(0)
    if not set(cpus)<=allowed or rounds<30 or rounds%6:raise ValueError('permitted CPUs; rounds >=30 divisible by 6')
    out={'method':'Fresh native -O3 full process (startup/input/generation/allocation/compute/output), CPU pinned, balanced rotation and reversal after warmup. Full image export omitted during timing, same independent full summary verified on every timed execution; full per-pixel byte output checked separately. New value loops and cached handwritten code compile to identical images, repeated indexed form is baseline that does not cache the read. No cross-language runtime claim.',
         'rounds':rounds,'workloads':{}}
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);photo,values,_=fixture(jpeg,d)
        _,summary=oracle(values,64);photo_want=''.join(f'{q}\n' for q in summary).encode()
        meter=meter_sources();cmd={}
        for name,src in (('meter_previous',meter['previous']),('meter_cached',meter['cached']),('meter_values',meter['values']),
                         ('photo_repeated',OLD_REPORT+PHOTO_DRIVER),('photo_cached',CACHED_REPORT+PHOTO_DRIVER),('photo_values',VALUE_REPORT+PHOTO_DRIVER)):
            p=d/(name+'.cicada');p.write_text(src);exe=d/name;pic=name.startswith('photo')
            run(sys.executable,ROOT/'cicada.py','build',p,'--ownership','manual' if pic else 'checked','-O3','-o',exe)
            cmd[name]=[exe,photo] if pic else [exe]
        for key,want in [('meter',meter_oracle(750)),('photo',photo_want)]:
            keys=[k for k in cmd if k.startswith(key)];rows={}
            try:
                for cpu in cpus:
                    os.sched_setaffinity(0,{cpu});samples_={k:[] for k in keys}
                    def once(k):
                        start=time.perf_counter_ns();q=subprocess.run(list(map(str,cmd[k])),capture_output=True);end=time.perf_counter_ns()
                        if q.returncode or q.stdout!=want:raise ValueError('timed exact stdout differs')
                        return end-start
                    for k in keys:once(k);once(k)
                    for j in range(rounds):
                        order=keys[j%3:]+keys[:j%3]
                        if (j//3)%2:order.reverse()
                        for k in order:samples_[k].append(once(k))
                    stats={}
                    for k,ts in samples_.items():
                        ms=[x/1e6 for x in ts];q=statistics.quantiles(ms,n=4,method='inclusive')
                        stats[k]={'median_ms':statistics.median(ms),'q1_ms':q[0],'q3_ms':q[2],
                            'paired_base_over_variant':statistics.median(a/b for a,b in zip(samples_[keys[0]],ts)),
                            'faster_than_base_pairs':sum(b<a for a,b in zip(samples_[keys[0]],ts))}
                    rows[str(cpu)]={'samples_ns':samples_,'summary':stats};print(key,cpu,stats,flush=True)
            finally:os.sched_setaffinity(0,allowed)
            out['workloads'][key]=rows
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline',type=Path);p.add_argument('--photo',type=Path,required=True);p.add_argument('--output',required=True,type=Path)
    p.add_argument('--timing-only',action='store_true');p.add_argument('--cpus',nargs='+',type=int,default=[5,8]);p.add_argument('--rounds',type=int,default=60);a=p.parse_args()
    if a.timing_only:
        out=json.loads(a.output.read_text());out['timing']=timing(a.photo.resolve(),a.cpus,a.rounds)
        for row in out['photo']['versions'].values():row['input_element_read_sites']=input_read_sites(row['source'])
    else:
        if not a.baseline:raise ValueError('use pinned parent checkout')
        out={'parent':PARENT,'method':'Same full meter output and independent exposure report with actual snapshot-bound literal-only CLI patch. Exact compact warm and cold (including charged catalog) model payloads, full known-target prompt, raw token counts; no model inference/billing. Source/packed and unchanged legacy native bytes checked. Independent 50-vector checked fixtures and full Blue Marble per-pixel mask. Whitespace-only controls retain lexer tokens.',
             'meter':verify_meter(a.baseline.resolve()),'photo':verify_photo(a.baseline.resolve(),a.photo.resolve())}
    a.output.write_text(json.dumps(out,indent=2)+'\n')
if __name__=='__main__':main()

