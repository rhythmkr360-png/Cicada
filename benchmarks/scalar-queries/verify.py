#!/usr/bin/env python3
"""Source-token and correctness checks; no timing or AI inference. Linux x86-64."""
import argparse
import hashlib
import importlib.metadata
import json
import re
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path
import tiktoken

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
CLI=ROOT/'cicada.py'
ENC=[tiktoken.get_encoding(n) for n in ('o200k_base','cl100k_base')]
WANT=runpy.run_path(str(ROOT/'benchmarks/ordered-reductions/oracle.py'))['output']
sha=lambda raw:hashlib.sha256(raw).hexdigest()
def counts(src):return {e.name:len(e.encode_ordinary(src)) for e in ENC}
def run(*args):return subprocess.check_output([str(a) for a in args],timeout=120)
def build(directory,source,expected,opts):
    p=directory/'case.cicada';p.write_text(source)
    wire=directory/'case.nb';exe=directory/'case.bin';own=('--ownership','checked')
    run(sys.executable,CLI,'pack',p,*own,'-o',wire)
    result={'wire':sha(wire.read_bytes()),'output':sha(expected),'values':len(expected.splitlines()),'native':{}}
    for opt in opts:
        blobs=[]
        for src in (p,wire):
            run(sys.executable,CLI,'build',src,*own,'-O'+opt,'-o',exe)
            if run(exe)!=expected:raise ValueError('oracle mismatch: '+str(src))
            blobs.append(exe.read_bytes())
        if blobs[0]!=blobs[1]:raise ValueError('native source/packed differ')
        result['native']['-O'+opt]=sha(blobs[0])
    return result

# Matched helper interfaces, loops stop on exactly the same values.
OLD=""":names
@1:warm(v:I)i{n:=0;for j in l(v){?v[j]>=6{n+=1;}}^n;}
@2:alert(v:I)b{for j in l(v){?v[j]>8{^T;}}^F;}
@3:noFrost(v:I)b{for j in l(v){?v[j]<0{^F;}}^T;}
@4:display(x:i)i{lo:=max of x,0;^min of lo,8;}
"""
NEW=""":names
@1:warm(v:I)i=count j in l(v):v[j]>=6
@2:alert(v:I)b=any j in l(v):v[j]>8
@3:noFrost(v:I)b=all j in l(v):v[j]>=0
@4:display(x:i)i=clamp of x,0,8
"""
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--output',type=Path)
    args=ap.parse_args()
    meter=(ROOT/'benchmarks/rolling-windows/meter.nr').read_text()
    compact,n=re.subn(r'\b(argmin|argmax)(?=\s+[a-zA-Z_]\w*\s+in\b)',
                        lambda m:{'argmin':'bottom','argmax':'top'}[m[0]],meter)
    if n!=2:raise ValueError('pinned meter source changed')
    out={'method':'Raw authored source counts only, not billed AI usage. Same meter algorithms, all fields. New independent 4-helper comparison excludes the unchanged driver; not a speed benchmark.',
         'tokenizer':importlib.metadata.version('tiktoken'),
         'meter':{'old':counts(meter),'canonical':counts(compact),'old_sha256':sha(meter.encode()),'canonical_sha256':sha(compact.encode()),'cases':{}},
         'readings':{'explicit':counts(OLD),'queries':counts(NEW)}}
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        for threshold in (750,700):
            want=WANT(threshold);images=[build(d,src.replace('750',str(threshold)),want,'023s') for src in (meter,compact)]
            if images[0]!=images[1]:raise ValueError('alias substitution changed artifacts')
            out['meter']['cases'][str(threshold)]=images[0]
        samples=[[],[-4,6,10,6],[0],[5,6,7,8,9],[-1]*11,[8]*12,[9]*5]
        samples += [[((i*i+7*j+3*i*j)%31)-12 for i in range(j%19)] for j in range(40)]
        body='@0()i{\n';answers=[]
        for v in samples:
            body+='{using v:=I('+str(len(v))+');'+''.join(f'v[{i}]={x};' for i,x in enumerate(v))+'!warm(v),alert(v),noFrost(v);for j in l(v){!display(v[j]);}}\n'
            answers += [str(sum(x>=6 for x in v)),str(any(x>8 for x in v)).lower(),str(all(x>=0 for x in v)).lower(),*[str(min(max(x,0),8)) for x in v]]
        body+='^0;}\n';expected=('\n'.join(answers)+'\n').encode()
        out['readings'].update({'inputs':len(samples),'explicit_artifacts':build(d,OLD+body,expected,'023s'),'queries_artifacts':build(d,NEW+body,expected,'023s')})
    data=json.dumps(out,indent=2)+'\n'
    if args.output:args.output.write_text(data)
    else:print(data,end='')
if __name__=='__main__':main()

