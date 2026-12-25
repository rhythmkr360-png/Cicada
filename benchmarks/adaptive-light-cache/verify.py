#!/usr/bin/env python3
"""Reproduce the static-light-cache C prototype, exact visibility and image quality."""
import argparse,hashlib,json,math,os,platform,random,statistics,subprocess,tempfile
from pathlib import Path

HERE=Path(__file__).resolve().parent
FLAGS=['-O3','-std=c17','-march=x86-64','-fno-fast-math','-ffp-contract=off']
RGB_SHA='0d8ee8959a90218447b444f4054398211a5adadd7a62944106f1992ec6a31d87'
MODES={'exact':['-DADAPTIVE=0'],'adaptive':['-DADAPTIVE=1'],
       'visibility-only':['-DADAPTIVE=1','-DCACHE_DIFFUSE=0','-DSPEC_CULL=0'],
       'all-specular':['-DADAPTIVE=1','-DSPEC_CULL=0'],
       'instrumented':['-DADAPTIVE=1','-DINSTRUMENT=1']}
SIZES=[(320,200),(640,400)]
SHIFTS=[0.0,.35]
VIEWS=range(6)

def run(*args):
    return subprocess.check_output([str(x) for x in args],timeout=120)
def sha(b):return hashlib.sha256(b).hexdigest()
def metric(a,b):
    assert len(a)==len(b) and len(a)%3==0
    pixel_errors=0;mae=0;count=0;mse=0;mx=0
    for i in range(0,len(a),3):
        e0=abs(a[i]-b[i]);e1=abs(a[i+1]-b[i+1]);e2=abs(a[i+2]-b[i+2])
        e=max(e0,e1,e2);mx=max(e,mx);pixel_errors+=bool(e)
        count+=bool(e0)+bool(e1)+bool(e2);mae+=e0+e1+e2;mse+=e0*e0+e1*e1+e2*e2
    mse/=len(a)
    return {'changed_pixels':pixel_errors,'pixels':len(a)//3,'changed_channels':count,
            'max_channel_error':mx,'MAE':mae/len(a),'RMSE':math.sqrt(mse),
            'PSNR_dB':10*math.log10(255**2/mse) if mse else None,'rgb_sha256':sha(b)}

def render(exe,data,w,h,view=0,shift=0.0,extra=()):
    row=json.loads(run(exe,'--width',w,'--height',h,'--view',view,'--shift',shift,*extra,'--output',data))
    raw=data.read_bytes();assert len(raw)==w*h*3
    return row,raw

def paired(bins,cpu,w,h,rounds):
    names=[k for k in bins if k!='instrumented'];rng=random.Random(20261225+cpu+w)
    records={k:[] for k in names};saved=os.sched_getaffinity(0)
    try:
        os.sched_setaffinity(0,{cpu})
        for i in range(rounds+2):
            order=names.copy();rng.shuffle(order)
            for n in order:
                x=json.loads(run(bins[n],'--width',w,'--height',h,'--frames',6,'--cycle'))
                assert len(x['frame_ms'])==6 and x['rebuilds']==(n!='exact')
                if i>=2:records[n].append(x)
    finally:os.sched_setaffinity(0,saved)
    aggregate={}
    for n,rs in records.items():
        warm=[statistics.median(x['frame_ms'][1:]) for x in rs]
        first=[x['frame_ms'][0] for x in rs];build=[x['first_build_ms'] for x in rs]
        cold=[a+b for a,b in zip(first,build)]
        med=statistics.median(warm)
        aggregate[n]={'median_warm_ms':med,'warm_FPS':1000/med,
                      'warm_frame_samples_ms':warm,
                      'median_first_render_ms':statistics.median(first),'median_build_ms':statistics.median(build),
                      'median_cold_ms':statistics.median(cold),'cold_samples_ms':cold}
    prior=aggregate['exact']['warm_frame_samples_ms']
    for n,r in aggregate.items():
        speed=[a/b for a,b in zip(prior,r['warm_frame_samples_ms'])]
        r['median_paired_speedup']=statistics.median(speed);r['paired_wins']=sum(z>1 for z in speed)
    return {'cpu':cpu,'width':w,'height':h,'rounds':rounds,'summary':aggregate,'raw':records}

def generate_preview(directory,receipt):
    from PIL import Image,ImageDraw,ImageFont
    p=directory
    a=Image.open(p/'original-640x400.png');b=Image.open(p/'adaptive-640x400.png')
    f='/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf';fb='/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
    def font(n,bold=False):
        try:return ImageFont.truetype(fb if bold else f,n)
        except OSError:return ImageFont.load_default()
    c=Image.new('RGB',(1344,562),'#10151b');d=ImageDraw.Draw(c)
    d.text((24,15),'Shiny ball room · adaptive lighting cache',font=font(28,True),fill='#e5ecf4')
    d.text((24,52),'Original and adaptive · real 640 × 400 renders · identical scene and camera',font=font(17),fill='#a5b7c8')
    for x,label,img in [(24,'Exact lighting',a),(680,'World-space adaptive cache',b)]:
        d.text((x,89),label,font=font(22,True),fill='#e5ecf4');c.paste(img,(x,121))
    row=next(q for q in receipt['quality'] if q['width']==640 and q['view']==0 and q['light_shift']==0)
    metric=row['quality']['adaptive']
    ts=[r for r in receipt['timings'] if r['width']==640]
    if ts:
        base=statistics.median([q['summary']['exact']['median_warm_ms'] for q in ts])
        new=statistics.median([q['summary']['adaptive']['median_warm_ms'] for q in ts])
        txt=f"Warm C prototype: {base:.1f} → {new:.1f} ms/frame · {100*(1-new/base):.1f}% less time"
    else:txt='C prototype · exact per-ray geometry and view-dependent highlights'
    d.text((24,526),txt+f" · max RGB error {metric['max_channel_error']}/255 · PSNR {metric['PSNR_dB']:.2f} dB",font=font(16),fill='#b6cadb')
    c.save(p/'side-by-side.png')
    raw_a=(p/'original-640x400.rgb').read_bytes();raw_b=(p/'adaptive-640x400.rgb').read_bytes()
    # Scale 1-code differences to white for inspection; not actual appearance.
    amp=Image.frombytes('L',(640,400),bytes(min(255,255*max(abs(raw_a[i+j]-raw_b[i+j]) for j in range(3))) for i in range(0,len(raw_a),3)))
    amp.save(p/'difference-amplified-640x400.png')

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--images',type=Path);p.add_argument('--cpu',type=int,action='append',default=[])
    p.add_argument('--rounds',type=int,default=12);a=p.parse_args()
    assert a.rounds>0 and all(c in os.sched_getaffinity(0) for c in a.cpu)
    report={'source_sha256':sha((HERE/'room.c').read_bytes()),'gcc':run('gcc','--version').decode().splitlines()[0],
            'platform':platform.platform(),'cpu':next(x.split(':',1)[1].strip() for x in Path('/proc/cpuinfo').read_text().splitlines() if x.startswith('model name')),
            'flags':FLAGS+['-lm'],'modes':MODES,'method':'Compiled C17 prototype, same traversal and shading scene, no compiler edits. Cache warm values reuse one static world-space lighting cache over six different camera positions. Each render stores full RGB and accumulates checksum. Timings are in-process render time; cold adds the first cache build. Pixel output and process startup excluded; 2 warmup process rounds then randomized paired processes; warm statistic is median of camera frames 1..5 in each process.',
            'quality':[],'timings':[],'light_invalidation':{},'instrumented':{}}
    if a.images:a.images.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as path:
        d=Path(path);bins={}
        for n,flags in MODES.items():
            b=d/n;run('gcc',*FLAGS,*flags,HERE/'room.c','-lm','-o',b);bins[n]=b
        for w,h in SIZES:
            for shift in SHIFTS:
                for v in VIEWS:
                    old,before=render(bins['exact'],d/'rgb',w,h,v,shift)
                    if w==320 and shift==0 and v==0:assert sha(before)==RGB_SHA,sha(before)
                    q={'width':w,'height':h,'view':v,'light_shift':shift,'original_sha256':sha(before),'quality':{}}
                    for n in ('adaptive','visibility-only','all-specular'):
                        r,after=render(bins[n],d/'rgb',w,h,v,shift)
                        m=metric(before,after);q['quality'][n]=m
                        assert r['rebuilds']==1
                        if n=='visibility-only':assert m['max_channel_error']==0,q
                        if n=='adaptive':
                            assert m['max_channel_error']<=1,q
                            if a.images and shift==0 and v==0:
                                from PIL import Image
                                for label,raw in [('original',before),('adaptive',after)]:
                                    (a.images/f'{label}-{w}x{h}.rgb').write_bytes(raw)
                                    Image.frombytes('RGB',(w,h),raw).save(a.images/f'{label}-{w}x{h}.png')
                    report['quality'].append(q)
                print(w,h,shift,'verified all 6 camera views',flush=True)
        # Changed illumination triggers a second build only at the changed
        # light configuration, not on intervening camera moves.
        for n in ('adaptive','visibility-only','instrumented'):
            row,end=render(bins[n],d/'rgb',320,200,0,0,('--frames',6,'--cycle','--relight','.35'))
            ref,original=render(bins['exact'],d/'rgb',320,200,5,.35)
            assert row['rebuilds']==2
            m=metric(original,end);assert m['max_channel_error']<=(0 if n=='visibility-only' else 1)
            report['light_invalidation'][n]={'timing_and_counts':row,'last_frame_quality':m}
        for w,h in SIZES:
            row,raw=render(bins['instrumented'],d/'rgb',w,h)
            quality=next(q for q in report['quality'] if q['width']==w and q['view']==0 and q['light_shift']==0)['quality']['adaptive']
            assert sha(raw)==quality['rgb_sha256']
            report['instrumented'][f'{w}x{h}']=row
        for w,h in SIZES:
            for cpu in a.cpu:
                row=paired(bins,cpu,w,h,a.rounds);report['timings'].append(row)
                print(w,h,cpu,{n:(round(r['median_warm_ms'],2),round(r['median_build_ms'],2),r['paired_wins']) for n,r in row['summary'].items()},flush=True)
    if a.images:generate_preview(a.images,report)
    raw=[{'cpu':r['cpu'],'width':r['width'],'height':r['height'],'rounds':r['rounds'],'raw':r.pop('raw')} for r in report['timings']]
    raw_path=a.output.with_name(a.output.stem+'-raw.json')
    raw_path.write_text(json.dumps(raw,sort_keys=True,separators=(',',':'))+'\n')
    report['raw_timing_file']=raw_path.name
    a.output.write_text(json.dumps(report,sort_keys=True,separators=(',',':'))+'\n')

if __name__=='__main__':main()
