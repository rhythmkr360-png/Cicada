#!/usr/bin/env python3
"""Count paths in a *separate*, not timed, matched-C diagnostic. Print JSON."""
import argparse,json,subprocess,tempfile
from pathlib import Path
from verify import FLAGS, BEN
def run(*args):return subprocess.run(list(map(str,args)),check=True,capture_output=True)
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',required=True,type=Path);a=p.parse_args()
    directory=BEN/'unnormalized-lighting';s=(directory/'room.c').read_text()
    names=['lighting_checks','cancellation_fallback','color_chains','weight_chains','primary_sphere_tests','uncertain_light_probes']
    replacements=[('static unsigned char byte_grid','static unsigned long long counters[6];\nstatic unsigned char byte_grid'),
        ('double nh=lamdot','counters[0]++; double nh=lamdot'),
        ('if(hh<=ll2*1e-8){V','if(hh<=ll2*1e-8){counters[1]++; V'),
        ('double diffuse=(1-refl)','counters[2]++; double diffuse=(1-refl)'),
        ('weight=times(weight,','counters[3]++; weight=times(weight,'),
        ('double a=hit(o,d','counters[4]+=2; double a=hit(o,d'),
        ('if(uncertain&state){','if(uncertain&state){counters[5]++;'),
        ('free(image);return 0;','for(int j=0;j<6;j++)fprintf(stderr,"%llu ",counters[j]);free(image);return 0;')]
    for old,new in replacements:
        assert s.count(old)==1,old;s=s.replace(old,new)
    report=[]
    with tempfile.TemporaryDirectory() as td:
        d=Path(td);src=d/'count.c';src.write_text(s)
        cf=('-std=c17',*FLAGS,'-DADAPTIVE=1','-DCACHE_DIFFUSE=0','-DSPEC_CULL=0','-DBYTE_MAP=1','-DCHECKSUM_ONLY=1')
        run('gcc',*cf,'-I',directory,src,'-lm','-o',d/'count')
        run('gcc',*cf,directory/'room.c','-lm','-o',d/'reference')
        run('gcc','-std=c17',*FLAGS,BEN/'adaptive-light-cache/export.c','-lm','-o',d/'export')
        for shift in (0,.35):
            run(d/'export',d/'map',shift)
            for w,h in ((320,200),(640,400)):
                args=['--map',d/'map','--shift',shift,'--width',w,'--height',h,'--frames',6,'--cycle']
                q=run(d/'count',*args);checksum=json.loads(q.stdout)['checksum']
                assert checksum==json.loads(run(d/'reference',*args).stdout)['checksum']
                v=list(map(int,q.stderr.split()));assert len(v)==6
                report.append(dict(width=w,height=h,frames=6,shift=shift,checksum=checksum,**dict(zip(names,v))))
    a.output.write_text(json.dumps(report,sort_keys=True,indent=2)+'\n')
if __name__=='__main__':main()
