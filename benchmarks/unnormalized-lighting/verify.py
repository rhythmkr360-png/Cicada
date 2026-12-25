#!/usr/bin/env python3
"""Verify and time fused lighting against original adaptive visibility, C and Cicada."""
import argparse,hashlib,json,math,os,platform,random,statistics,subprocess,sys,tempfile,time
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
OLD=ROOT/'benchmarks/adaptive-light-cache'
FLAGS=['-O3','-std=c17','-march=x86-64','-fno-fast-math','-ffp-contract=off']
BASE='0194228a28dcfec4b7e574edc98956cd0729c017'
MARK='mask:=mask_at(cache,kind,p);'
PIXEL='total+=r*65536+g*256+b;'
CHECK=' !total;'
SIZES=[(320,200),(640,400)]
def run(*args):return subprocess.check_output([str(x) for x in args],timeout=180)
def sha(b):return hashlib.sha256(b).hexdigest()
def stats(a,b):
    assert len(a)==len(b) and len(a)%3==0
    neq=sum(a[i:i+3]!=b[i:i+3] for i in range(0,len(a),3))
    if not neq:return {'changed_pixels':0,'max_channel_error':0,'RMSE':0,'PSNR_dB':None,'rgb_sha256':sha(b)}
    e=[abs(x-y) for x,y in zip(a,b)]
    mse=sum(x*x for x in e)/len(e)
    return {'changed_pixels':neq,'max_channel_error':max(e),'RMSE':math.sqrt(mse),'PSNR_dB':10*math.log10(255**2/mse),'rgb_sha256':sha(b)}
def sized(s,w,h):
    assert s.count('for y in 200')==1 and s.count('for x in 320')==1 and s.count('pixel(x,y,320,200,')==1
    return s.replace('for y in 200',f'for y in {h}').replace('for x in 320',f'for x in {w}').replace('pixel(x,y,320,200,',f'pixel(x,y,{w},{h},')
def build_native(src,exe,*f):
    run(sys.executable,ROOT/'cicada.py','build',src,'--ownership','manual','-O3',*f,'-o',exe)
def build_c(src,exe,*flags):run('gcc',*FLAGS,*flags,src,'-lm','-o',exe)
def render_c(exe,w,h,v,shift,path,mapfile=None):
    args=['--width',w,'--height',h,'--view',v,'--shift',shift,'--output',path]
    if mapfile:args+=['--map',mapfile]
    r=json.loads(run(exe,*args));b=path.read_bytes();assert len(b)==w*h*3
    return r,b
def composite(receipt,dest):
    from PIL import Image,ImageDraw,ImageFont
    a=Image.open(dest/'prior-native-640x400.png');b=Image.open(dest/'fused-native-640x400.png')
    W,H=1344,565;c=Image.new('RGB',(W,H),'#10151b');d=ImageDraw.Draw(c)
    def font(n,bold=False):
        p='/usr/share/fonts/truetype/dejavu/DejaVuSans'+('-Bold' if bold else '')+'.ttf'
        try:return ImageFont.truetype(p,n)
        except OSError:return ImageFont.load_default()
    d.text((24,15),'Faster lighting math · native Cicada',font=font(28,True),fill='#e5ecf4')
    d.text((24,52),'Same shiny room · true 640 × 400 renders · same camera and reflections',font=font(17),fill='#a5b7c8')
    for x,label,img in [(24,'Before · exact visibility cache',a),(680,'After · fused light equations',b)]:
        d.text((x,89),label,font=font(21,True),fill='#e5ecf4');c.paste(img,(x,122))
    ts=[r for r in receipt['timings'] if r['width']==640]
    m=next(q for q in receipt['quality'] if q['width']==640 and q['view']==0 and q['shift']==0)['modes']['native-fused-cache']
    if ts:
        old=statistics.median(r['per_frame_ms']['native-prior-cache'] for r in ts)
        new=statistics.median(r['per_frame_ms']['native-fused-cache'] for r in ts)
        txt=f"Actual native six-view median: {old:.1f} → {new:.1f} ms/frame · {100*(1-new/old):.1f}% less time"
    else:txt='Native source, no compiler changes'
    d.text((24,530),txt+f" · {m['changed_pixels']:,} pixels differ",font=font(16),fill='#b6cadb')
    c.save(dest/'comparison.png')

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--images',type=Path);p.add_argument('--cpu',type=int,action='append',default=[]);p.add_argument('--rounds',type=int,default=12)
    a=p.parse_args();assert a.rounds>0 and all(c in os.sched_getaffinity(0) for c in a.cpu)
    if a.images:a.images.mkdir(parents=True,exist_ok=True)
    prior=(OLD/'visibility.cicada').read_text();fused=(HERE/'room.cicada').read_text();assert prior.count(MARK)==fused.count(MARK)==1
    report={'compiler_parent':BASE,'source_sha256':{str(t.relative_to(ROOT)):sha(t.read_bytes()) for t in (OLD/'room.c',OLD/'visibility.cicada',OLD/'export.c',HERE/'room.c',HERE/'room.cicada')},
            'gcc':run('gcc','--version').decode().splitlines()[0],'platform':platform.platform(),
            'cpu':next(x.split(':',1)[1].strip() for x in Path('/proc/cpuinfo').read_text().splitlines() if x.startswith('model name')),
            'flags':FLAGS+['-lm'],'method':'Native source math only; original adaptive exact visibility retained. Six camera views per timed process; vendor-independent full RGB oracle from prior C with no cache. Native prior/fused/cache-off binaries each load identical prebuilt map; C fused-byte reads same compact map (no rebuild, CHECKSUM_ONLY=1 for timing), C fused-direct uses no cache. All process timing includes startup, checksum output and any map read; C prior-cache process includes cache build and full RGB memory writes. C internal medians separately. 2 warm-up process rounds, randomized paired ordering and affinity. Original and optimized source use same fixed scene and 4 bounces.',
            'quality':[],'timings':[],'exports':{},'relighting':{}}
    with tempfile.TemporaryDirectory() as path:
        d=Path(path);export=d/'export';build_c(OLD/'export.c',export)
        caches={}
        for shift in (0,.35):
            cache=d/f'map-{shift}';t=time.perf_counter_ns();run(export,cache,shift);ms=(time.perf_counter_ns()-t)/1e6
            caches[shift]=cache;b=cache.read_bytes();assert len(b)==24608
            report['exports'][str(shift)]={'bytes':len(b),'sha256':sha(b),'build_write_process_ms':ms}
        cflags=['-DCACHE_DIFFUSE=0','-DSPEC_CULL=0']
        c={}
        for name,src,flags in [('c-oracle',OLD/'room.c',['-DADAPTIVE=0']),
                               ('c-prior-cache',OLD/'room.c',['-DADAPTIVE=1']),
                               ('c-fused-builder',HERE/'room.c',['-DADAPTIVE=1']),
                               ('c-fused-byte',HERE/'room.c',['-DADAPTIVE=1','-DBYTE_MAP=1']),
                               ('c-fused-direct',HERE/'room.c',['-DADAPTIVE=0'])]:
            ex=d/name;build_c(src,ex,*cflags,*flags);c[name]=ex
        ct={}
        for name,flags in [('c-fused-byte',['-DADAPTIVE=1','-DBYTE_MAP=1']),('c-fused-direct',['-DADAPTIVE=0'])]:
            ex=d/(name+'-timed');build_c(HERE/'room.c',ex,*cflags,*flags,'-DCHECKSUM_ONLY=1');ct[name]=ex
        for w,h in SIZES:
            native={};pixel={};texts={'native-prior-cache':prior,'native-fused-cache':fused,'native-fused-direct':fused.replace(MARK,'mask:=170;')}
            for n,s in texts.items():
                src=d/(n+'.cicada');src.write_text(sized(s,w,h));ex=d/n;build_native(src,ex);native[n]=ex
                if n=='native-fused-cache':
                    packed=d/'packed.nb';pe=d/'packed'
                    run(sys.executable,ROOT/'cicada.py','pack',src,'--ownership','manual','-o',packed);build_native(packed,pe)
                    assert pe.read_bytes()==ex.read_bytes()
                ps=d/(n+'-pixels.cicada');body=src.read_text();assert body.count(PIXEL)==body.count(CHECK)==1
                ps.write_text(body.replace(PIXEL,'!r,g,b;').replace(CHECK,''))
                px=d/(n+'-pixels');build_native(ps,px);pixel[n]=px
                if n=='native-fused-cache' and w==320:
                    for k,f in [('native-fused-O0',('-O0',)),('native-fused-C-backend',('--backend','c'))]:
                        px=d/k;build_native(ps,px,*f);pixel[k]=px
            expected_checks=[]
            for shift,cache in caches.items():
                view_checks=[]
                for view in range(6):
                    rr,ref=render_c(c['c-oracle'],w,h,view,shift,d/'ref.rgb')
                    view_checks.append(rr['checksum'])
                    q={'width':w,'height':h,'view':view,'shift':shift,'original_sha256':sha(ref),'checksum':rr['checksum'],'modes':{}}
                    for n,ex in c.items():
                        if n=='c-oracle':continue
                        r,b=render_c(ex,w,h,view,shift,d/'rgb',cache if n=='c-fused-byte' else None);q['modes'][n]=stats(ref,b)
                    for n,ex in pixel.items():
                        if n.endswith(('O0','C-backend')) and view!=0:continue
                        b=bytes(map(int,run(ex,cache,view,1).split()))
                        q['modes'][n]=stats(ref,b)
                        if a.images and shift==0 and view==0 and n in ('native-prior-cache','native-fused-cache'):
                            from PIL import Image
                            label='prior-native' if n=='native-prior-cache' else 'fused-native'
                            (a.images/f'{label}-{w}x{h}.rgb').write_bytes(b)
                            Image.frombytes('RGB',(w,h),b).save(a.images/f'{label}-{w}x{h}.png')
                    report['quality'].append(q)
                    assert all(v['max_channel_error']<=1 for v in q['modes'].values()),q
                expected=''.join(str(v)+'\n' for v in view_checks).encode()
                for n,ex in native.items():assert run(ex,cache,0,6)==expected,(n,w,h,shift)
                if shift==0:expected_checks=view_checks
                print(w,h,shift,'pixels verified',flush=True)
            for cpu in a.cpu:
                modes=list(native)+['c-prior-cache','c-fused-byte','c-fused-direct']
                raw={k:[] for k in modes};rng=random.Random(cpu+1225+w);saved=os.sched_getaffinity(0)
                expected=''.join(str(v)+'\n' for v in expected_checks).encode()
                csum=0
                for v in expected_checks:csum=(csum*3141592653+v)%(1<<64)
                export_ms=[]
                try:
                    os.sched_setaffinity(0,{cpu})
                    for i in range(a.rounds+2):
                        order=modes.copy();rng.shuffle(order)
                        for n in order:
                            t=time.perf_counter_ns()
                            if n in native:
                                got=run(native[n],caches[0],0,6);assert got==expected
                                v={'process_ms':(time.perf_counter_ns()-t)/1e6}
                            else:
                                args=['--width',w,'--height',h,'--frames',6,'--cycle']
                                if n=='c-fused-byte':args+=['--map',caches[0]]
                                ex=ct.get(n,c[n]);j=json.loads(run(ex,*args));assert j['checksum']==csum
                                v={'process_ms':(time.perf_counter_ns()-t)/1e6,'frame_ms':j['frame_ms'],'build_ms':j['build_ms']}
                            if i>=2:raw[n].append(v)
                        t=time.perf_counter_ns();run(export,d/'tmpmap',0);dt=(time.perf_counter_ns()-t)/1e6
                        if i>=2:export_ms.append(dt)
                finally:os.sched_setaffinity(0,saved)
                t={'width':w,'height':h,'cpu':cpu,'rounds':a.rounds,'export_ms':export_ms,'median_export_ms':statistics.median(export_ms),'raw':raw,
                   'per_frame_ms':{n:statistics.median(v['process_ms'] for v in r)/6 for n,r in raw.items()},
                   'c_warm_ms':{n:statistics.median(statistics.median(v['frame_ms'][1:]) for v in r) for n,r in raw.items() if n.startswith('c-')}}
                old=raw['native-prior-cache'];f=raw['native-fused-cache']
                t['native_paired_wins']=sum(x['process_ms']>y['process_ms'] for x,y in zip(old,f))
                t['native_paired_speedup']=statistics.median(x['process_ms']/y['process_ms'] for x,y in zip(old,f))
                m=t['per_frame_ms'];gain=m['native-fused-direct']-m['native-fused-cache']
                t['native_cache_break_even_frames_estimate']=math.ceil(t['median_export_ms']/gain) if gain>0 else None
                t['native_export_every_N_frame_ms_estimates']={str(N):m['native-fused-cache']+t['median_export_ms']/N for N in (1,4,8,16)}
                report['timings'].append(t);print(w,h,cpu,t['per_frame_ms'],t['native_paired_wins'],flush=True)
        # C builder can handle a changed light halfway through the six frames.
        for k in ['c-fused-builder','c-fused-direct']:
            r,b=render_c(c[k],320,200,0,0,d/'rgb')
            j=json.loads(run(c[k],'--frames',6,'--cycle','--relight','.35','--output',d/'rgb'))
            after=(d/'rgb').read_bytes();_,ref=render_c(c['c-oracle'],320,200,5,.35,d/'rgb')
            report['relighting'][k]={'timing':j,'quality':stats(ref,after)}
            assert j['rebuilds']==(2 if k=='c-fused-builder' else 0)
    if a.images:composite(report,a.images)
    # Preserve all raw timings in a second, small reproducible file.
    raw=[{k:z[k] for k in ('width','height','cpu','rounds','raw','export_ms')} for z in report['timings']]
    for z in report['timings']:z.pop('raw');z.pop('export_ms')
    rpath=a.output.with_name(a.output.stem+'-raw.json');rpath.write_text(json.dumps(raw,sort_keys=True,separators=(',',':'))+'\n')
    report['raw_timing_file']=rpath.name;a.output.write_text(json.dumps(report,sort_keys=True,separators=(',',':'))+'\n')
if __name__=='__main__':main()
