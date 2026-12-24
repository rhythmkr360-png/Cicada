#!/usr/bin/env python3
"""Direct chain lowering: exact meter/photo outputs, old packed compatibility and timing."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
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
OLD_DIR=ROOT/'benchmarks/rolling-windows'
PARENT='877bc46b894c70482522b55bb096d7defeec6650'
ORACLE=runpy.run_path(str(ROOT/'benchmarks/ordered-reductions/oracle.py'))['output']
ENC=[tiktoken.get_encoding(k) for k in ('o200k_base','cl100k_base')]
PHOTO_CHAIN=""":names
@0()i{
 argc:=x10();?argc!=2&&argc!=3{^2;}
 name:=x11(1);pixels:=x5(name);x4(name);
 size:=x1(pixels);?size%4!=0{^2;}
 j:=0;total:=0;
 ~j<size{
  r:=x2(pixels,j);g:=x2(pixels,j+1);b1:=x2(pixels,j+2);
  lum:=(77*r+150*g+29*b1+128)/256;score:=0;
  ?24<=lum<72||200<=lum<240{score+=1;}
  ?12<=g<=r<=220{score+=2;}
  ?230>r>g>24{score+=4;}
  level:=d(lum)/256.0;
  ?0.125<=level<0.75{score+=8;}
  ?!(96<=b1<192)&&0.25<=level<0.875{score+=16;}
  x3(pixels,j,score);total+=score;j+=4;
 }
 ?argc==3{target:=x11(2);x6(target,pixels);x4(target);}
 x4(pixels);!total;^0;
}
"""
PHOTO_EXPLICIT=PHOTO_CHAIN.replace('24<=lum<72||200<=lum<240','(24<=lum&&lum<72)||(200<=lum&&lum<240)').replace(
 '12<=g<=r<=220','12<=g&&g<=r&&r<=220').replace('230>r>g>24','230>r&&r>g&&g>24').replace(
 '0.125<=level<0.75','0.125<=level&&level<0.75').replace('!(96<=b1<192)&&0.25<=level<0.875','!(96<=b1&&b1<192)&&(0.25<=level&&level<0.875)')
# Effectful fallback: no syntax/AST or native change expected.
FALLBACK=""":names
@1:mark(x:i)i{!x;^x;}
@0()i{
 x:=2;using a:=I(2);a[0]=1;
 ?mark(0)<mark(x)<mark(4){!10;}
 ?0<=a[0]<2{!11;}
 ?0<=x+1<9{!12;}
 ^0;
}
"""

def sha(raw):return hashlib.sha256(raw.encode() if isinstance(raw,str) else raw).hexdigest()
def execute(args,expected=None):
    q=subprocess.run(list(map(str,args)),capture_output=True,timeout=120)
    if q.returncode or expected is not None and q.stdout!=expected:
        raise ValueError((args,q.returncode,q.stderr[-800:],q.stdout[:200]))
    return q.stdout
def cli(root,*args):return execute([sys.executable,root/'cicada.py',*args])
def tokens(s):return {e.name:len(e.encode_ordinary(s)) for e in ENC}
def parts(src):
    labels=(':names\n','@1:sample','@2:tariff','@7:demand','@8:trends','@10:shift','limit:=750;')
    offsets=[src.index(k) for k in labels]+[len(src)]
    return [src[a:b] for a,b in zip(offsets,offsets[1:])]
def meter_sources():
    base=(OLD_DIR/'meter-baseline.nr').read_text();compact=(OLD_DIR/'meter.nr').read_text()
    oldparts,newparts=parts(base),parts(compact)
    chain=''.join(newparts[j] if j in (1,2) else oldparts[j] for j in range(len(oldparts)))
    canonical=re.sub(r'\b(argmin|argmax)(?=\s+[A-Za-z_]\w*\s+in\b)',lambda m:{'argmin':'bottom','argmax':'top'}[m[0]],compact)
    return {'ordinary':base,'chains_only':chain,'compact_legacy':compact,'compact':canonical}

def photo_input(jpeg,d):
    img=Image.open(jpeg).convert('RGBA');data=img.tobytes()
    p=d/'pixels.rgba';p.write_bytes(data);want=bytearray(data);total=0
    for j in range(0,len(data),4):
        r,g,b=data[j:j+3];lum=(77*r+150*g+29*b+128)//256;level=lum/256.
        score=(int(24<=lum<72 or 200<=lum<240)+2*int(12<=g<=r<=220)+
               4*int(230>r>g>24)+8*int(.125<=level<.75)+16*int(not 96<=b<192 and .25<=level<.875))
        want[j]=score;total+=score
    return p,bytes(want),f'{total}\n'.encode(),{'pixels':img.width*img.height,'width':img.width,'height':img.height,
        'jpeg_sha256':sha(jpeg.read_bytes()),'decoded_rgba_sha256':sha(data),'oracle_rgba_sha256':sha(want)}

def verify_variant(parent,d,name,src,own,want,args=(),pixels=None):
    # All source/packed combinations, all four build levels, plus old packed
    # input through the new compiler. No compatibility conversion.
    p=d/'case.cicada';p.write_text(src);flags=('--ownership',own)
    oldwire=d/'parent.nb';newwire=d/'work.nb'
    cli(parent,'pack',p,*flags,'-o',oldwire);cli(ROOT,'pack',p,*flags,'-o',newwire)
    out={'packed':{'parent':sha(oldwire.read_bytes()),'work':sha(newwire.read_bytes())},'images':{},
         'stdout_sha256':sha(want),'stdout_values':len(want.splitlines())}
    for opt in ('0','2','3','s'):
        images={}
        for key,compiler,source in (('parent_source',parent,p),('parent_packed',parent,oldwire),
                                    ('work_source',ROOT,p),('work_packed',ROOT,newwire),
                                    ('work_legacy_packed',ROOT,oldwire)):
            exe=d/'app';cli(compiler,'build',source,*flags,'-O'+opt,'-o',exe)
            images[key]=sha(exe.read_bytes())
            argv=[exe,*args]
            if pixels is not None:
                output=d/'output.rgba';argv.append(output)
            execute(argv,want)
            if pixels is not None:
                if output.read_bytes()!=pixels:raise ValueError((name,opt,key,'pixel mismatch'))
                output.unlink()
        if images['parent_source']!=images['parent_packed'] or images['work_source']!=images['work_packed']:
            raise ValueError((name,opt,'source/packed mismatch'))
        if images['work_legacy_packed']!=images['parent_packed']:raise ValueError((name,opt,'legacy packed native changed'))
        out['images']['-O'+opt]=images
    return out

def verification(parent,jpeg):
    out={'parent':PARENT,'method':'Same unchanged source across parent/work, plus ordinary equivalents. All four optimization modes, source/current packed exact native equality, legacy packed accepted by work and its native bytes unchanged. Meter both thresholds; real NASA Blue Marble RGBA pixel exposure mask independently computed in Python. Public tokenizer raw source counts. No AI calls; no timing in verification step.',
         'parent_frontend_sha256':sha((parent/'niral.py').read_bytes()),'prior_meter_receipt_sha256':sha((OLD_DIR/'ablation.json').read_bytes()),
         'meter':{},'photo':{}}
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        for key,src in meter_sources().items():
            row={'source_sha256':sha(src),'tokens':tokens(src),'thresholds':{}}
            for threshold in (750,700):
                edited=src.replace('limit:=750;','limit:='+str(threshold)+';')
                row['thresholds'][str(threshold)]=verify_variant(parent,d,key,edited,'checked',ORACLE(threshold))
            out['meter'][key]=row;print('meter',key,'verified',flush=True)
        for threshold in ('750','700'):
            a=out['meter']['compact_legacy']['thresholds'][threshold];b=out['meter']['compact']['thresholds'][threshold]
            if a!=b:raise ValueError('alias change unexpectedly changes compiled meter')
        p,want,stdout,photo=photo_input(jpeg,d);out['photo']['fixture']=photo
        for key,src in (('ordinary',PHOTO_EXPLICIT),('chain',PHOTO_CHAIN)):
            out['photo'][key]={'source':src,'tokens':tokens(src),'evidence':verify_variant(parent,d,key,src,'manual',stdout,(p,),want)}
            print('photo',key,'verified',flush=True)
        a=out['photo']['ordinary']['evidence'];b=out['photo']['chain']['evidence']
        if a['packed']['work']!=b['packed']['work'] or any(a['images'][opt]['work_source']!=b['images'][opt]['work_source'] for opt in a['images']):
            raise ValueError('direct chain did not match exactly grouped ordinary code')
        out['fallback']=verify_variant(parent,d,'fallback',FALLBACK,'checked',b'0\n2\n4\n10\n11\n12\n')
        for x in (out['meter']['ordinary']['thresholds']['750'],out['meter']['ordinary']['thresholds']['700'],a,out['fallback']):
            if x['packed']['parent']!=x['packed']['work']:raise ValueError('unchanged syntax/fallback pack changed')
            if any(v['parent_source']!=v['work_source'] for v in x['images'].values()):raise ValueError('unchanged native changed')
    return out

def measure(parent,jpeg,cpus,rounds):
    allowed=os.sched_getaffinity(0)
    if not set(cpus)<=allowed or rounds<30 or rounds%10:raise ValueError('permitted CPUs, rounds >=30 divisible by 10')
    out={'method':'Fresh pinned native -O3 process wall nanoseconds incl startup/input/allocation/compute/output; balanced rotation + reversal, warmup, verified every stdout. Full per-pixel exact output verified separately; photo timing omits optional output file (checksum only). Same workloads, no language/provider comparison or compilation time.',
         'rounds':rounds,'cpus':cpus,'workloads':{}}
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);p,want,photo_stdout,_=photo_input(jpeg,d)
        meter=meter_sources();cmds={}
        def setup(label,root,src,owner,args=()):
            f=d/(label+'.cicada');f.write_text(src);exe=d/label
            cli(root,'build',f,'--ownership',owner,'-O3','-o',exe)
            cmds[label]=[exe,*args]
        setup('ordinary',ROOT,meter['ordinary'],'checked')
        setup('chain_parent',parent,meter['chains_only'],'checked')
        setup('chain_work',ROOT,meter['chains_only'],'checked')
        setup('compact_parent',parent,meter['compact'],'checked')
        setup('compact_work',ROOT,meter['compact'],'checked')
        work=[('meter',list(cmds),ORACLE(750))]
        setup('photo_ordinary',ROOT,PHOTO_EXPLICIT,'manual',(p,))
        setup('photo_parent',parent,PHOTO_CHAIN,'manual',(p,))
        setup('photo_work',ROOT,PHOTO_CHAIN,'manual',(p,))
        work.append(('photo',['photo_ordinary','photo_parent','photo_work'],photo_stdout))
        try:
            for name,keys,expected in work:
                data={}
                for cpu in cpus:
                    os.sched_setaffinity(0,{cpu})
                    sample={k:[] for k in keys}
                    def once(k):
                        start=time.perf_counter_ns();q=subprocess.run(list(map(str,cmds[k])),capture_output=True);end=time.perf_counter_ns()
                        if q.returncode or q.stdout!=expected:raise ValueError((k,q.returncode,q.stderr))
                        return end-start
                    for k in keys:once(k);once(k)
                    for j in range(rounds):
                        order=keys[j%len(keys):]+keys[:j%len(keys)]
                        if (j//len(keys))%2:order.reverse()
                        for k in order:sample[k].append(once(k))
                    summary={}
                    for k,values in sample.items():
                        ms=[x/1e6 for x in values];q=statistics.quantiles(ms,n=4,method='inclusive')
                        base=sample[keys[0]]
                        summary[k]={'median_ms':statistics.median(ms),'q1_ms':q[0],'q3_ms':q[2],
                            'paired_ordinary_over_variant':statistics.median(a/b for a,b in zip(base,values)),
                            'faster_than_ordinary_pairs':sum(b<a for a,b in zip(base,values))}
                    pairs=(('chain_parent','chain_work'),('compact_parent','compact_work')) if name=='meter' else (('photo_parent','photo_work'),)
                    speedups={a+'->'+b:{'paired_speedup':statistics.median(x/y for x,y in zip(sample[a],sample[b])),
                                        'faster_pairs':sum(y<x for x,y in zip(sample[a],sample[b]))} for a,b in pairs}
                    data[str(cpu)]={'samples_ns':sample,'summary':summary,'parent_work':speedups}
                    print(name,cpu,{k:v['median_ms'] for k,v in summary.items()},speedups,flush=True)
                out['workloads'][name]=data
        finally:os.sched_setaffinity(0,allowed)
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline',required=True,type=Path);p.add_argument('--photo',required=True,type=Path);p.add_argument('--output',required=True,type=Path)
    p.add_argument('--timing-only',action='store_true');p.add_argument('--cpus',nargs='+',type=int,default=[5,8]);p.add_argument('--rounds',type=int,default=60);a=p.parse_args()
    parent=a.baseline.resolve();jpeg=a.photo.resolve()
    if a.timing_only:
        out=json.loads(a.output.read_text());out['timing']=measure(parent,jpeg,a.cpus,a.rounds)
    else:out=verification(parent,jpeg)
    a.output.write_text(json.dumps(out,indent=2)+'\n')
if __name__=='__main__':main()

