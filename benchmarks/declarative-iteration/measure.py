#!/usr/bin/env python3
"""Reproduce fixed workloads, real CLI round trips and offline prompt/edit counts."""
from __future__ import annotations
import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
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
import declarative
import ai_context as ac

def load(name,path):
    s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
ctxb=load('previous_context_measure',ROOT/'benchmarks/ai-context/measure.py')
std=ctxb.std
cross=ctxb.cross
from programs import S,Source
PARENT='b6e6c476693d01bc426d512c794bddbe90af5a53'
FRONTEND='396dbf69788956422d32c6f7ad25b21262615e4c6120588ef810c88fa776abb1'
CHANGES={
'search':{},
'signal':{'rolling':"""@4:rolling(v:I,cap:i,width:i)I{
 clean:=normalize(v,cap);out:=I(l(clean));total:=0;
 for j in l(clean){
  total+=clean[j];?j>=width{total-=clean[j-width];}
  out[j]=total/num.min.i(j+1,width);
 }f(clean);^out;
}"""},
'air':{'mean':"""@1(v:I)i{?l(v)==0{^0;}sum:i=fold acc=0,j in l(v):acc+reading(v[j]);^sum/l(v);}""",
'largest':"""@1(v:I)i=fold best=0,j in 1,l(v):num.max.i(best,rise(v[j],v[j-1]))"""}}
ORIGINAL=dict(std.REWRITES)
REWRITE={case:tuple(Source(f.path,tuple((r,CHANGES[case][r]+'\n' if r in CHANGES[case] else t) for r,t in f.regions)) for f in files)
         for case,files in ORIGINAL.items()}

def code(spec):
    return '\n'.join(cross.file_text(f) for f in spec if f.path.endswith('.nr'))

def packets(case,spec):
    # Existing public driver plus independently calculated array results.
    # Only substitute authored files, then restore the prior fixture mapping.
    prev=std.REWRITES
    try:
        std.REWRITES={**prev,case:spec}
        p,e=ctxb.case_packets(case)
        p={k:p[k] for k in ('whole_model','focused_model','whole_full','focused_full')}
        p['application']=code(spec)
        p['application_and_manifests']='\n'.join(cross.file_text(f) for f in spec)
        return p,e
    finally:std.REWRITES=prev

def tally(e,p):return {k:len(e.encode_ordinary(v)) for k,v in p.items()}

# All programs compute the same bounded, integer sensor-calibration pipeline.
# Prefix sum is NOT used; each output and total is checked independently.
# Use registers/iterators/list comprehension idiomatic to each language.
LIBS={
'loop':(""":names
@1:calibrate(v:I,gain:i,bias:i)I{
 out:=I(l(v));j:=0;~j<l(v){out[j]=v[j]*gain+bias;j+=1;}^out;
}""",
"""@2:weighted(v:I,w:I)i{j:=0;total:=0;~j<l(v){total+=v[j]*w[j];j+=1;}^total;}"""),
'new':(""":names
@1:calibrate(v:I,gain:i,bias:i)I=map j in l(v):v[j]*gain+bias""",
"""@2:weighted(v:I,w:I)i=fold total=0,j in l(v):total+v[j]*w[j]"""),
'Python':("""def calibrate(v, gain, bias):
    return [x * gain + bias for x in v]""","""def weighted(v, w):
    return sum(x * y for x, y in zip(v, w))"""),
'Rust':("""fn calibrate(v: &[i64], gain: i64, bias: i64) -> Vec<i64> {
    v.iter().map(|x| x * gain + bias).collect()
}""","""fn weighted(v: &[i64], w: &[i64]) -> i64 {
    v.iter().zip(w).map(|(x, y)| x * y).sum()
}"""),
'JavaScript':("""function calibrate(v, gain, bias) {
  return v.map(x => x * gain + bias);
}""","""function weighted(v, w) {
  return v.reduce((sum, x, j) => sum + x * w[j], 0);
}"""),
}
def fixture(name,edited=False):
    a,b=LIBS[name]
    if edited:
        before,after=('v[j]*gain+bias','(v[j]+bias)*gain') if name in ('loop','new') else ('x * gain + bias','(x + bias) * gain')
        assert a.count(before)==1
        a=a.replace(before,after)
    return a+'\n'+b+'\n',a.removeprefix(':names\n')

def datasets():
    rng=random.Random(60401);ds=[]
    for size in (0,1,2,9,16,31):
        v=[rng.randrange(-100,101) for _ in range(size)]
        w=[rng.randrange(-5,6) for _ in range(size)]
        for g,b in ((0,-3),(3,0),(-4,7),(2,5)):ds.append((v,w,g,b))
    return ds

def oracle(edited):
    values=[]
    for v,w,g,b in datasets():
        c=[(x+b)*g if edited else x*g+b for x in v]
        values.extend([len(c),*c,sum(x*y for x,y in zip(c,w)),*v])
    return values

def ndriver():
    # Hidden runner source is NOT part of the AI prompt in any language.
    blocks=[]
    for v,w,g,b in datasets():
        init=f'v:=I({len(v)});w:=I({len(w)});'+''.join(f'v[{i}]={a};w[{i}]={z};' for i,(a,z) in enumerate(zip(v,w)))
        calc=f'c:=calibrate(v,{g},{b});!l(c);'+''.join(f'!c[{i}];' for i in range(len(v)))+'!weighted(c,w);'+''.join(f'!v[{i}];' for i in range(len(v)))
        blocks.append('{'+init+calc+'f(c);f(w);f(v);}')
    return '@0()i{'+''.join(blocks)+'^0;}'

def run_other(name,src,d):
    if name=='Python':
        py=d/'driver.py';py.write_text(src+f'\nfor v,w,g,b in {datasets()!r}:\n    c=calibrate(v,g,b); print(len(c),*c,weighted(c,w),*v)\n');cmd=[sys.executable,py]
    elif name=='JavaScript':
        js=d/'driver.js';js.write_text(src+'\nfor(const [v,w,g,b] of '+json.dumps(datasets())+'){const c=calibrate(v,g,b); console.log(c.length,...c,weighted(c,w),...v); }');cmd=['node',js]
    else:
        rust=d/'driver.rs';exe=d/'rust';parts=[]
        for v,w,g,b in datasets():
            parts.append('{let v:&[i64]=&'+str(v)+';let w:&[i64]=&'+str(w)+';let c=calibrate(v,'+str(g)+','+str(b)+'); print!("{} ",c.len()); for x in &c {print!("{} ",x);} print!("{} ",weighted(&c,w)); for x in v {print!("{} ",x);} }')
        rust.write_text(src+'\nfn main(){'+''.join(parts)+'}');cross.command(d,'rustc',rust,'-O','-o',exe);cmd=[exe]
    return list(map(int,cross.command(d,*cmd).split()))

INSTRUCTION=('Edit calibrate so bias is added before gain is applied. Keep both function signatures and weighted unchanged. '
             'Return a complete replacement declaration only. Inputs are equal-length signed integer readings and weights; '
             'all inputs and intermediates fit exactly in 32 signed bits. Empty arrays are valid. Return a fresh array; do not mutate inputs.\n')

def independent(encoders):
    r={};receipt={}
    for name in LIBS:
        src,_=fixture(name);_,change=fixture(name,True)
        with tempfile.TemporaryDirectory() as t:
            d=Path(t);p=d/'calibration.nr'
            if name in ('loop','new'):
                p.write_text(src)
                ctx=ac.Context(nr,[p],'checked');targets=ctx.targets(['calibrate'])
                full=ctx.packet('whole',targets,'interface');focus=ctx.packet('focused',targets,'interface')
                # This independent task explicitly preserves weighted; include it in whole,
                # not in the focused target. Give all comparison languages the same scope.
                wh=full['model_text'];fo=focus['model_text']
                std.cli(d,'patch',p,'calibrate','--definition',change,'--ownership','checked',
                        '--expect-context',ctx.snapshot_sha,'--expect',full['targets'][0]['sha256'])
                if p.read_text()!=fixture(name,True)[0]:raise ValueError('replacement touched unrelated bytes')
            else:
                wh=src;fo=LIBS[name][0]+'\n'
            evidence=[]
            for edit in (False,True):
                source,_=fixture(name,edit);expected=oracle(edit)
                if name in ('loop','new'):
                    p.write_text(source+ndriver()+'\n');wire=d/'app.nb';exe=d/'app'
                    std.cli(d,'pack',p,'--ownership','checked','-o',wire)
                    images=[]
                    for path in (p,wire):
                        std.cli(d,'build',path,'--ownership','checked','-O2','-o',exe)
                        images.append(exe.read_bytes());outputs=list(map(int,cross.command(d,exe).split()))
                        if outputs!=expected:raise ValueError('source or packed oracle failed')
                    if images[0]!=images[1]:raise ValueError('source and packed images differ')
                else:outputs=run_other(name,source,d)
                if outputs!=expected:raise ValueError(name+' oracle')
                evidence.append({'outputs':len(outputs),'output_sha256':cross.sha(cross.json_text(outputs))})
            receipt[name]=evidence
            h=INSTRUCTION+'Language: '+('Niral' if name in ('loop','new') else name)+'\n'
            pks={'application':src,'whole_input':h+wh,'focused_input':h+fo,'edited_declaration_output':change,
                 'whole_plus_scripted_edit':h+wh+'\nReplacement:\n'+change,'focused_plus_scripted_edit':h+fo+'\nReplacement:\n'+change}
            pks['same_plain_whole']=h+src
            pks['same_plain_focused']=h+LIBS[name][0]+'\n'
            r[name]={e.name:tally(e,pks) for e in encoders}
    return {'task':INSTRUCTION,'dataset_seed':60401,'cases':len(datasets()),'counts':r,'oracles':receipt,
            'scope':'Each hidden driver executed before/after; CLI guarded patch for Niral. Other languages assume known syntax; no language-specific card. Scripted full declaration size is NOT measured model output.'}

def main():
    import tiktoken
    parser=argparse.ArgumentParser();parser.add_argument('--baseline',type=Path);parser.add_argument('--output',type=Path,required=True);a=parser.parse_args()
    enc=[tiktoken.get_encoding(k) for k in ('o200k_base','cl100k_base')]
    previous=json.loads((ROOT/'benchmarks/ai-context/verification.json').read_bytes())
    out={'parent':PARENT,'tokenizer_version':importlib.metadata.version('tiktoken'),'scope':'Deterministic source, context and oracle measurements only; no model calls, tokens per independently successful model edit, or new runtime-speed claim.',
         'fixed':{},'totals':{},'independent':independent(enc)}
    classifier=load('niral_declarative_classifier',HERE/'classifier.py')
    out['classifier']=classifier.verify(enc,nr,ac,std,cross)
    for case in ORIGINAL:
        prior,e0=packets(case,ORIGINAL[case]);now,e1=packets(case,REWRITE[case])
        historical=previous['cases'][case]
        for k in ('whole_model','focused_model'):
            if cross.sha(prior[k])!=historical['packet_sha256'][k]:raise ValueError('changed historical packet: '+k)
        for k in ('oracle','capped_reference_edit'):
            if k in e0 and (e0[k]['output_sha256'],e0[k]['scalar_outputs'])!=(e1[k]['output_sha256'],e1[k]['scalar_outputs']):raise ValueError('changed oracle')
        row={}
        for e in enc:
            rows={'before':tally(e,prior),'after':tally(e,now)}
            # All seven original idiomatic comparison rows use one common envelope.
            # Don't compare those numbers directly to richer Niral model/context packets.
            rows['comparable_plain']={lang:len(e.encode_ordinary(ctxb.plain_packet(cross.CASES[case],lang))) for lang in cross.LANGUAGES}
            # Same header/snapshot envelope and same region selection for the new Niral sources.
            modelcase={**cross.CASES[case],'programs':{'Niral':REWRITE[case]}}
            rows['comparable_plain']['new_Niral']=len(e.encode_ordinary(ctxb.plain_packet(modelcase,'Niral')))
            row[e.name]=rows
        out['fixed'][case]={'counts':row,'before_image_oracle':e0['oracle'],'oracle':e1['oracle'],
                            'focused_ids':e1['focused_application_ids'],'source_packed_relocation':e1['roundtrip']}
        if case=='air':out['fixed'][case]['capped_oracle']=e1['capped_reference_edit']
    for e in enc:
        rows=[r['counts'][e.name] for r in out['fixed'].values()]
        out['totals'][e.name]={group:{k:sum(r[group][k] for r in rows) for k in rows[0][group]} for group in rows[0]}
    if a.baseline:
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'controls.json';runpy.run_path(str(ROOT/'benchmarks/checked-ownership/verify.py'))['verify'](a.baseline,p,PARENT,FRONTEND)
            out['controls']=json.loads(p.read_bytes())
    a.output.write_text(json.dumps(out,indent=2)+'\n')
    print(json.dumps({'fixed':out['totals'],'independent':out['independent']['counts']},indent=2))

if __name__=='__main__':main()
