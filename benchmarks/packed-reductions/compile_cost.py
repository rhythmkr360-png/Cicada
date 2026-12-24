#!/usr/bin/env python3
"""Fresh compiler processes: measure the build-time effect of packed positive reductions."""
import argparse,json,os,statistics,subprocess,sys,tempfile,time
from pathlib import Path
HERE=Path(__file__).resolve().parent;BM=HERE.parent;ROOT=BM.parent
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--cpu',type=int,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    os.sched_setaffinity(0,{a.cpu});items={}
    with tempfile.TemporaryDirectory() as tmp:
        dest=Path(tmp)/'out'
        for f in (BM/'volume-rays/volume.nr',HERE/'exposure.nr',BM/'real-world/grayscale.nr'):
            rows=[]
            for i in range(-2,20):
                pair={}
                for label,flags in ((('off',['--no-packed-reductions']),('on',[])) if i%2==0 else (('on',[]),('off',['--no-packed-reductions']))):
                    t=time.perf_counter_ns()
                    subprocess.run([sys.executable,str(ROOT/'niral.py'),'build',str(f),'-O3',*flags,'-o',str(dest)],check=True,capture_output=True)
                    pair[label]=(time.perf_counter_ns()-t)/1e6
                if i>=0:rows.append(pair)
            items[f.name]={'median_ms':{k:statistics.median(r[k] for r in rows) for k in ('off','on')},
                           'paired_delta_ms':statistics.median(r['on']-r['off'] for r in rows),'pairs':rows}
            print(f.name,items[f.name]['median_ms'],items[f.name]['paired_delta_ms'],flush=True)
    a.output.write_text(json.dumps({'method':'Fresh Python compiler CLI -O3 through executable written, 2 warmups and 20 alternating paired builds. Not a runtime measurement.','cpu':a.cpu,'sources':items},indent=1)+'\n')
if __name__=='__main__':main()
