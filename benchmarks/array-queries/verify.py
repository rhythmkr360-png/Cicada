#!/usr/bin/env python3
"""Reproduce two matched array/search edits: token counts and full native oracles."""
import argparse
from itertools import accumulate
import json
import random
import runpy
import sys
import tempfile
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
import niral as nr
import ai_context as ac

m=runpy.run_path(str(ROOT/'benchmarks/scalar-queries/verify.py'))
ENC=m['ENC'];build=m['build'];run=m['run'];sha=m['sha']
counts=m['counts']

LEDGER_OLD=""":names
@1:report(v:I)i{
 floor:=3;first:=-1;k:=0;
 ~k<l(v)&&first==-1{?v[k]>=floor{first=k;}k+=1;}
 scratch:=I(l(v));n:=0;
 for j in l(v){?v[j]>=floor{scratch[n]=v[j];n+=1;}}
 using good:I=map j in n:scratch[j];f(scratch);
 using totals:=I(l(good));balance:=0;
 for j in l(good){balance+=good[j];totals[j]=balance;}
 !first,l(good);
 for j in l(good){!good[j],totals[j];}
 ^0;
}
"""
LEDGER_NEW=""":names
@1:report(v:I)i{
 floor:=3;first:=find j in l(v):v[j]>=floor;
 using good:I=filter j in l(v):v[j]>=floor:v[j];
 using totals:I=scan balance=0,j in l(good):balance+good[j];
 !first,l(good);
 for j in l(good){!good[j],totals[j];}
 ^0;
}
"""
LEDGER_PY="""def report(v):
    floor=3
    first=next((j for j,x in enumerate(v) if x>=floor),-1)
    good=[x for x in v if x>=floor]
    totals=list(accumulate(good))
    print(first,len(good),sep="\\n")
    for x,total in zip(good,totals): print(x,total,sep="\\n")
"""
LEDGER_RS="""fn report(v:&[i64]){
    let floor=3;
    let first=v.iter().position(|&x|x>=floor).map_or(-1,|j|j as i64);
    let good:Vec<_>=v.iter().copied().filter(|&x|x>=floor).collect();
    let totals=good.iter().scan(0,|acc,&x|{*acc+=x;Some(*acc)});
    println!("{}\\n{}",first,good.len());
    for (x,total) in good.iter().zip(totals){println!("{}\\n{}",x,total);}
}
"""
ALERT_OLD=""":names
@1:report(v:I)i{
 using flagged:=B(l(v));state:=F;
 for j in l(v){state=state||v[j]<0;flagged[j]=state;}
 scratch:=I(l(v));n:=0;
 for j in l(v){?flagged[j]{scratch[n]=j;n+=1;}}
 using positions:I=map j in n:scratch[j];f(scratch);
 first:=-1;k:=0;
 ~k<l(flagged)&&first==-1{?flagged[k]{first=k;}k+=1;}
 !first,l(positions);
 for j in l(flagged){!flagged[j];}
 for j in l(positions){!positions[j];}
 ^0;
}
"""
ALERT_NEW=""":names
@1:report(v:I)i{
 using flagged:B=scan state=F,j in l(v):state||v[j]<0;
 using positions:I=filter j in l(v):flagged[j]:j;
 first:=find j in l(flagged):flagged[j];
 !first,l(positions);
 for j in l(flagged){!flagged[j];}
 for j in l(positions){!positions[j];}
 ^0;
}
"""
ALERT_PY="""def report(v):
    flagged=list(accumulate((x<0 for x in v),lambda a,b:a or b))
    positions=[j for j,x in enumerate(flagged) if x]
    first=next(iter(positions),-1)
    print(first,len(positions),sep="\\n")
    for x in flagged: print(str(x).lower())
    for j in positions: print(j)
"""
ALERT_RS="""fn report(v:&[i64]){
    let flagged:Vec<_>=v.iter().scan(false,|state,&x|{*state=*state||x<0;Some(*state)}).collect();
    let positions:Vec<_>=flagged.iter().enumerate().filter_map(|(j,&x)|x.then_some(j)).collect();
    let first=positions.first().map_or(-1,|&j|j as i64);
    println!("{}\\n{}",first,positions.len());
    for x in flagged{println!("{}",x);}
    for j in positions{println!("{}",j);}
}
"""
def samples():
    fixed=[[],[0],[3],[5],[0,0,0],[-1,-1],[3,5,1,-2,9],[7,8,9,-2],[3]*16,[4]*17]
    rng=random.Random(241226)
    return fixed+[[rng.randrange(-10,11) for _ in range(n)] for n in range(1,41)]
def driver(samples,lang):
    if lang=='Cicada':
        return '@0()i{\n'+''.join('{using v:=I('+str(len(v))+');'+''.join(f'v[{j}]={x};' for j,x in enumerate(v))+'report(v);for j in l(v){!v[j];}}\n' for v in samples)+'^0;}\n'
    if lang=='Python':
        return '\nfor v in '+repr(samples)+':\n    report(v)\n    for x in v: print(x)\n'
    return '\nfn main(){\n'+''.join('{let v:Vec<i64>=vec!['+','.join(map(str,v))+'];report(&v);for x in v{println!("{}",x);}}\n' for v in samples)+'}\n'
def oracle(kind,cut,v):
    if kind=='ledger':
        good=[x for x in v if x>=cut]
        first=next((j for j,x in enumerate(v) if x>=cut),-1)
        return [first,len(good),*[item for pair in zip(good,accumulate(good)) for item in pair],*v]
    flagged=list(accumulate((x<cut for x in v),lambda a,b:a or b))
    pos=[j for j,x in enumerate(flagged) if x]
    return [pos[0] if pos else -1,len(pos),*[str(x).lower() for x in flagged],*pos,*v]
def prompt_counts(p,src,lang,task,pair,ctx=None):
    instruction='Return a JSON [old,new] exact unique-fragment replacement.\n'
    prefix=f'Language: {lang}\nTask: {task}\n'
    reply=json.dumps(pair,separators=(',',':'))
    plain=prefix+'File: report\n'+src+'\n'+instruction
    packet={}
    if ctx:
        for mode in ('whole','focused','slice'):
            q=ctx.packet(mode,ctx.targets(['report']),'interface')
            packet[mode]=prefix+q['model_text']+'\n'+instruction
    out={}
    for enc in ENC:
        n=lambda s:len(enc.encode_ordinary(s))
        out[enc.name]={'source':n(src),'plain_input':n(plain),'edit':n(reply),'plain_complete':n(plain)+n(reply)}
        out[enc.name]['compiler_context']={mode:{'input':n(text),'complete':n(text)+n(reply),'sha256':sha(text.encode())} for mode,text in packet.items()}
    return out
def study(kind,task,thresholds,variants):
    data=samples()
    out={'cases':len(data),'task':task,'versions':{}}
    for name,lang,src,pair in variants:
        assert src.count(pair[0])==1,(name,pair,src)
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            p=d/('report.cicada' if lang=='Cicada' else 'report.py' if lang=='Python' else 'report.rs')
            p.write_text(src)
            ctx=ac.Context(nr,[p],'checked') if lang=='Cicada' else None
            metrics=prompt_counts(p,src,lang,task,pair,ctx)
            changed=src.replace(*pair)
            if ctx:
                target=ctx.packet('slice',ctx.targets(['report']),'interface')['targets'][0]['sha256']
                run(sys.executable,ROOT/'cicada.py','patch',p,'report','--ownership','checked',
                    '--expect-context',ctx.snapshot_sha,'--expect',target,'--replace',json.dumps(pair,separators=(',',':')))
                if p.read_text()!=changed:raise ValueError('actual source patch differs')
            else:p.write_text(changed)
            row={'counts':metrics,'source':src,'exact_edit':pair,'evidence':{}}
            for stage,code,cut in zip(('before','after'),(src,changed),thresholds):
                want=(''.join(f'{x}\n' for v in data for x in oracle(kind,cut,v))).encode()
                full=code+driver(data,lang)
                if lang=='Cicada':value=build(d,full,want,'023s')
                else:
                    p.write_text(full)
                    if lang=='Python':got=run(sys.executable,p)
                    else:
                        exe=d/'rs';run('rustc','--edition=2021','-C','opt-level=3',p,'-o',exe);got=run(exe)
                    if got!=want:raise ValueError(('oracle',name,stage))
                    value={'values':len(want.splitlines()),'output':sha(want)}
                row['evidence'][stage]=value
            out['versions'][name]=row
            print(kind,name,'verified',flush=True)
    return out
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    out={'method':'Two independent report pipelines, hidden deterministic inputs and complete scripted successful edit. Raw function source excludes fixed fixture driver, Python standard import included with its source. Complete compiler context includes its actual used-form grammar card. Plain envelopes have no syntax legend. No model calls, billing or speed claims. Each edit actually applied (Cicada snapshot-bound CLI patch).'}
    out['ledger']=study('ledger','Raise minimum accepted ledger entry from 3 to 5. Leave all report fields unchanged.',(3,5),[
        ('explicit','Cicada',LEDGER_OLD,['floor:=3','floor:=5']),('queries','Cicada',LEDGER_NEW,['floor:=3','floor:=5']),
        ('python','Python','from itertools import accumulate\n'+LEDGER_PY,['floor=3','floor=5']),('rust','Rust',LEDGER_RS,['floor=3','floor=5'])])
    out['alert']=study('alert','Raise alert trigger from value below 0 to below 2; keep the latched flag and returned positions.',(0,2),[
        ('explicit','Cicada',ALERT_OLD,['v[j]<0','v[j]<2']),('queries','Cicada',ALERT_NEW,['v[j]<0','v[j]<2']),
        ('python','Python','from itertools import accumulate\n'+ALERT_PY,['x<0','x<2']),('rust','Rust',ALERT_RS,['x<0','x<2'])])
    args.output.write_text(json.dumps(out,indent=2)+'\n')
if __name__=='__main__':main()

