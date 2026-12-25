#!/usr/bin/env python3
"""Export an adaptive visibility map, consume it in native Cicada, verify exact RGB."""
import argparse,hashlib,json,os,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
FLAGS=['-O3','-std=c17','-march=x86-64','-fno-fast-math','-ffp-contract=off']
MARK='mask:=mask_at(cache,kind,p);'
PIXEL='total+=r*65536+g*256+b;'
CHECK=' !total;'
SHIFTS=[0,.35]

def run(*a):return subprocess.check_output(list(map(str,a)),timeout=120)
def sha(b):return hashlib.sha256(b).hexdigest()
def build(source,exe,*flags):
    return run(sys.executable,ROOT/'cicada.py','build',source,'--ownership','manual','-O3',*flags,'-o',exe)

def simple_prepared(s):
    a='''     mask:=170;
'''
    b='''     shadow0:=start-c0;shadow1:=start-c1;
     sc0:=dot(shadow0,shadow0)-radius0*radius0;
     sc1:=dot(shadow1,shadow1)-radius1*radius1;
     mask:=170;
'''
    assert a in s
    s=s.replace(a,b)
    old='state>=2&&(hit(start,ldir,c0,radius0)<ll||\n                 hit(start,ldir,c1,radius1)<ll)'
    assert old in s
    return s.replace(old,'state>=2&&(shadow(shadow0,ldir,sc0,ll)||\n                 shadow(shadow1,ldir,sc1,ll))')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--cpu',type=int,action='append',default=[])
    p.add_argument('--rounds',type=int,default=20)
    a=p.parse_args();assert a.rounds>0 and all(cpu in os.sched_getaffinity(0) for cpu in a.cpu)
    source=HERE/'visibility.cicada';text=source.read_text();assert text.count(MARK)==1
    baseline=text.replace(MARK,'mask:=170;')
    sources={'native-cache':text,'native-direct':baseline,'native-prepared':simple_prepared(baseline)}
    report={'source_sha256':sha(source.read_bytes()),'export_source_sha256':sha((HERE/'export.c').read_bytes()),
            'renderer_source_sha256':sha((HERE/'room.c').read_bytes()),'ownership':'manual (checked x5/x2/x7/x16, explicit releases)',
            'method':'Same fixed room and source math except conservative per-light visibility mask. C builder exports byte map; both native comparison programs read same file and header. Native direct retests every shadow; native prepared comparator also computes two sphere quadratics once per bounce. Six camera views per process, external whole-process time includes file load and checksum output. Cache build measured separately; precomputed visibility only, no diffuse interpolation or specular culling.',
            'quality':[],'timings':[],'export':{},'sources':{}}
    with tempfile.TemporaryDirectory() as path:
        d=Path(path);e=d/'export';ref=d/'c-exact'
        run('gcc',*FLAGS,HERE/'export.c','-lm','-o',e)
        run('gcc',*FLAGS,'-DADAPTIVE=0',HERE/'room.c','-lm','-o',ref)
        bins={};pixel_bins={}
        for n,s in sources.items():
            src=d/(n+'.cicada');src.write_text(s);ex=d/n;build(src,ex);bins[n]=ex
            report['sources'][n]={'source_sha256':sha(src.read_bytes()),'native_sha256':sha(ex.read_bytes())}
            if n=='native-cache':
                pack=d/'cache.nb';packed=d/'packed'
                run(sys.executable,ROOT/'cicada.py','pack',src,'--ownership','manual','-o',pack);build(pack,packed)
                assert packed.read_bytes()==ex.read_bytes()
            # True RGB oracle, not just a checksum. The frame loop prints
            # all channels only for these verification executables.
            pix=d/(n+'-pixels.cicada')
            assert s.count(PIXEL)==1 and s.count(CHECK)==1
            pix.write_text(s.replace(PIXEL,'!r,g,b;').replace(CHECK,''))
            x=d/(n+'-pixels');build(pix,x);pixel_bins[n]=x
            if n=='native-cache':
                for k,f in [('native-cache-O0',('-O0',)),('native-cache-C-backend',('--backend','c'))]:
                    x=d/k;build(pix,x,*f);pixel_bins[k]=x
        caches={}
        for shift in SHIFTS:
            cache=d/f'cache-{shift}.bin';t=time.perf_counter_ns();run(e,cache,shift);ms=(time.perf_counter_ns()-t)/1e6
            b=cache.read_bytes();assert len(b)==24608 and all((v&3)<3 and ((v>>2)&3)<3 and ((v>>4)&3)<3 and ((v>>6)&3)<3 for v in b[32:])
            report['export'][str(shift)]={'build_and_write_process_ms':ms,'size_bytes':len(b),'sha256':sha(b)}
            caches[shift]=cache;expected=[]
            for v in range(6):
                raw=d/'ref.rgb';r=json.loads(run(ref,'--view',v,'--shift',shift,'--output',raw))
                rgb=raw.read_bytes();assert len(rgb)==192000
                expected.append(r['checksum'])
                for n,x in pixel_bins.items():
                    got=bytes(map(int,run(x,cache,v,1).split()))
                    assert got==rgb,(shift,v,n)
                report['quality'].append({'light_shift':shift,'view':v,'pixel_components':len(rgb),'rgb_sha256':sha(rgb),'checksum':r['checksum'],'verified':list(pixel_bins)})
            checksum=''.join(str(n)+'\n' for n in expected).encode()
            for n,x in bins.items():assert run(x,cache,0,6)==checksum,n
            print('exact 6 views; light shift',shift,flush=True)
        expected=run(bins['native-cache'],caches[0],0,6)
        for cpu in a.cpu:
            stats={n:[] for n in bins};saved=os.sched_getaffinity(0);rng=random.Random(255+cpu)
            try:
                os.sched_setaffinity(0,{cpu})
                for i in range(a.rounds+3):
                    order=list(bins);rng.shuffle(order)
                    for n in order:
                        t=time.perf_counter_ns();got=run(bins[n],caches[0],0,6);ms=(time.perf_counter_ns()-t)/1e6
                        assert got==expected
                        if i>=3:stats[n].append(ms)
            finally:os.sched_setaffinity(0,saved)
            row={'cpu':cpu,'rounds':a.rounds,'frames_per_process':6,'process_ms':stats,
                 'median_ms_per_frame':{n:statistics.median(v)/6 for n,v in stats.items()},
                 'paired_speedup_against_direct':statistics.median(x/y for x,y in zip(stats['native-direct'],stats['native-cache'])),
                 'paired_wins_against_direct':sum(x>y for x,y in zip(stats['native-direct'],stats['native-cache'])),
                 'paired_wins_against_prepared':sum(x>y for x,y in zip(stats['native-prepared'],stats['native-cache']))}
            report['timings'].append(row);print(cpu,row['median_ms_per_frame'],row['paired_wins_against_direct'],flush=True)
    a.output.write_text(json.dumps(report,sort_keys=True,separators=(',',':'))+'\n')
if __name__=='__main__':main()
