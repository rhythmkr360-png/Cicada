#!/usr/bin/env python3
"""Reproduce matched language source/token packets and independent output checks.

No model calls, remote data, or timing claim. Only bundled trusted fixtures
are compiled. Artifacts/driver code are generated in temp directories.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
from programs import CASES, LANGUAGES, shared_niral_descriptors

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
NIRAL_CARD="Niral: @ID(types)ret defines a function; $0,$1 are argument/local slots; := declares, ^ returns, ? branches, ~ loops, l(A) length, f(A) explicit release; i/d/b scalar, I/D/B array, @<i:ID,d:ID>(at...) uses one scalar/array template. Calls use concrete numeric IDs; project IDs are local to module files."
COMMON="Review the named target task against the contract. Preserve the public signatures and unrelated behavior. Source regions are labeled by identical semantic roles for each language. The same independent oracle checks the library baseline and any supplied reference variant."

def sha(data):
    if isinstance(data,str):data=data.encode('utf8')
    return hashlib.sha256(data).hexdigest()

def json_text(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True)

def file_text(file):
    return '\n'.join(text for _,text in file.regions)

def packets(key,lang,case,files=None):
    files=case['programs'][lang] if files is None else files
    selected=set(case['target_roles'])|{'context'}
    def attached(f,focused=False):
        return {'path':f.path,'regions':[{'role':r,'text':t} for r,t in f.regions if not focused or r in selected]}
    header={'language':lang,'task':case['task'],'contract':case['contract'],'instructions':COMMON}
    full={**header,'files':[attached(f) for f in files]}
    focused={**header,'files':[attached(f,True) for f in files]}
    # Identical offline region oracle for all languages. Index is a separate
    # charged discovery packet, not a claim that a model identified the target.
    index=[{'path':f.path,'regions':[role for role,_ in f.regions if role!='context']} for f in files]
    cold={**focused,'catalog':index}
    with_card={**focused,'language_card':NIRAL_CARD} if lang=='Niral' else focused
    whole_card={**full,'language_card':NIRAL_CARD} if lang=='Niral' else full
    sources='\n'.join(file_text(f) for f in files)
    return {'source':sources,'whole':json_text(full),'targeted':json_text(focused),
            'targeted_plus_catalog':json_text(cold),'targeted_with_niral_card':json_text(with_card),
            'whole_with_niral_card':json_text(whole_card)}

def search_cases():
    rng=random.Random(612)
    result=[]
    for kind in ('i','d'):
        for values in ([],[0],[-3,-3,0,7,7],[-7,-6,-4,1,5,9],
                       *[sorted(rng.randint(-8,8) for _ in range(n)) for n in (2,7,11,17,31,45)]):
            f=lambda v: v if kind=='i' else v/4
            a=list(map(f,values))
            for key in map(f,(-10,-7,-3,-1,0,1,5,7,10)):
                lo=sum(v<key for v in a);hi=sum(v<=key for v in a)
                first=next((i for i,v in enumerate(a) if v==key),-1)
                result.append((kind,a,key,[lo,hi,first,int(first!=-1),hi-lo]))
    return result

def signals():
    rng=random.Random(147)
    result=[]
    arrays=[[],[-1],[8],[-8,10,7,-4,99,0],[-10000,10000],*[list(rng.randint(-50,90) for _ in range(n)) for n in (3,8,12,19,31)]]
    for a in arrays:
        for cap,width in ((0,1),(7,2),(30,4),(10000,40)):
            norm=[sorted((0,v,cap))[1] for v in a]
            roll=[]
            for i in range(len(norm)):
                window=norm[max(0,i-width+1):i+1]
                roll.append(sum(window)//len(window))
            result.append((a,cap,width,[len(norm),*norm,*roll,sum(roll),sum(v>0 for v in norm)]))
    return result

def airs(cap=None):
    rng=random.Random(944)
    def norm(v):return max(0,v) if cap is None else max(0,min(cap,v))
    arrays=[[],[0],[-4],[13],[-5,4],[2,9,9,3,6],[12,19,15,26],[-10000,10000,0],
            *[[rng.randint(-150,150) for _ in range(n)] for n in (3,5,8,12,17,31,40,50)]]
    result=[]
    for a in arrays:
        cleaned=[norm(v) for v in a]
        mean=sum(cleaned)//len(a) if a else 0
        biggest=max([0]+[norm(y-x) for x,y in zip(a,a[1:])])
        result.append((a,[mean,biggest,len(a)],mean))
    return result

def literal(value,lang,kind='i'):
    if kind=='d':return repr(float(value))
    return str(value)

def arr(a,lang,kind='i'):
    nums=', '.join(literal(v,lang,kind) for v in a)
    if lang in ('Python','JavaScript'):return '['+nums+']'
    if lang=='Rust':return '['+nums+']'
    if lang=='C++':return 'std::vector<'+('int64_t' if kind=='i' else 'double')+'>{'+nums+'}'
    if lang=='Go':return '[]'+('int64' if kind=='i' else 'float64')+'{'+nums+'}'
    return '{'+(nums or '0')+'}'

def nr_alloc(values,kind='i',slot=0):
    return f'${slot}:={kind.upper()}({len(values)});'+''.join(f'${slot}[{j}]={literal(v,"Niral",kind)};' for j,v in enumerate(values))

def build_niral(folder,case):
    def driver(filename,body):
        path=folder/filename
        path.write_text(path.read_text()+'\n@0()i{'+body+'^0;}\n')
    def test(source):
        return compile_and_run(folder,'Niral',source)
    if case=='search':
        blocks=[]
        for kind,a,key,_ in search_cases():
            k=literal(key,'Niral',kind);suffix=1 if kind=='i' else 2
            blocks.append('{'+nr_alloc(a,kind)+f'!@{20+suffix}($0,{k},F);!@{20+suffix}($0,{k},T);!@{30+suffix}($0,{k});!i(@{50+suffix}($0,{k}));!@{40+suffix}($0,{k});f($0);'+'}')
        driver('search.nr',''.join(blocks));return test('search.nr')
    if case=='signal':
        blocks=[]
        for a,c,w,_ in signals():
            blocks.append('{'+nr_alloc(a)+f'$1:=@2($0,{c});$2:=@4($0,{c},{w});!l($1);$3:=0;~$3<l($1){{!$1[$3];$3=$3+1;}}$3=0;~$3<l($2){{!$2[$3];$3=$3+1;}}!@5($0,{c},{w});!@3($0,{c});f($2);f($1);f($0);'+'}')
        driver('signal.nr',''.join(blocks));return test('signal.nr')
    examples=airs()
    body=''.join('{'+nr_alloc(a)+'!@1($0);!@2($0);!@3($0);f($0);}' for a,_,_ in examples)
    driver('report.nr',body)
    driver('calibrate.nr',''.join('{'+nr_alloc(a)+'!@1($0);f($0);}' for a,_,_ in examples))
    return test('report.nproj')+test('calibrate.nproj')

def build_python(folder,case):
    if case=='search':
        text='from search import *\n'
        for kind,a,key,_ in search_cases():
            text+=f'a={a!r};k={key!r};print(bound(a,k),bound(a,k,True),first_equal(a,k),int(contains(a,k)),count_equal(a,k))\n'
    elif case=='signal':
        text='from smoothing import *\n'
        for a,c,w,_ in signals():text+=f'a={a!r};n=normalize(a,{c});r=rolling_mean(a,{c},{w});print(len(n),*n,*r,smoothed_total(a,{c},{w}),count_positive(a,{c}))\n'
    else:
        text='from report import *\nfrom calibrate import calibrate\n'
        text+=''.join(f'a={a!r};print(report_mean(a),report_rise(a),sample_count(a))\n' for a,_,_ in airs())
        text+=''.join(f'print(calibrate({a!r}))\n' for a,_,_ in airs())
    (folder/'main.py').write_text(text)
    return compile_and_run(folder,'Python','main.py')

def build_js(folder,case):
    if case=='search':
        text='import {bound,firstEqual,contains,countEqual} from "./search.mjs";\n'
        for kind,a,k,_ in search_cases():text+=f'{{const a={arr(a,"JavaScript",kind)},k={literal(k,"JavaScript",kind)};console.log(bound(a,k),bound(a,k,true),firstEqual(a,k),Number(contains(a,k)),countEqual(a,k));}}\n'
    elif case=='signal':
        text='import {normalize,rollingMean,smoothedTotal,countPositive} from "./signal.mjs";\n'
        for a,c,w,_ in signals():text+=f'{{const a={a!r},n=normalize(a,{c}),r=rollingMean(a,{c},{w});console.log(n.length,...n,...r,smoothedTotal(a,{c},{w}),countPositive(a,{c}));}}\n'
    else:
        text='import {reportMean,reportRise,sampleCount} from "./report.mjs";\nimport {calibrate} from "./calibrate.mjs";\n'
        text+=''.join(f'{{const a={a!r};console.log(reportMean(a),reportRise(a),sampleCount(a));}}\n' for a,_,_ in airs())
        text+=''.join(f'console.log(calibrate({a!r}));\n' for a,_,_ in airs())
    (folder/'main.mjs').write_text(text)
    return compile_and_run(folder,'JavaScript','main.mjs')

def build_rust(folder,case):
    if case=='search':
        text='mod search;use search::*;fn main(){\n'
        for kind,a,k,_ in search_cases():
            ty='i64' if kind=='i' else 'f64'
            text+=f'{{let a:[{ty};{len(a)}]={arr(a,"Rust",kind)};let k:{ty}={literal(k,"Rust",kind)};println!("{{}} {{}} {{}} {{}} {{}}",bound(&a,&k,false),bound(&a,&k,true),first_equal(&a,&k),contains(&a,&k) as u8,count_equal(&a,&k));}}\n'
    elif case=='signal':
        text='mod signal;use signal::*;fn main(){\n'
        for a,c,w,_ in signals():text+=f'{{let a={a!r};let n=normalize(&a,{c});let r=rolling_mean(&a,{c},{w});print!("{{}} ",n.len());for v in n.iter().chain(r.iter()){{print!("{{}} ",v);}}println!("{{}} {{}}",smoothed_total(&a,{c},{w}),count_positive(&a,{c}));}}\n'
    else:
        # lib.rs is genuine module declaration context, reusing its exact text.
        text=(folder/'lib.rs').read_text()+'use report::*;use calibrate::calibrate;fn main(){\n'
        text+=''.join(f'{{let a={a!r};println!("{{}} {{}} {{}}",report_mean(&a),report_rise(&a),sample_count(&a));}}\n' for a,_,_ in airs())
        text+=''.join(f'println!("{{}}",calibrate(&{a!r}));\n' for a,_,_ in airs())
    (folder/'main.rs').write_text(text+'}\n')
    return compile_and_run(folder,'Rust','main.rs')

def build_cpp(folder,case):
    inc={'search':'search.hpp','signal':'signal.hpp','air':'report.hpp'}
    text='#include <iostream>\n#include "'+inc[case]+'"\n'
    if case=='air':text+='#include "calibrate.hpp"\n'
    text+='int main(){\n'
    if case=='search':
        for kind,a,k,_ in search_cases():
            typ='int64_t' if kind=='i' else 'double'
            text+=f'{{auto a={arr(a,"C++",kind)};{typ} k={literal(k,"C++",kind)};std::cout<<bound(a,k,false)<<" "<<bound(a,k,true)<<" "<<first_equal(a,k)<<" "<<contains(a,k)<<" "<<count_equal(a,k)<<"\\n";}}\n'
    elif case=='signal':
        for a,c,w,_ in signals():text+=f'{{auto a={arr(a,"C++")};auto n=normalize(a,{c}),r=rolling_mean(a,{c},{w});std::cout<<n.size()<<" ";for(auto v:n)std::cout<<v<<" ";for(auto v:r)std::cout<<v<<" ";std::cout<<smoothed_total(a,{c},{w})<<" "<<count_positive(a,{c})<<"\\n";}}\n'
    else:
        text+=''.join(f'{{auto a={arr(a,"C++")};std::cout<<report_mean(a)<<" "<<report_rise(a)<<" "<<sample_count(a)<<"\\n";}}\n' for a,_,_ in airs())
        text+=''.join(f'{{auto a={arr(a,"C++")};std::cout<<calibrate(a)<<"\\n";}}\n' for a,_,_ in airs())
    (folder/'main.cpp').write_text(text+'}\n')
    return compile_and_run(folder,'C++','main.cpp')

def build_c(folder,case):
    inc={'search':'search.h','signal':'signal.h','air':'report.h'}
    text='#include <stdio.h>\n#include "'+inc[case]+'"\n'
    if case=='air':text+='#include "calibrate.h"\n'
    text+='int main(void){\n'
    def pp(args):
        return 'printf("'+(' '.join(['%lld']*len(args)))+'\\n",'+','.join('(long long)('+arg+')' for arg in args)+');'
    if case=='search':
        for kind,a,k,_ in search_cases():
            ty='int64_t' if kind=='i' else 'double';suffix='i64' if kind=='i' else 'f64';n=len(a)
            p=f'a,{n},k'
            text+=f'{{{ty} a[]={arr(a,"C",kind)},k={literal(k,"C",kind)};'+pp([f'bound_{suffix}({p},false)',f'bound_{suffix}({p},true)',f'first_{suffix}({p})',f'contains_{suffix}({p})',f'count_{suffix}({p})'])+'}\n'
    elif case=='signal':
        for a,c,w,_ in signals():
            n=len(a);p=f'a,{n},{c}'
            text+=f'{{int64_t a[]={arr(a,"C")};int64_t *v=normalize({p}),*r=rolling_mean({p},{w});printf("%d ",{n});for(size_t i=0;i<{n};++i)printf("%lld ",(long long)v[i]);for(size_t i=0;i<{n};++i)printf("%lld ",(long long)r[i]);'+pp([f'smoothed_total({p},{w})',f'count_positive({p})'])+'free(v);free(r);}\n'
    else:
        for a,_,_ in airs():
            n=len(a);text+=f'{{int64_t a[]={arr(a,"C")};'+pp([f'report_mean(a,{n})',f'report_rise(a,{n})',f'sample_count(a,{n})'])+'}\n'
        for a,_,_ in airs():
            n=len(a);text+=f'{{int64_t a[]={arr(a,"C")};'+pp([f'calibrate(a,{n})'])+'}\n'
    (folder/'main.c').write_text(text+'return 0;}\n')
    return compile_and_run(folder,'C','main.c')

def build_go(folder,case):
    text='package main\nimport "fmt"\nfunc main(){\n'
    if case=='search':
        for kind,a,k,_ in search_cases():
            ty='int64' if kind=='i' else 'float64'
            text+=f'{{a:={arr(a,"Go",kind)};k:={ty}({literal(k,"Go",kind)});b:=0;if contains(a,k){{b=1}};fmt.Println(bound(a,k,false),bound(a,k,true),firstEqual(a,k),b,countEqual(a,k))}}\n'
    elif case=='signal':
        for a,c,w,_ in signals():text+=f'{{a:={arr(a,"Go")};n:=normalize(a,{c});r:=rollingMean(a,{c},{w});fmt.Print(len(n)," ");for _,v:=range n{{fmt.Print(v," ")}};for _,v:=range r{{fmt.Print(v," ")}};fmt.Println(smoothedTotal(a,{c},{w}),countPositive(a,{c}))}}\n'
    else:
        text+=''.join(f'{{a:={arr(a,"Go")};fmt.Println(reportMean(a),reportRise(a),sampleCount(a))}}\n' for a,_,_ in airs())
        text+=''.join(f'fmt.Println(calibrate({arr(a,"Go")}))\n' for a,_,_ in airs())
    (folder/'main.go').write_text(text+'}\n')
    return compile_and_run(folder,'Go','main.go')

GO=os.environ.get('NIRAL_GO','go')
BUILDERS={'Niral':build_niral,'Python':build_python,'JavaScript':build_js,'Rust':build_rust,
          'C++':build_cpp,'C':build_c,'Go':build_go}

def command(folder,*argv, timeout=90):
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',GO111MODULE='off',GOTOOLCHAIN='local')
    p=subprocess.run(list(map(str,argv)),cwd=folder,capture_output=True,timeout=timeout,env=env)
    if p.returncode:
        raise RuntimeError(f'{argv[0]} failed ({p.returncode}): {p.stderr.decode(errors="replace")[-6000:]}')
    return p.stdout.decode('utf8')

def compile_and_run(folder,lang,source):
    exe=folder/'testapp'
    if lang=='Python':out=command(folder,sys.executable,source)
    elif lang=='JavaScript':out=command(folder,'node',source)
    else:
        if lang=='Niral':argv=[sys.executable,ROOT/'niral.py','build',source,'--ownership','checked','-O2','-o',exe]
        elif lang=='Rust':argv=['rustc','--edition=2021','-C','opt-level=2',source,'-o',exe]
        elif lang=='C++':argv=['g++','-std=c++17','-O2',source,'-o',exe]
        elif lang=='C':argv=['gcc','-std=c11','-O2',source,'-o',exe]
        else:argv=[GO,'build','-o',exe,*sorted(p.name for p in folder.glob('*.go'))]
        command(folder,*argv,timeout=180)
        out=command(folder,exe)
    return list(map(int,out.split()))

CAP_VARIANTS={
'Niral':'@1(i)i{?$0<0{^0;}?$0>10{^10;}^$0;}',
'Python':'def nonnegative(v):\n    return max(0, min(10, v))',
'JavaScript':'export const nonnegative = v => Math.max(0, Math.min(10, v));',
'Rust':'pub fn nonnegative(v: i64) -> i64 { v.clamp(0, 10) }',
'C++':'inline int64_t nonnegative(int64_t v) { return v < 0 ? 0 : v > 10 ? 10 : v; }',
'C':'static inline int64_t nonnegative(int64_t v) { return v < 0 ? 0 : v > 10 ? 10 : v; }',
'Go':'func nonnegative(v int64) int64 { return max(0, min(10, v)) }',
}

def expected(case,cap=None):
    if case=='search':return [v for *_,row in search_cases() for v in row]
    if case=='signal':return [v for *_,row in signals() for v in row]
    rows=airs(cap)
    return [v for _,row,_ in rows for v in row]+[m for _,_,m in rows]

def verify(case,lang,cap=None,files=None):
    with tempfile.TemporaryDirectory(prefix='niral-cross-lang-') as t:
        folder=Path(t)
        for f in (CASES[case]['programs'][lang] if files is None else files):
            text='\n'.join(CAP_VARIANTS[lang]+'\n' if cap is not None and r=='clamp' else s for r,s in f.regions)
            (folder/f.path).write_text(text)
        got=BUILDERS[lang](folder,case)
        want=expected(case,cap)
        if got!=want:
            first=next((i for i,(g,w) in enumerate(zip(got,want)) if g!=w),min(len(got),len(want)))
            raise ValueError(f'{lang} {case} cap={cap}: item {first}: got {got[first:first+4]}, expected {want[first:first+4]}; lengths {len(got)}/{len(want)}')
        return {'scalar_outputs':len(got),'output_sha256':sha(json_text(got))}

def versions(langs):
    cmds={'Python':[sys.executable,'--version'],'JavaScript':['node','--version'],'Rust':['rustc','--version'],
          'C++':['g++','--version'],'C':['gcc','--version'],'Go':[GO,'version'],
          'Niral':[sys.executable,ROOT/'niral.py','--version']}
    with tempfile.TemporaryDirectory() as t:
        return {l:command(t,*cmds[l]).splitlines()[0] for l in langs}

def measure(langs,encoders):
    result={'scope':'Identical independently checked library behaviors and matched idealized source packets. No LLM inference or usage, no runtime speed comparison.',
            'tools':versions(langs),
            'tokenizer':{'package':'tiktoken','version':importlib.metadata.version('tiktoken'),'encodings':[e.name for e in encoders]},
            'cases':{}}
    for key,case in CASES.items():
        record={'contract':case['contract'],'task':case['task'],'target_roles':case['target_roles'],'languages':{}}
        for lang in langs:
            verified=verify(key,lang)
            if key=='air':verified['capped_reference_edit']=verify(key,lang,10)
            p=packets(key,lang,case)
            record['languages'][lang]={'source_file_hashes':{f.path:sha(file_text(f)) for f in case['programs'][lang]},
                'verification':verified,'counts':{e.name:{name:len(e.encode_ordinary(text)) for name,text in p.items()} for e in encoders},
                'source_utf8_bytes':len(p['source'].encode()),'packet_sha256':{name:sha(text) for name,text in p.items()}}
            print(f'{key} {lang}: {verified["scalar_outputs"]} baseline outputs exact',file=sys.stderr,flush=True)
        result['cases'][key]=record
    if 'Niral' in langs:
        # Measure equivalent existing shared .nmod descriptors separately.
        files=shared_niral_descriptors()
        p=packets('air','Niral',CASES['air'],files)
        result['niral_shared_descriptor_variant']={
            'description':'Same Niral project bodies and imports; shared .nmod descriptors instead of repeated inline manifest metadata.',
            'source_file_hashes':{f.path:sha(file_text(f)) for f in files},
            'verification':{'baseline':verify('air','Niral',files=files),'capped_reference_edit':verify('air','Niral',10,files)},
            'counts':{e.name:{name:len(e.encode_ordinary(text)) for name,text in p.items()} for e in encoders},
            'source_utf8_bytes':len(p['source'].encode()),
            'packet_sha256':{name:sha(text) for name,text in p.items()}}
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path);p.add_argument('--languages',nargs='+',choices=LANGUAGES,default=list(LANGUAGES))
    a=p.parse_args()
    if len(set(a.languages))!=len(a.languages):p.error('duplicate language')
    try:import tiktoken
    except ImportError:p.error('install optional tiktoken==0.12.0')
    result=measure(a.languages,[tiktoken.get_encoding(n) for n in ('o200k_base','cl100k_base')])
    data=json.dumps(result,indent=2)+'\n'
    if a.output:a.output.write_text(data)
    print(data,end='')

if __name__=='__main__':main()
