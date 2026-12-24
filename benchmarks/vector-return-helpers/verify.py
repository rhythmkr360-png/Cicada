#!/usr/bin/env python3
"""Verify exact vector-return helper output and compare existing record code."""
import argparse,hashlib,json,os,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
BASELINE='07de1350cc5617516778fe378d64102d3b3c24de'
CPP_FLAGS=['-O3','-std=c++17','-march=x86-64','-fno-fast-math','-ffp-contract=off']
ROOM_HASH='0d8ee8959a90218447b444f4054398211a5adadd7a62944106f1992ec6a31d87'

def run(*args,cwd=None): return subprocess.check_output(list(map(str,args)),cwd=cwd,timeout=120)
def sha(b):return hashlib.sha256(b).hexdigest()
def compile_(repo,src,out,opt='3',other=()):
    run(sys.executable,repo/'cicada.py','build',src,'--ownership','checked','-O'+opt,'-o',out,*other,cwd=repo)
def cpp(src,out):run('g++',*CPP_FLAGS,src,'-o',out)
def expanded_pixels(src,out):
    text=src.read_text();anchor='total+=r*65536+g*256+b;}}!total;^0;}'
    assert text.count(anchor)==1;out.write_text(text.replace(anchor,'total+=r*65536+g*256+b;!r,g,b;}}^0;}'))

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--cpus',type=int,nargs='+',default=[]);p.add_argument('--runs',type=int,default=24);p.add_argument('--tokens',action='store_true');a=p.parse_args();base=a.baseline.resolve()
    if (base/'.git').exists():assert run('git','-C',base,'rev-parse','HEAD').decode().strip()==BASELINE
    assert a.runs>0 and all(x in os.sched_getaffinity(0) for x in a.cpus)
    report={'baseline':BASELINE,'compiler_sha256':{n:sha((ROOT/n).read_bytes()) for n in ['niral.py','named_vectors.py','typed_x64.py','fixed_buffer_regions.py']},'cpp_flags':CPP_FLAGS,'cpp_version':run('g++','--version').decode().splitlines()[0],'workloads':{}}
    scenarios={'room':(ROOT/'benchmarks/extra-fp-registers/room-explicit.cicada',HERE/'room.cicada',ROOT/'benchmarks/reflective-room/room.cpp'), 'advance':(HERE/'advance-record.cicada',HERE/'advance-vector.cicada',HERE/'advance.cpp')}
    with tempfile.TemporaryDirectory() as d:
        tmp=Path(d)
        for name,(record,vector,reference) in scenarios.items():
            bins={n:tmp/(name+'-'+n) for n in ('parent_record','current_record','vector_return','cpp')}
            compile_(base,record,bins['parent_record']);compile_(ROOT,record,bins['current_record']);compile_(ROOT,vector,bins['vector_return']);cpp(reference,bins['cpp'])
            values={n:run(b) for n,b in bins.items()};assert len(set(values.values()))==1,(name,values)
            want=values['cpp'];row={'source_sha256':{'record':sha(record.read_bytes()),'vector':sha(vector.read_bytes()),'cpp':sha(reference.read_bytes())},'binary_sha256':{n:sha(b.read_bytes()) for n,b in bins.items()},'exact_output':want.decode().splitlines(),'output_sha256':sha(want)}
            # Source/packed parity for the new syntax, plus O0 and generated C.
            packed=tmp/(name+'.nb');run(sys.executable,ROOT/'cicada.py','pack',vector,'--ownership','checked','-o',packed,cwd=ROOT)
            packed_bin=tmp/(name+'-packed');compile_(ROOT,packed,packed_bin);assert packed_bin.read_bytes()==bins['vector_return'].read_bytes()
            for label,opt,other in [('O0','0',()),('C','3',('--backend','c'))]:
                exe=tmp/(name+'-'+label);compile_(ROOT,vector,exe,opt,other);assert run(exe)==want,(name,label)
            row['packed_and_reference_paths_exact']=True
            if name=='room':
                rsrc=tmp/'record-pixels.cicada';vsrc=tmp/'vector-pixels.cicada';expanded_pixels(record,rsrc);expanded_pixels(vector,vsrc)
                rp=tmp/'record-pixels';vp=tmp/'vector-pixels';compile_(ROOT,rsrc,rp);compile_(ROOT,vsrc,vp)
                data=run(bins['cpp'],'--pixels');assert data==run(rp)==run(vp);rgb=bytes(map(int,data.split()));assert len(rgb)==64000*3 and sha(rgb)==ROOM_HASH
                row['pixels']=64000;row['rgb_sha256']=sha(rgb)
            if a.tokens:
                import tiktoken
                row['source_tokens']={e:{n:len(tiktoken.get_encoding(e).encode(s.read_text())) for n,s in [('record',record),('vector',vector),('cpp',reference)]} for e in ('o200k_base','cl100k_base')}
            row['timings']=[]
            for cpu in a.cpus:
                rng=random.Random(cpu+438);samples={n:[] for n in bins}
                for i in range(a.runs+3):
                    order=list(bins);rng.shuffle(order)
                    for n in order:
                        start=time.perf_counter_ns();out=run('taskset','-c',cpu,bins[n]);elapsed=(time.perf_counter_ns()-start)/1e6;assert out==want,(name,n)
                        if i>=3:samples[n].append(elapsed)
                row['timings'].append({'cpu':cpu,'rounds':a.runs,'median_ms':{n:statistics.median(v) for n,v in samples.items()},'samples_ms':samples})
            report['workloads'][name]=row
    a.output.write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
    for name,row in report['workloads'].items(): print(name,row.get('pixels',''),row['exact_output'],[t['median_ms'] for t in row['timings']])
if __name__=='__main__':main()
