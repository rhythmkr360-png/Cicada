#!/usr/bin/env python3
"""Independent script comparisons; real native/packed and Python execution.

Only source wrapper removal is measured here. No GC or implicit ownership
change, no model calls. Local public tokenizers count exact source and
complete scripted edit input+output with grammar/ownership and host guards.
"""
from __future__ import annotations
import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
import niral as nr
import ai_context as ac

PARENT='cf65b6bd2273ff85f4d7586a4753c46db42e975d'
FRONTEND='61c5b845c37410aefc258e44d1cf80f2500fa816fe1f4435f14cede17d42d436'
INSTRUCTION='Return JSON [old,new]: one exact unique token-aligned source fragment, no prose.\n'
CASES={
 'counted_loop':{
    'task':'Print integers from 0 through 7 instead of 0 through 4, one per line.',
    'prefix':'','body':'for j in 5{!j;}','pair':('5','8'),
    'python':'for j in range(5):\n    print(j)','py_pair':('5','8'),
 },
 'sensor_summary':{
    'task':'Count and sum sensor readings at least 4 instead of strictly positive. Preserve the generated readings, order of the two output lines and no mutation of input. Inputs here are small signed integers.',
    'prefix':'','body':'readings:I=map j in 8:j*3-5;\ncount:=0;total:=0;\nfor j in l(readings){?readings[j]>0{count+=1;total+=readings[j];}}\n!count;!total;f(readings);',
    'pair':('readings[j]>0','readings[j]>=4'),
    'python':'readings=[j*3-5 for j in range(8)]\npositive=[x for x in readings if x>0]\nprint(len(positive))\nprint(sum(positive))',
    'py_pair':('x>0','x>=4'),
    'python_same_loop':'readings=[j*3-5 for j in range(8)]\ncount=total=0\nfor x in readings:\n    if x>0:\n        count+=1\n        total+=x\nprint(count)\nprint(total)',
 },
 'helper_and_fold':{
    'task':'Change adjustment multiplier from 2 to 3 while leaving the additive bias 7, loop count and total output unchanged in structure.',
    'prefix':':names\n@1:adjust(v:i)i=v*2+7\n','body':'total:i=fold s=0,j in 10:s+adjust(j);\n!total;',
    'pair':('v*2+7','v*3+7'),
    'python':'def adjust(v):\n    return v*2+7\nprint(sum(adjust(j) for j in range(10)))',
    'py_pair':('v*2+7','v*3+7'),
 },
}

def sha(b):return hashlib.sha256(b.encode() if isinstance(b,str) else b).hexdigest()
def canonical(obj):return json.dumps(obj,ensure_ascii=True,separators=(',',':'),sort_keys=True)
def cmd(*argv,cwd=None,code=0,timeout=45):
    r=subprocess.run(list(map(str,argv)),cwd=cwd,capture_output=True,timeout=timeout)
    if r.returncode!=code:raise ValueError((argv,r.returncode,r.stdout,r.stderr))
    return r.stdout.decode()
def cli(folder,*args):return cmd(sys.executable,ROOT/'niral.py',*args,cwd=folder)

def oracle(key,edited):
    if key=='counted_loop':values=list(range(8 if edited else 5))
    elif key=='sensor_summary':
        values=[3*j-5 for j in range(8)];keep=[x for x in values if x>=4] if edited else [x for x in values if x>0]
        values=[len(keep),sum(keep)]
    else:values=[sum(j*(3 if edited else 2)+7 for j in range(10))]
    return ''.join(f'{x}\n' for x in values)

def explicit(c):
    prefix=c['prefix'] or ':names\n'
    return prefix+'@0()i{'+c['body']+'^0;}'

def target_for(key,implicit):
    return 'adjust' if key=='helper_and_fold' else '0'

def measure(encoders):
    rows={}
    for key,c in CASES.items():
        row={};rows[key]=row
        sources={'Niral_script':c['prefix']+c['body'],'Niral_explicit':explicit(c),'Python':c['python']}
        if 'python_same_loop' in c:sources['Python_same_loop']=c['python_same_loop']
        with tempfile.TemporaryDirectory() as t:
            d=Path(t);native={}
            for lang,src in sources.items():
                niral=lang.startswith('Niral');pair=c['pair'] if niral else c['py_pair']
                if src.count(pair[0])!=1:raise ValueError('ambiguous known reference edit')
                changed=src.replace(*pair);reply=canonical(list(pair))
                counts={};evidence={}
                file='main.nr' if niral else 'main.py';path=d/file;path.write_text(src+'\n')
                h='Language: '+('Niral' if niral else 'Python')+'\nTask: '+c['task']+'\n'
                if niral:
                    ctx=ac.Context(nr,[path],'checked');target=target_for(key,lang=='Niral_script')
                    ids=ctx.targets([target]);q=ctx.packet('whole',ids,'interface')
                    views={'whole':q['model_text'],'focused':ctx.packet('focused',ids,'interface')['model_text'],
                           'slice':ctx.packet('slice',ids,'interface')['model_text']}
                    host={'file':file,'id':target,'ownership':'checked','expect_context':ctx.snapshot_sha,
                          'expect':q['targets'][0]['sha256']}
                    cli(d,'patch',path,target,'--ownership','checked','--expect-context',host['expect_context'],
                        '--expect',host['expect'],'--replace',reply)
                    if path.read_text()!=changed+'\n':raise ValueError('script guardian modified other bytes')
                else:
                    views={k:'file '+file+'\n'+src+'\n' for k in ('whole','focused','slice')}
                    host={'file':file,'target':'script','expect_context':sha(canonical({file:sha(path.read_bytes())})),
                          'expect':sha(path.read_bytes())}
                    raw=path.read_text()
                    if sha(raw)!=host['expect'] or raw.count(pair[0])!=1:raise ValueError('Python guard')
                    path.write_text(raw.replace(*pair))
                    if path.read_text()!=changed+'\n':raise ValueError('Python fragment changed outside bytes')
                for e in encoders:
                    count=lambda v:len(e.encode_ordinary(v))
                    counts[e.name]={'source_exact':count(src),'source_file':count(src+'\n'),'replacement_output':count(reply),
                                    'host_selector':count(canonical(host)),'contexts':{}}
                    for kind,v in views.items():
                        a,b=count(h+v+INSTRUCTION),count(reply)
                        counts[e.name]['contexts'][kind]={'input':a,'output':b,'total':a+b}
                for edit,source in ((False,src),(True,changed)):
                    path.write_text(source+'\n');want=oracle(key,edit)
                    mark='edited' if edit else 'baseline'
                    if niral:
                        nb=d/'script.nb';dst=d/'script';cli(d,'pack',path,'--ownership','checked','-o',nb)
                        images={}
                        for opt in ('0','2','3','s'):
                            imgs=[]
                            for input in (path,nb):
                                cli(d,'build',input,'--ownership','checked','-O'+opt,'-o',dst)
                                output=cmd(dst,cwd=d)
                                if output!=want:raise ValueError((key,lang,mark,'native output'))
                                imgs.append(dst.read_bytes())
                            if imgs[0]!=imgs[1]:raise ValueError('source vs packed image')
                            images['-O'+opt]=sha(imgs[0])
                        result={'stdout':want.splitlines(),'packed_sha256':sha(nb.read_bytes()),'images':images}
                        evidence[mark]=result
                        if lang=='Niral_script':native[mark]=result
                        elif result!=native[mark]:raise ValueError('implicit wrapper changes AST/native artifacts')
                    else:
                        got=cmd(sys.executable,path,cwd=d)
                        if got!=want:raise ValueError((key,lang,mark,'Python output'))
                        evidence[mark]={'stdout':got.splitlines()}
                row[lang]={'source':src,'source_sha256':sha(src),'patch':reply,'counts':counts,'oracle':evidence}
                print(key,lang,'verified',flush=True)
    return rows

def randomized_practical():
    # Additional lengths/coefficients including empty and all-negative
    # inputs; independently calculate both count+sum results.
    import random
    rng=random.Random(641)
    spec=[(0,3,-5),(1,0,0),(8,3,-5),(16,-2,3)]
    spec.extend((rng.randrange(0,40),rng.randrange(-7,8),rng.randrange(-10,11)) for _ in range(8))
    rows=[]
    with tempfile.TemporaryDirectory() as t:
        d=Path(t);p=d/'sensor.nr';py=d/'sensor.py'
        for n,scale,bias in spec:
            for threshold in (0,4):
                pred='>0' if threshold==0 else '>=4'
                s=f'readings:I=map j in {n}:j*({scale})+({bias});count:=0;total:=0;for j in l(readings){{?readings[j]{pred}{{count+=1;total+=readings[j];}}}}!count;!total;f(readings);'
                pp=f'readings=[j*({scale})+({bias}) for j in range({n})]\npositive=[x for x in readings if x{pred}]\nprint(len(positive))\nprint(sum(positive))\n'
                values=[j*scale+bias for j in range(n)]
                keep=[x for x in values if x>0] if threshold==0 else [x for x in values if x>=4]
                want=f'{len(keep)}\n{sum(keep)}\n'
                p.write_text(s+'\n');py.write_text(pp)
                got=cli(d,'run',p,'--ownership','checked');other=cmd(sys.executable,py,cwd=d)
                if got!=want or other!=want:raise ValueError('independent sensor case')
                rows.append([n,scale,bias,threshold,len(keep),sum(keep)])
    return {'seed':641,'cases':len(rows),'scalar_outputs_per_language':2*len(rows),'values_sha256':sha(canonical(rows))}

def main():
    import tiktoken
    p=argparse.ArgumentParser();p.add_argument('--output',required=True,type=Path);p.add_argument('--baseline',type=Path);args=p.parse_args()
    enc=[tiktoken.get_encoding(n) for n in ('o200k_base','cl100k_base')]
    out={'parent':PARENT,'tokenizer':importlib.metadata.version('tiktoken'),
         'scope':'Exact source text as shown (separate trailing-newline file count), complete model-facing context and authored successful fragment output, host guards separate. No model calls. Python uses familiar builtins/comprehensions or same loop; Niral retains typed ownership and lexical syntax.',
         'cases':measure(enc),'independent_practical':randomized_practical(),'totals':{}}
    for e in enc:
        out['totals'][e.name]={}
        for lang in ('Niral_script','Niral_explicit','Python'):
            r=[v[lang]['counts'][e.name] for v in out['cases'].values()]
            out['totals'][e.name][lang]={'source_exact':sum(v['source_exact'] for v in r),
                   'source_file':sum(v['source_file'] for v in r),
                   'whole_model_total':sum(v['contexts']['whole']['total'] for v in r),
                   'host_selector':sum(v['host_selector'] for v in r)}
    if args.baseline:
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/'controls.json';runpy.run_path(str(ROOT/'benchmarks/checked-ownership/verify.py'))['verify'](args.baseline,path,PARENT,FRONTEND)
            out['controls']=json.loads(path.read_bytes())
    args.output.write_text(json.dumps(out,indent=2)+'\n')
    print(json.dumps(out['totals'],indent=2))

if __name__=='__main__':main()
