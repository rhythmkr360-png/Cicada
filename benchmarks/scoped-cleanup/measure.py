#!/usr/bin/env python3
"""Scoped owner cleanup: exact source and complete checked reference edits.

Original application fixtures and a larger independent multi-exit program.
No runtime speed/model inference claim; intermediate owner lifetime may change
when a manual early release becomes a lexical scope exit.
"""
from __future__ import annotations
import argparse
import importlib.metadata
import importlib.util
import json
from pathlib import Path
import random
import runpy
import shutil
import sys
import tempfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
import niral as nr
import ai_context as ac

def load(name,path):
    s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m

frag=load('fragment_cleanup_reference',ROOT/'benchmarks/fragment-patches/measure.py')
scripts=load('scripts_cleanup_reference',ROOT/'benchmarks/scripts/measure.py')
prior=frag.prior;cross=frag.cross;std=frag.std
from programs import CASES,Source
PARENT='6a332fe65c137971cd6128e72159ffde67a5fd66'
FRONTEND='a803519d31e5cc764447cba3e8126f8e6f84137300ac9e188341b35a22997e00'
INSTRUCTION=frag.INSTRUCTION['fragment']+'\n'

def canonical(v):return frag.canonical(v)
def sha(v):return cross.sha(v)

def token_rows(encoders,h,views,source,reply,host,source_config=None):
    out={}
    for e in encoders:
        n=lambda s:len(e.encode_ordinary(s))
        row={'source':n(source),'replacement_output':n(reply),'host_selector':n(canonical(host)),'views':{}}
        if source_config is not None:row['source_with_project_config']=n(source_config)
        for k,v in views.items():
            a=n(h+v+INSTRUCTION);b=n(reply)
            row['views'][k]={'input':a,'output':b,'total':a+b}
        out[e.name]=row
    return out

def get_context(d,roots,target,related=()):
    c=ac.Context(nr,[d/r for r in roots],'checked')
    ids=c.targets([target]);include=c.targets(related)
    p={k:c.packet(k,ids,'interface',True,include) for k in ('whole','focused','slice')}
    host={'file':roots[0],'id':target,'also':list(roots[1:]),'ownership':'checked',
          'expect_context':c.snapshot_sha,'expect':p['whole']['targets'][0]['sha256']}
    return {k:v['model_text'] for k,v in p.items()},host

def patch(d,host,reply):
    std.cli(d,'patch',host['file'],host['id'],'--ownership','checked','--expect-context',host['expect_context'],
            '--expect',host['expect'],'--replace',reply,*(x for r in host['also'] for x in ('--also',r)))

def native_single(d,p,want):
    wire=d/'app.nb';exe=d/'app'
    std.cli(d,'pack',p,'--ownership','checked','-o',wire)
    images={}
    for opt in ('0','2','3','s'):
        pair=[]
        for path in (p,wire):
            std.cli(d,'build',path,'--ownership','checked','-O'+opt,'-o',exe)
            got=cross.command(d,exe)
            if got!=want:raise ValueError(('native oracle',got[:100],want[:100]))
            pair.append(exe.read_bytes())
        if pair[0]!=pair[1]:raise ValueError('source/packed image mismatch')
        images['-O'+opt]=sha(pair[0])
    return {'packed_sha256':sha(wire.read_bytes()),'native':images,'stdout_sha256':sha(want),'outputs':len(want.split())}

def sensor(encoders):
    case=scripts.CASES['sensor_summary'];old=case['body']
    new=old.replace('readings:I=','using readings:I=').replace('f(readings);','')
    py=case['python'];rust='''fn main(){
 let readings:Vec<i64>=(0..8).map(|j|j*3-5).collect();
 let positive:Vec<i64>=readings.iter().copied().filter(|&x|x>0).collect();
 println!("{}",positive.len());
 println!("{}",positive.iter().sum::<i64>());
}'''
    result={}
    for style,src,pair in (('manual',old,case['pair']),('using',new,case['pair']),
                           ('Python',py,case['py_pair']),('Rust',rust,('x>0','x>=4'))):
        before=src+'\n';reply=canonical(list(pair));after=before.replace(*pair)
        if before.count(pair[0])!=1:raise ValueError('sensor old fragment')
        niral=style in ('manual','using')
        with tempfile.TemporaryDirectory() as t:
            d=Path(t);p=d/('main.nr' if niral else 'main.py' if style=='Python' else 'main.rs');p.write_text(before)
            header='Language: '+('Niral' if niral else style)+'\nTask: '+case['task']+'\n'
            if niral:
                views,host=get_context(d,[p.name],'0');patch(d,host,reply)
            else:
                views={k:'file '+p.name+'\n'+before for k in ('whole','focused','slice')}
                host={'file':p.name,'target':'script','expect_context':sha(canonical({p.name:sha(before)})),'expect':sha(before)}
                p.write_text(before.replace(*pair))
            if p.read_text()!=after:raise ValueError('sensor edit outside target')
            rows=token_rows(encoders,header,views,src,reply,host);evidence={}
            for mark,source,want in (('baseline',before,scripts.oracle('sensor_summary',False)),('edited',after,scripts.oracle('sensor_summary',True))):
                p.write_text(source)
                if niral:evidence[mark]=native_single(d,p,want)
                else:
                    got=cross.command(d,sys.executable,p) if style=='Python' else None
                    if style=='Rust':
                        exe=d/'rust';cross.command(d,'rustc',p,'-O','-o',exe);got=cross.command(d,exe)
                    if got!=want:raise ValueError('sensor mainstream oracle')
                    evidence[mark]={'stdout_sha256':sha(want),'outputs':len(want.split())}
            result[style]={'source':src,'counts':rows,'oracle':evidence}
    if result['manual']['oracle']!=result['using']['oracle']:raise ValueError('simple scope exit should lower to identical AST/native')
    return result

def signal(encoders):
    case='signal';base=prior.REWRITE[case];pair=frag.PATCHES[case]['Niral'];path='signal.nr';target='app.rolling'
    replacements={
      'rolling':lambda s:s.replace('clean:=normalize','using clean:=normalize').replace('f(clean);^out;','^out;'),
      'total':lambda s:s.replace('out:=rolling','using out:=rolling').replace('sum:=seq.sum.i(out);f(out);^sum;','^seq.sum.i(out);'),
      'positive':lambda s:s.replace('out:=normalize','using out:=normalize').replace('n:=seq.count_above.i(out,0);f(out);^n;','^seq.count_above.i(out,0);'),
    }
    improved=tuple(Source(f.path,tuple((r,replacements[r](s) if r in replacements else s) for r,s in f.regions)) for f in base)
    result={}
    for style,spec in (('manual',base),('using',improved)):
        filename,_,_,edited=frag.exact_edit(spec,'rolling',pair);reply=canonical(list(pair))
        with tempfile.TemporaryDirectory() as t:
            d=Path(t);hidden=list(frag.drivers(case,d));folder=d/'base';folder.mkdir();std.materialize(spec,folder)
            shutil.copytree(std.LIBRARY,folder/'std-v2');std.cli(folder,'lock','signal.nproj','--ownership','checked')
            views,host=get_context(folder,['signal.nproj'],target,frag.ctxb.INCLUDE[case])
            evidence={}
            for mark in ('baseline','edited'):
                work=d/mark;shutil.copytree(folder,work)
                if mark=='edited':patch(work,host,reply)
                should=frag.filetext(spec if mark=='baseline' else edited,filename)
                if (work/filename).read_text()!=should:raise ValueError('signal edit outside target')
                evidence[mark]=frag.niral_run(work,case,hidden,mark=='edited')
            all_source='\n'.join(cross.file_text(f) for f in spec)
            rows=token_rows(encoders,frag.header(case,'Niral'),views,frag.filetext(spec,path),reply,host,all_source)
            result[style]={'source':frag.filetext(spec,path),'oracle':evidence,'counts':rows}
    for l in ('Python','Rust'):
        report=frag.mainstream(case,l,encoders)
        spec=CASES[case]['programs'][l];source='\n'.join(cross.file_text(f) for f in spec)
        row={}
        for e in encoders:
            q=report['counts'][e.name];r={'source':len(e.encode_ordinary(source)),'replacement_output':q['counts']['whole_model_fragment']['output'],
                 'host_selector':q['host_selector_tokens'],'views':{k:q['counts'][k+'_model_fragment'] for k in ('whole','focused')}}
            row[e.name]=r
        result[l]={'source':source,'counts':row,'oracle':report['oracle']}
    return result

def classifier(encoders):
    fn=frag.classifier.NEW;src=':names\n'+'\n'.join(fn)+'\n'
    # Only manage the final local. Keep earlier explicit frees of intermediate
    # layers, so peak buffer lifetime isn't deliberately extended.
    old='logits:=merge(q,skip);f(q);answer:=winner(logits);f(logits);^answer;'
    new='using logits:=merge(q,skip);f(q);^winner(logits);'
    if src.count(old)!=1:raise ValueError('classifier cleanup target')
    result={};pair=('v[j]>v[best]','v[j]>=v[best]');reply=canonical(list(pair))
    header='Language: Niral\n'+frag.classifier.TASK.replace(' Return the entire replacement declaration.','')
    for style,source in (('manual',src),('using',src.replace(old,new))):
        with tempfile.TemporaryDirectory() as t:
            d=Path(t);p=d/'classifier.nr';p.write_text(source)
            views,host=get_context(d,[p.name],'winner');patch(d,host,reply)
            if p.read_text()!=source.replace(*pair):raise ValueError('classifier patch')
            evidence={}
            for mark in ('baseline','edited'):
                driver,want,ties=frag.classifier.generated(mark=='edited')
                p.write_text((source if mark=='baseline' else source.replace(*pair))+driver+'\n')
                packed=d/'app.nb';exe=d/'app';images=[]
                std.cli(d,'pack',p,'--ownership','checked','-o',packed)
                for path in (p,packed):
                    std.cli(d,'build',path,'--ownership','checked','-O2','-o',exe)
                    got=list(map(int,cross.command(d,exe).split()))
                    if got!=want:raise ValueError('classifier oracle')
                    images.append(exe.read_bytes())
                if images[0]!=images[1]:raise ValueError('classifier source/packed')
                evidence[mark]={'output_sha256':sha(cross.json_text(want)),'outputs':len(want),'ties':ties,'native_sha256':sha(images[0])}
            result[style]={'counts':token_rows(encoders,header,views,source,reply,host),'oracle':evidence,'source':source}
    for l in ('Python','Rust'):
        report=frag.independent_other(l,encoders);source='\n\n'.join(frag.CLASSIFIER_OTHER[l])+'\n';row={}
        for e in encoders:
            q=report['counts'][e.name];row[e.name]={'source':len(e.encode_ordinary(source)),'replacement_output':q['counts']['whole_model_fragment']['output'],
                 'host_selector':q['host_selector_tokens'],'views':{k:q['counts'][k+'_model_fragment'] for k in ('whole','focused')}}
        result[l]={'source':source,'counts':row,'oracle':report['oracle']}
    return result

TASK='For positive limit, clamp samples above limit to limit minus 1 instead of limit. Preserve empty-array and nonpositive-limit early returns; preserve unmodified in-range samples and the summary return convention. Input values and intermediates fit signed 64-bit.'
MANUAL=''' :names
@1:transform(v:I,limit:i)I{
 out:I=map j in l(v):v[j]*2+1;
 stats:=r(ii)(l(v),0);
 ?l(v)==0{f(stats);^out;}
 ?limit<=0{out[0]=0;f(stats);^out;}
 for j in l(out){?out[j]>limit{stats[1]=stats[1]+1;}}
 ?stats[1]==0{f(stats);^out;}
 for j in l(out){?out[j]>limit{out[j]=limit;}}
 f(stats);^out;
}
@2:summarize(v:I,limit:i)i{
 out:=transform(v,limit);
 ?l(out)==0{f(out);^0;}
 ?out[0]<0{f(out);^-1;}
 total:i=fold s=0,j in l(out):s+out[j];
 f(out);^total;
}
'''
USING=''' :names
@1:transform(v:I,limit:i)I{
 using out:I=map j in l(v):v[j]*2+1;
 using stats:=r(ii)(l(v),0);
 ?l(v)==0{^out;}
 ?limit<=0{out[0]=0;^out;}
 for j in l(out){?out[j]>limit{stats[1]=stats[1]+1;}}
 ?stats[1]==0{^out;}
 for j in l(out){?out[j]>limit{out[j]=limit;}}
 ^out;
}
@2:summarize(v:I,limit:i)i{
 using out:=transform(v,limit);
 ?l(out)==0{^0;}
 ?out[0]<0{^-1;}
 ^fold s=0,j in l(out):s+out[j];
}
'''
PY='''def transform(v,limit):
    out=[x*2+1 for x in v]
    stats=[len(v),0]
    if not v: return out
    if limit<=0:
        out[0]=0
        return out
    for x in out:
        if x>limit: stats[1]+=1
    if stats[1]==0: return out
    for j,x in enumerate(out):
        if x>limit: out[j]=limit
    return out

def summarize(v,limit):
    out=transform(v,limit)
    if not out: return 0
    if out[0]<0: return -1
    return sum(out)
'''
RUST='''fn transform(v:&[i64],limit:i64)->Vec<i64>{
    let mut out:Vec<i64>=v.iter().map(|x|x*2+1).collect();
    let mut stats=[v.len() as i64,0];
    if v.is_empty(){return out;}
    if limit<=0{out[0]=0;return out;}
    for x in &out{if *x>limit{stats[1]+=1;}}
    if stats[1]==0{return out;}
    for j in 0..out.len(){if out[j]>limit{out[j]=limit;}}
    out
}
fn summarize(v:&[i64],limit:i64)->i64{
    let out=transform(v,limit);
    if out.is_empty(){return 0;}
    if out[0]<0{return -1;}
    out.iter().sum()
}
'''

def datasets():
    rng=random.Random(64192)
    rows=[([],3),([3],0),([-5],-1),([-5,10],4),([1,2,3],9),([8,13],6),([0,2,9],5)]
    for n in (0,1,2,5,16,33):
        for cap in (-1,1,5,10):
            rows.append(([rng.randrange(-20,21) for _ in range(n)],cap))
    return rows

def truth(edited):
    result=[];paths=set()
    for v,limit in datasets():
        out=[2*x+1 for x in v]
        if not v:paths.add('empty')
        elif limit<=0:out[0]=0;paths.add('nonpositive')
        elif not any(x>limit for x in out):paths.add('in-range')
        else:
            paths.add('clipped')
            out=[limit-(1 if edited else 0) if x>limit else x for x in out]
        summary=0 if not out else -1 if out[0]<0 else sum(out)
        result.extend([len(out),*out,summary,*v])
    assert len(paths)==4
    return result

def independent_driver():
    blocks=[]
    for v,cap in datasets():
        body=f'v:=I({len(v)});'+''.join(f'v[{i}]={x};' for i,x in enumerate(v))
        body+=f'out:=transform(v,{cap});!l(out);'+''.join(f'!out[{i}];' for i in range(len(v)))+f'!summarize(v,{cap});'
        body+=''.join(f'!v[{i}];' for i in range(len(v)))+'f(out);f(v);'
        blocks.append('{'+body+'}')
    return '@0()i{'+''.join(blocks)+'^0;}'

def independent(encoders):
    result={};pair=('out[j]=limit','out[j]=limit-1');reply=canonical(list(pair))
    for lang,src in (('manual',MANUAL),('using',USING),('Python',PY),('Rust',RUST)):
        niral=lang in ('manual','using')
        with tempfile.TemporaryDirectory() as t:
            d=Path(t);p=d/('pipeline.nr' if niral else 'pipeline.py' if lang=='Python' else 'pipeline.rs')
            p.write_text(src);edited=src.replace(*pair)
            if src.count(pair[0])!=1:raise ValueError('multi-exit fragment')
            header='Language: '+('Niral' if niral else lang)+'\nTask: '+TASK+'\n'
            if niral:
                views,host=get_context(d,[p.name],'transform');patch(d,host,reply)
            else:
                views={k:'file '+p.name+'\n'+src for k in ('whole','focused','slice')}
                host={'file':p.name,'target':'transform','expect_context':sha(canonical({p.name:sha(src)})),'expect':sha(src)}
                p.write_text(edited)
            if p.read_text()!=edited:raise ValueError('multi-exit edit outside target')
            evidence={}
            for changed,source in ((False,src),(True,edited)):
                p.write_text(source);want=truth(changed)
                if niral:
                    p.write_text(source+independent_driver()+'\n')
                    # Native output has one scalar per line; compare exact list.
                    r=native_single(d,p,'\n'.join(map(str,want))+'\n')
                elif lang=='Python':
                    p.write_text(source+'\nfor v,limit in '+repr(datasets())+':\n    out=transform(v,limit)\n    print(len(out),*out,summarize(v,limit),*v)\n')
                    got=list(map(int,cross.command(d,sys.executable,p).split()))
                    if got!=want:raise ValueError('multi-exit Python oracle')
                    r={'output_sha256':sha(cross.json_text(want)),'outputs':len(want)}
                else:
                    driver=['\nfn main(){']
                    for v,cap in datasets():
                        driver.append('{let v:&[i64]=&'+str(v)+';let out=transform(v,'+str(cap)+');print!("{} ",out.len());for x in &out{print!("{} ",x);}print!("{} ",summarize(v,'+str(cap)+'));for x in v{print!("{} ",x);}}')
                    p.write_text(source+''.join(driver)+'}')
                    got=cross.compile_and_run(d,'Rust',p)
                    if got!=want:raise ValueError('multi-exit Rust oracle')
                    r={'output_sha256':sha(cross.json_text(want)),'outputs':len(want)}
                evidence['edited' if changed else 'baseline']=r
            result[lang]={'source':src,'counts':token_rows(encoders,header,views,src,reply,host),'oracle':evidence}
    return {'cases':len(datasets()),'seed':64192,'paths':['empty','nonpositive','in-range','clipped'],'languages':result}

def main():
    import tiktoken
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--baseline',type=Path);args=p.parse_args()
    enc=[tiktoken.get_encoding(k) for k in ('o200k_base','cl100k_base')]
    cases={}
    for name,fn in (('sensor_script',sensor),('signal_project',signal),('classifier',classifier)):
        cases[name]=fn(enc);print(name,'verified',flush=True)
    big=independent(enc);print('multi-exit independent verified',flush=True)
    cases['multi_exit']=big['languages']
    out={'parent':PARENT,'tokenizer':importlib.metadata.version('tiktoken'),
         'scope':'Actual checked source, exact reference fragment, complete model-facing Niral grammar/contracts and whole/focused/slice prompts; Python/Rust familiar plain file context. Host guards counted separately. No actual model usage or speed claim. Manual early releases are retained in classifier; lexical cleanup may extend lifetime elsewhere. The larger case has fixed branch coverage and explicit input-preservation checks.',
         'cases':cases,'multi_exit_dataset':{k:v for k,v in big.items() if k!='languages'},'totals':{}}
    for e in enc:
        out['totals'][e.name]={}
        for lang in ('manual','using','Python','Rust'):
            rows=[v[lang]['counts'][e.name] for v in cases.values()]
            out['totals'][e.name][lang]={'source':sum(r['source'] for r in rows),'whole_input_output':sum(r['views']['whole']['total'] for r in rows),
                 'host_selector':sum(r['host_selector'] for r in rows)}
    if args.baseline:
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/'control.json';runpy.run_path(str(ROOT/'benchmarks/checked-ownership/verify.py'))['verify'](args.baseline,path,PARENT,FRONTEND)
            out['controls']=json.loads(path.read_bytes())
    args.output.write_text(json.dumps(out,indent=2)+'\n');print(json.dumps(out['totals'],indent=2))

if __name__=='__main__':main()
