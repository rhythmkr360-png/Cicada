#!/usr/bin/env python3
"""Fixed cross-language held-out comparison after :names frontend adoption."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import re
import runpy
import sys
import tempfile
import importlib.metadata

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'benchmarks/cross-language-ai'))
import niral as nr
import compare as cross
from programs import Source,S,CASES
from named_fixtures import REWRITES, DEMO, NAMED_CARD

PARENT='58e986d2eff1f7fae3a92a240da7c5a4fb0d1f2e'
FRONTEND='fbdc5379bdad03357044ebe71a52a14977592797cdb38ce5deb16d06ffbc26ed'


def named_card(p):
    p=dict(p)
    for key in ('whole_with_niral_card','targeted_with_niral_card'):
        obj=json.loads(p[key]);obj['language_card']=NAMED_CARD
        p[key]=cross.json_text(obj)
    return p


def equal_libraries(case):
    """No metadata or packed ABI changes: every authored body must match."""
    old=CASES[case]['programs']['Niral'];new=REWRITES[case]
    if len(old)!=len(new):raise ValueError('file count changed')
    evidence={}
    for a,b in zip(old,new):
        if a.path!=b.path:raise ValueError('file path changed')
        if a.path.endswith('.nr'):
            af=nr.Parser(cross.file_text(a)).program();bf=nr.Parser(cross.file_text(b)).program()
            if nr.pack(af)!=nr.pack(bf):raise ValueError('different concrete AST: '+a.path)
            evidence[a.path]=cross.sha(nr.pack(af))
        elif cross.file_text(a)!=cross.file_text(b):raise ValueError('project topology changed')
    return evidence


def materialize(files,folder):
    for f in files:(folder/f.path).write_text(cross.file_text(f))


def cli(folder,*args):
    return cross.command(folder,sys.executable,ROOT/'niral.py',*args)


def named_driver(old_entry):
    # Drivers are generated and not counted in either source packet. The
    # named library implementation is authored, not this mechanical wrapper.
    text=nr.fmtfn(old_entry)
    return re.sub(r'\$([0-9]+)',lambda m:'slot'+m[1],text)


def run_fixed(case,cap=False):
    """Run old independent oracle driver and the rewritten source/packed builds."""
    expected=cross.expected(case,10 if cap else None)
    with tempfile.TemporaryDirectory(prefix='niral-readable-') as t:
        folder=Path(t)
        old=folder/'old';new=folder/'new';old.mkdir();new.mkdir()
        materialize(CASES[case]['programs']['Niral'],old)
        materialize(REWRITES[case],new)
        if cap:
            (old/'math.nr').write_text(cross.CAP_VARIANTS['Niral']+'\n')
            (new/'math.nr').write_text(':names\n@1(v:i)i{?v<0{^0;}?v>10{^10;}^v;}\n')
        old_values=cross.build_niral(old,case)
        if old_values!=expected:raise ValueError('legacy oracle mismatch')
        roots=('report.nr','calibrate.nr') if case=='air' else (case+'.nr',)
        entries=('report.nproj','calibrate.nproj') if case=='air' else roots
        obtained=[];images={}
        for root,entry in zip(roots,entries):
            legacy=nr.Parser((old/root).read_text()).program()
            main=next(x for x in legacy if x.id==0)
            path=new/root
            path.write_text(path.read_text()+'\n'+named_driver(main)+'\n')
            nb=new/'program.nb';exe=new/'program'
            cli(new,'pack',entry,'--ownership','checked','-o',nb)
            built=[]
            for p in (entry,nb):
                cli(new,'build',p,'--ownership','checked','-O2','-o',exe)
                built.append(exe.read_bytes())
                out=list(map(int,cross.command(new,exe).split()))
                if p==entry:obtained.extend(out)
                else:
                    if out!=source_output:raise ValueError('source/packed output mismatch')
                if p==entry:source_output=out
            if built[0]!=built[1]:raise ValueError('source/packed executable differs')
            images[entry]={'bytes':len(built[0]),'sha256':cross.sha(built[0])}
        if obtained!=expected:raise ValueError('named source failed independent oracle')
        return {'scalar_outputs':len(obtained),'output_sha256':cross.sha(cross.json_text(obtained)),
                'source_and_packed_images_identical':images}


def demo_variants(encoders):
    old=nr.load(ROOT/'examples/demo.nr')[0]
    new=nr.Parser(cross.file_text(DEMO)).program();nr.Checker(new).check()
    if nr.pack(old)!=nr.pack(new):raise ValueError('demo concrete packed bytes differ')
    roles=('add','triangle','gcd','fib','multiply','main')
    base=S('demo.nr',**{**{r:nr.fmtfn(f) for r,f in zip(roles,old[:6])},
                        'tests':'\n'.join(nr.fmtfn(f) for f in old[6:])})
    fixture={'programs':{'Niral':(base,)},'target_roles':('fib','main','tests'),
             'task':'Review recursive Fibonacci and its demo/test callers; preserve integer behavior.',
             'contract':'Demo prints 42, 5050, 6, 144, 3 and all seven embedded tests pass.'}
    before=cross.packets('demo','Niral',fixture)
    after=named_card(cross.packets('demo','Niral',fixture,(DEMO,)))
    with tempfile.TemporaryDirectory(prefix='niral-named-demo-') as t:
        d=Path(t);src=d/'new.nr';src.write_text(cross.file_text(DEMO));nb=d/'new.nb';exe=d/'app'
        cli(d,'pack',src,'-o',nb)
        checks={}
        for opt in ('0','1','2','3','s'):
            images=[]
            for p in (ROOT/'examples/demo.nr',src,nb):
                cli(d,'build',p,'-O'+opt,'-o',exe)
                images.append(exe.read_bytes())
                if cross.command(d,exe)!='42\n5050\n6\n144\n3\n':raise ValueError('demo stdout mismatch')
            if not images[0]==images[1]==images[2]:raise ValueError('demo executable differs at -O'+opt)
            checks['-O'+opt]=cross.sha(images[0])
        if '7/7 passed' not in cli(d,'test',src) or '7/7 passed' not in cli(d,'test',nb):
            raise ValueError('demo embedded test mismatch')
    return {'name':'independent demo (canonical numeric baseline)','packed_sha256':cross.sha(nr.pack(old)),
            'native_images_all_five_levels':checks,'embedded_tests':'7/7 for source and packed',
            'counts':{e.name:{'numeric':{k:len(e.encode_ordinary(v)) for k,v in before.items()},
                              'named':{k:len(e.encode_ordinary(v)) for k,v in after.items()}} for e in encoders}}


def measure(encoders):
    receipt=json.loads((ROOT/'benchmarks/cross-language-ai/verification.json').read_bytes())
    out={'scope':'Fixed authored source rewrites and independent execution, exact public-tokenizer packets only; not model usage or task success.',
         'parent':PARENT,'tokenizer':{'package':'tiktoken','version':importlib.metadata.version('tiktoken'),'encodings':[e.name for e in encoders]},
         'fixed_previous_receipt_sha256':cross.sha((ROOT/'benchmarks/cross-language-ai/verification.json').read_bytes()),
         'cases':{}}
    for case,new in REWRITES.items():
        baseline=cross.packets(case,'Niral',CASES[case])
        after=named_card(cross.packets(case,'Niral',CASES[case],new))
        row=receipt['cases'][case]['languages']['Niral']
        if {k:cross.sha(v) for k,v in baseline.items()}!=row['packet_sha256']:raise ValueError('changed prior benchmark baseline')
        verified=run_fixed(case)
        if case=='air':verified['capped_reference_edit']=run_fixed(case,True)
        counts={}
        for e in encoders:
            old={k:len(e.encode_ordinary(v)) for k,v in baseline.items()}
            if old!=row['counts'][e.name]:raise ValueError('old token receipt mismatch')
            named={k:len(e.encode_ordinary(v)) for k,v in after.items()}
            chosen='named' if named['whole_with_niral_card']<old['whole_with_niral_card'] else 'numeric'
            counts[e.name]={'numeric':old,'named':named,'adaptive_whole_with_card_choice':chosen}
        out['cases'][case]={'library_packed_AST_sha256_equal':equal_libraries(case),'verification':verified,'counts':counts}
        print(case,'verified',verified['scalar_outputs'],'independent outputs',file=sys.stderr,flush=True)
    out['fourth_fixture']=demo_variants(encoders)
    totals={}
    for e in encoders:
        rows=[c['counts'][e.name] for c in out['cases'].values()]
        totals[e.name]={mode:{k:sum(r[mode][k] for r in rows) for k in rows[0][mode]}
                        for mode in ('numeric','named')}
        totals[e.name]['adaptive_whole_with_card']=sum(r[r['adaptive_whole_with_card_choice']]['whole_with_niral_card'] for r in rows)
        totals[e.name]['prior_other_language_whole']={lang:sum(c['languages'][lang]['counts'][e.name]['whole'] for c in receipt['cases'].values())
                                                     for lang in receipt['tools'] if lang!='Niral'}
    out['fixed_three_totals']=totals
    return out


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',type=Path,help='optional exact parent checkout for CPU/GPU/packed/bootstrap historical controls')
    p.add_argument('--output',type=Path)
    a=p.parse_args()
    import tiktoken
    result=measure([tiktoken.get_encoding(n) for n in ('o200k_base','cl100k_base')])
    if a.baseline:
        common=runpy.run_path(str(ROOT/'benchmarks/checked-ownership/verify.py'))
        with tempfile.TemporaryDirectory(prefix='niral-named-controls-') as t:
            out=Path(t)/'controls.json'
            common['verify'](a.baseline,out,PARENT,FRONTEND)
            result['historical_controls']=json.loads(out.read_bytes())
    text=json.dumps(result,indent=2)+'\n'
    if a.output:a.output.write_text(text)
    print(text,end='')

if __name__=='__main__':main()
