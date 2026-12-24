#!/usr/bin/env python3
"""Prove unchanged-source native improvement on two independent integer workloads."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import statistics as st
import subprocess
import sys
import tempfile
import time

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
PARENT='1d41182ef43e9514e41f2065e139ffd238c0ea64'
PARENT_FRONTEND='7b470ab8142dd10db30c5a38fb0bcf7ded122bbe0bb71ea55946da9451c073f3'
LLMLANG_SHA='7e3801568b58adfa9c849f552e76ba83089b3b9d5c4a542518f8560832fb78e1'
RUST_SHA='f866fce8dfd4a607a48ed4c21882b0ddf7730f7e17b1ba14243ce391dd953a7c'
PHOTO_SHA='cd67492dc384a2516604b5b0e7432146424025832306b310336e123045900eba'
FORMER_AUDIT_SHA='568646d23977727c69d2a9ee9b819129d9ca36e0e42d1bab73c86e21785a0413'


def sha(data):return hashlib.sha256(data).hexdigest()
def run(*args):return subprocess.run(list(map(str,args)),capture_output=True,check=True,timeout=90).stdout
def cli(tree,*args):return run(sys.executable,tree/'cicada.py',*args)
def lineout(values):return ''.join(f'{v}\n' for v in values).encode()


def oracle(rounds):
    sums=[0]*5
    for r in range(rounds):
        values=[(j*17+(j*j)%97+r%101)%101 for j in range(1024)]
        runs=''.join('1' if v>=70 else '0' for v in values).split('0')
        fields=[sum(values),sum(v>=70 for v in values),values.index(max(values)),
                max(map(len,runs)),sum(abs(a-b) for a,b in zip(values,values[1:]))]
        sums=[a+b for a,b in zip(sums,fields)]
    return lineout(sums)


def evidence(parent,d,source,wanted,args=(),pixel=None):
    modes={};p=d/'p.nb';c=d/'c.nr';code=d/'program';other=d/'old'
    cli(parent,'pack',source,'-o',p);old_pack=p.read_bytes()
    cli(ROOT,'pack',source,'-o',p)
    assert p.read_bytes()==old_pack
    def verify(exe):
        if pixel:args[-1].unlink(missing_ok=True)
        assert run(exe,*args)==wanted
        if pixel:assert args[-1].read_bytes()==pixel
    for level in ('0','1','2','3','s'):
        flag='-O'+level
        cli(parent,'build',source,flag,'-o',other);verify(other)
        cli(ROOT,'build',source,flag,'--no-bounded-reciprocals','-o',code)
        assert code.read_bytes()==other.read_bytes();verify(code)
        cli(ROOT,'build',source,flag,'-o',code);verify(code)
        new=code.read_bytes()
        cli(ROOT,'build',p,flag,'-o',code);verify(code)
        assert code.read_bytes()==new
        if level not in ('2','3'):assert new==other.read_bytes()
        modes[flag]={'parent_sha256':sha(other.read_bytes()),'new_sha256':sha(new),
                     'parent_bytes':other.stat().st_size,'new_bytes':len(new)}
    cli(parent,'emit-c',source,'-o',c);ref=c.read_bytes()
    cli(ROOT,'emit-c',p,'-o',c);assert c.read_bytes()==ref
    cli(ROOT,'build',source,'-O3','--backend','c','-o',code);verify(code)
    return {'packed_sha256':sha(old_pack),'packed_bytes':len(old_pack),
            'generated_c_sha256':sha(ref),'levels':modes,
            'stdout':wanted.decode().splitlines(),'stdout_sha256':sha(wanted),
            'report':json.loads(cli(ROOT,'opt-report',source,'-O3'))}


def time_pair(paths,wanted,cpus,runs,args=(),pixels=None):
    rows=[];affinity=os.sched_getaffinity(0)
    try:
        for cpu in cpus:
            os.sched_setaffinity(0,{cpu});rng=random.Random(17171224+cpu);samples=[]
            for i in range(5+runs):
                order=list(paths);rng.shuffle(order);sample={}
                for name in order:
                    if pixels:args[-1].unlink(missing_ok=True)
                    t=time.perf_counter_ns();out=run(paths[name],*args);dt=time.perf_counter_ns()-t
                    assert out==wanted,(name,out,wanted)
                    if pixels:assert args[-1].read_bytes()==pixels
                    sample[name]=dt
                if i>=5:samples.append(sample)
            summary={k:{'median_ms':st.median(row[k] for row in samples)/1e6,
                        'paired_speedup_new':st.median(row[k]/row['new'] for row in samples),
                        'new_faster':sum(row['new']<row[k] for row in samples)} for k in paths}
            rows.append({'cpu':cpu,'runs':runs,'warmups':5,'summary':summary,'samples_ns':samples})
            print(cpu,summary,flush=True)
    finally:os.sched_setaffinity(0,affinity)
    return rows


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('parent','photo','rust','llmlang','output'):p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--cpus',type=int,nargs='+',default=[5,8]);p.add_argument('--runs',type=int,default=60);o=p.parse_args()
    assert sha((o.parent/'niral.py').read_bytes())==PARENT_FRONTEND
    assert sha(o.photo.read_bytes())==PHOTO_SHA
    assert sha(o.rust.read_bytes())==RUST_SHA
    assert sha(o.llmlang.read_bytes())==LLMLANG_SHA
    import PIL
    from PIL import Image
    import tiktoken
    source_paths={s:HERE/s for s in ('fixed-audit.cicada','repeated-audit.cicada','repeated-audit.rs','repeated-audit.llm','ordered-dither.cicada')}
    enc={s:tiktoken.get_encoding(s) for s in ('o200k_base','cl100k_base')}
    counts={k:{'sha256':sha(v.read_bytes()),'bytes':v.stat().st_size,
               'tokens':{n:len(e.encode(v.read_text())) for n,e in enc.items()}} for k,v in source_paths.items()}
    result={'parent':PARENT,'parent_frontend_sha256':PARENT_FRONTEND,'platform':platform.platform(),
            'processor':next((line.split(':',1)[1].strip() for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('model name')),None),
            'python':platform.python_version(),'pillow':PIL.__version__,'source':counts,
            'compilers':{'new':'direct source-unchanged Star Thought -O3','parent':PARENT+' -O3',
                         'rust':{'sha256':RUST_SHA,'source':'repeated-audit.rs','command':'rustc 1.100.1 -C opt-level=3 -C overflow-checks=off repeated-audit.rs -o rust-repeated (no target-cpu=native)'},
                         'llmlang':{'sha256':LLMLANG_SHA,'source':'repeated-audit.llm','release':'https://github.com/paulprogrammer/llmlang/releases/tag/v2.0.3',
                                    'commit':'edec65a82833c92502cbeeb0447303b7ddc7d378',
                                    'asset_sha256':'6d7b8fe95ddf6acfea508ff263b6c6ad006221825cb71447b0fb0ee592cee773',
                                    'build':'LLM_CC=clang release/llm-clang repeated-audit.llm -O3 -o repeated; LLVM 22.1.8 default<O3> x86-64-v3'}},
            'timing':'Interleaved seeded random order, same pinned logical CPU, full process startup/I/O included. Exact stdout and (dither) all output bytes validated per run.',
            'photo':{'jpeg_sha256':PHOTO_SHA}}
    with tempfile.TemporaryDirectory(prefix='cicada-reciprocal-') as tmp:
        d=Path(tmp);mask=d/'mask.raw';raw=d/'image.gray'
        image=Image.open(o.photo).convert('L');assert image.size==(1024,574)
        vals=image.tobytes();raw.write_bytes(vals)
        expected=bytes(255*(v>(((j//1024)%29*37+(j%1024)%37)*491%1073)*256//1073) for j,v in enumerate(vals))
        result['photo'].update({'dimensions':list(image.size),'grayscale_sha256':sha(vals),'mask_sha256':sha(expected),'pixels_exact':len(expected),'mask_sum':sum(expected)})
        for k,s,c in [('fixed','fixed-audit.cicada',1),('repeated','repeated-audit.cicada',256)]:
            result[k]=evidence(o.parent,d,source_paths[s],oracle(c))
        assert result['repeated']['levels']['-O3']['parent_sha256']==FORMER_AUDIT_SHA
        result['dither']=evidence(o.parent,d,source_paths['ordered-dither.cicada'],lineout([sum(expected)]),(raw,mask),expected)
        for key,src,expect,margs,px in [('repeated','repeated-audit.cicada',oracle(256),(),None),
                                        ('dither','ordered-dither.cicada',lineout([sum(expected)]),(raw,mask),expected)]:
            exes={k:d/k for k in ('parent','new')}
            cli(o.parent,'build',source_paths[src],'-O3','-o',exes['parent'])
            cli(ROOT,'build',source_paths[src],'-O3','-o',exes['new'])
            if key=='repeated':exes.update({'rust':o.rust,'llmlang':o.llmlang})
            result[key]['paired_timing']=time_pair(exes,expect,o.cpus,o.runs,margs,px)
    o.output.write_text(json.dumps(result,indent=2)+'\n')

if __name__=='__main__':main()
