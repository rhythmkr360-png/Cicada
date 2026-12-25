#!/usr/bin/env python3
"""Reproduce individual legacy room web and byte-layout padding ablations."""
import argparse,hashlib,json,os,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
PARENT='c446ab3ea08c65454204a29f3a703b6f32eca424'
def run(*args,env=None):return subprocess.check_output(list(map(str,args)),timeout=120,env=env)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--cpu',type=int,action='append',default=[])
    p.add_argument('--rounds',type=int,default=8);a=p.parse_args()
    assert run('git','-C',a.baseline,'rev-parse','HEAD').decode().strip()==PARENT
    result={'parent':PARENT,'method':'Exploratory legacy opt-in ablations, one selected two-instruction web at a time. The pad mode extends each replacement to its original length with architecturally inert multi-byte NOPs. All modes check the same six-view checksum. Two warmups then randomized paired measured rounds; timing is whole process/6. No dynamic hardware counter or unique causal attribution.','webs':[],'layout':[]}
    with tempfile.TemporaryDirectory() as td:
        d=Path(td);helper=d/'legacy.py'
        helper.write_text("""import sys,os,json,pathlib
root,mode,path,*rest=sys.argv[1:];sys.path.insert(0,root)
import machine_spills as m
original=m._patch
pads={0:b'',1:bytes.fromhex('90'),2:bytes.fromhex('6690'),3:bytes.fromhex('0f1f00'),4:bytes.fromhex('0f1f4000'),5:bytes.fromhex('0f1f440000'),6:bytes.fromhex('660f1f440000'),7:bytes.fromhex('0f1f8000000000'),8:bytes.fromhex('0f1f840000000000')}
def nops(n):
 assert n>=0
 return pads[8]*(n//8)+pads[n%8]
def patch(machine,changes):
 assert len(changes)==18, len(changes)
 items=list(changes.items())
 pathlib.Path(path).write_text(json.dumps([{'ix':i//2,'start':lo,'before':bytes(machine.buf[lo:hi]).hex(),'after':data.hex()} for i,((lo,hi),data) in enumerate(items)]))
 if mode=='all-pad':changes={(lo,hi):data+nops(hi-lo-len(data)) for (lo,hi),data in items}
 elif mode.startswith('web'):
  k=int(mode[3:]);changes=dict(items[2*k:2*k+2])
 original(machine,changes)
m._patch=patch
import niral
sys.argv=['cicada',*rest];niral.main()
""")
        src=ROOT/'benchmarks/unnormalized-lighting/room.cicada';ex={}
        run('gcc','-O3','-std=c17','-march=x86-64','-fno-fast-math','-ffp-contract=off',ROOT/'benchmarks/adaptive-light-cache/export.c','-lm','-o',d/'export')
        run(d/'export',d/'map')
        ex['off']=d/'off';run(sys.executable,a.baseline/'cicada.py','build',src,'--ownership','manual','-O3','-o',ex['off'])
        for mode in ('all','all-pad',*(f'web{i}' for i in range(9))):
            ex[mode]=d/mode
            run(sys.executable,helper,a.baseline,mode,d/'edits','build',src,'--ownership','manual','-O3','--machine-spill-allocation','-o',ex[mode])
        result['edits']=json.loads((d/'edits').read_text())
        expect=run(ex['off'],d/'map',0,6)
        result['checksum']=expect.decode().splitlines()
        result['sha256']={k:hashlib.sha256(v.read_bytes()).hexdigest() for k,v in ex.items()}
        for k in ex:assert run(ex[k],d/'map',0,6)==expect
        for cpu in a.cpu:
            for key,modes in [('webs',['off','all',*(f'web{i}' for i in range(9))]),('layout',['off','all','all-pad'])]:
                rng=random.Random(994+cpu);times={k:[] for k in modes};saved=os.sched_getaffinity(0)
                try:
                    os.sched_setaffinity(0,{cpu})
                    for j in range(a.rounds+2):
                        order=modes[:];rng.shuffle(order)
                        for k in order:
                            t=time.perf_counter_ns();assert run(ex[k],d/'map',0,6)==expect;ms=(time.perf_counter_ns()-t)/6e6
                            if j>=2:times[k].append(ms)
                finally:os.sched_setaffinity(0,saved)
                row={'cpu':cpu,'med':{k:statistics.median(v) for k,v in times.items()},'raw':times}
                result[key].append(row);print(key,cpu,row['med'],flush=True)
    a.output.write_text(json.dumps(result,sort_keys=True,separators=(',',':'))+'\n')
if __name__=='__main__':main()
