#!/usr/bin/env python3
"""Fixed previous workloads with std 0.2, local token counts and exact independent execution."""
from __future__ import annotations
import argparse
import importlib.metadata
import json
from pathlib import Path
import re
import runpy
import shutil
import sys
import tempfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'benchmarks/cross-language-ai'),str(ROOT/'benchmarks/readable-source')]
import niral as nr
import importlib.util
spec=importlib.util.spec_from_file_location('cross_compare',ROOT/'benchmarks/cross-language-ai/compare.py')
cross=importlib.util.module_from_spec(spec)
spec.loader.exec_module(cross)
from programs import CASES,S
from named_fixtures import NAMED_CARD,REWRITES as OLD_NAMED
from fixtures import REWRITES

PARENT='5b1635510436166d9acc3a14eab28ec80520a27e'
FRONTEND='c29f4abe6c2325ac0bda5a5de5bef054fd918d9d0cbebdd5b1b25c8fb7f20113'
CARD=NAMED_CARD+' :use module; authorizes module.public_export calls. module.family.t selects export family_i/d/b for the current type; .i/.d/.b selects one explicitly. Projects pin exact local packages.'
COMPACT_CARD='Niral :names; @id:alias(arg:type)ret; i/d/b scalars, I/D/B arrays; := declare, +=/-= update, ^ return, ?{...}:{...} branch, ~ loop, l(A) length, f(A) release; @<i:ID,d:ID> has a/t generic array/element and .t current type. :use module; module.export or module.family.t selects exported family_i/d/b. Numeric @id calls stay local.'
LIBRARY=ROOT/'packages/std-v2'
API={
'search':'std 0.2.0 seq numeric i/d: bound(array,key,upper:b)->i, binary insertion index (upper includes equals); first(array,key)->i first match or -1; count(array,key)->i duplicate count. Sorted finite input.',
'signal':'std 0.2.0 num.clamp.i(v,lo,hi)->i, num.min.i(x,y)->i; seq.clamp.i(A,lo,hi)->new owned I, leaves A unchanged; seq.sum.i(A)->wrapping i64; seq.count_above.i(A,key)->i strict greater count. Endpoints reordered; caller releases owned outputs.',
'air':'std 0.2.0 num.max.i(x,y)->i larger signed integer. No mutation.',
}
COMPACT_API={
    'search':'seq.bound.t(A,key,upper:b)i insertion index; seq.first.t(A,key)i first or -1; seq.count.t(A,key)i number equal. Read-only sorted finite input.',
    'signal':'num.clamp.i(v,lo,hi)i; num.min.i(x,y)i. seq.clamp.i(A,lo,hi)I copies; release result. seq.sum.i(A)i wrapping sum; seq.count_above.i(A,key)i strict > count.',
    'air':'num.max.i(x,y)i larger integer.',
}

def cli(folder,*args):
    return cross.command(folder,sys.executable,ROOT/'niral.py',*args)

def materialize(files,folder):
    for f in files:(folder/f.path).write_text(cross.file_text(f))

def fixed(case,cap=None):
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);old=d/'old';new=d/'new';old.mkdir();new.mkdir()
        materialize(CASES[case]['programs']['Niral'],old)
        materialize(REWRITES[case],new)
        shutil.copytree(LIBRARY,new/'std-v2')
        if cap is not None:
            (old/'math.nr').write_text(cross.CAP_VARIANTS['Niral']+'\n')
            (new/'math.nr').write_text(':names\n:use num;\n@1(v:i)i=num.clamp.i(v,0,10)\n')
        got=cross.build_niral(old,case)
        expected=cross.expected(case,cap)
        # Old independent driver always builds against the baseline nonnegative
        # implementation, or the explicit reviewed capped reference.
        if got!=expected:raise ValueError('baseline oracle diverged')
        names=('report','calibrate') if case=='air' else (case,)
        obtained=[];images={};locks=[]
        for name in names:
            main=next(f for f in nr.Parser((old/(name+'.nr')).read_text()).program() if f.id==0)
            p=new/(name+'.nr')
            p.write_text(p.read_text()+'\n'+re.sub(r'\$([0-9]+)',lambda m:'slot'+m[1],nr.fmtfn(main))+'\n')
            project=name+'.nproj'
            cli(new,'lock',project,'--ownership','checked')
            lock=new/(name+'.nlock')
            locks.append(S(lock.name,context=lock.read_text()))
            packed=new/'app.nb';exe=new/'app'
            cli(new,'pack',project,'--ownership','checked','-o',packed)
            pair=[]
            for source in (project,packed):
                cli(new,'build',source,'--ownership','checked','-O2','-o',exe)
                pair.append((exe.read_bytes(),list(map(int,cross.command(new,exe).split()))))
            if pair[0]!=pair[1]:raise ValueError('source/packed app mismatch')
            obtained.extend(pair[0][1]);images[name]={'bytes':len(pair[0][0]),'sha256':cross.sha(pair[0][0])}
        if expected!=obtained:raise ValueError('new std oracle mismatch: '+case)
        return {'scalar_outputs':len(obtained),'output_sha256':cross.sha(cross.json_text(obtained)),'source_packed_images':images}, tuple(locks)

def augment(packet,**extra):
    return cross.json_text({**json.loads(packet),**extra})

def measure(encoders):
    baseline=json.loads((ROOT/'benchmarks/cross-language-ai/verification.json').read_bytes())
    named=json.loads((ROOT/'benchmarks/readable-source/verification.json').read_bytes())
    dependencies=tuple(S('std-v2/'+p.name,context=p.read_text()) for p in sorted(LIBRARY.iterdir()) if p.is_file())
    result={'scope':'Fixed contracts; local public tokenizers, no model usage. Built-in std is assumed present for each language under warm conditions. Niral still must declare its local pin. Separate checkout/signature and implementation-audit packets count exact lock(s) and all vendored sources; prior other languages have no project-owned dependency lock in these fixtures. No runtime-speed claim.',
            'parent':PARENT,'tokenizer':{'version':importlib.metadata.version('tiktoken'),'encodings':[e.name for e in encoders]},
            'compact_card_policy':'Same real application, pins, instructions and file regions; alternative concise syntax/API note covering used constructs. Both verbose and compact cards are retained, not selected retrospectively per case.',
            'old_receipt_sha256':cross.sha((ROOT/'benchmarks/cross-language-ai/verification.json').read_bytes()),
            'named_receipt_sha256':cross.sha((ROOT/'benchmarks/readable-source/verification.json').read_bytes()),'cases':{}}
    for case,files in REWRITES.items():
        fixed_result,locks=fixed(case)
        if case=='air':fixed_result['capped_reference_edit']=fixed(case,10)[0]
        old_variant=cross.packets(case,'Niral',CASES[case],OLD_NAMED[case])
        old_numeric=cross.packets(case,'Niral',CASES[case])
        row=baseline['cases'][case]['languages']['Niral']
        if {k:cross.sha(v) for k,v in old_numeric.items()}!=row['packet_sha256']:raise ValueError('old fixed source changed')
        new=cross.packets(case,'Niral',CASES[case],files)
        cold=cross.packets(case,'Niral',CASES[case],files+locks)
        audit=cross.packets(case,'Niral',CASES[case],files+locks+dependencies)
        # Standard implementation bodies are shared fixed dependencies, not counted
        # as authorable task roles. An API card supplies just signatures/contracts
        # actually used, even though every library function is included in native builds.
        packets={'code_only': '\n'.join(cross.file_text(f) for f in files if f.path.endswith('.nr')),
                 'source_including_pins':new['source'],'source_with_lock':cold['source'],
                 'whole_warm':new['whole'],'whole_warm_with_cards':augment(new['whole'],language_card=CARD,stdlib_api=API[case]),
                 'whole_warm_compact_cards':augment(new['whole'],language_card=COMPACT_CARD,stdlib_api=COMPACT_API[case]),
                 'whole_checkout_compact_cards':augment(cold['whole'],language_card=COMPACT_CARD,stdlib_api=COMPACT_API[case]),
                 'whole_checkout_with_cards':augment(cold['whole'],language_card=CARD,stdlib_api=API[case]),
                 'whole_vendor_audit_with_cards':augment(audit['whole'],language_card=CARD,stdlib_api=API[case]),
                 'targeted_warm_with_cards':augment(new['targeted'],language_card=CARD,stdlib_api=API[case])}
        counts={}
        for e in encoders:
            count=lambda text:len(e.encode_ordinary(text))
            orig=row['counts'][e.name]
            if count(old_variant['whole'])!=named['cases'][case]['counts'][e.name]['named']['whole']:raise ValueError('prior named baseline changed')
            counts[e.name]={**{k:count(v) for k,v in packets.items()},
                           'previous_named_code_only':count('\n'.join(cross.file_text(f) for f in OLD_NAMED[case] if f.path.endswith('.nr'))),
                           'previous_numeric_code_only':count('\n'.join(cross.file_text(f) for f in CASES[case]['programs']['Niral'] if f.path.endswith('.nr'))),
                           'previous_niral_numeric':orig,
                           'previous_niral_named':named['cases'][case]['counts'][e.name]['named'],
                           'other_languages':{lang:data['counts'][e.name] for lang,data in baseline['cases'][case]['languages'].items() if lang!='Niral'}}
        result['cases'][case]={'verification':fixed_result,'counts':counts,'packet_sha256':{k:cross.sha(v) for k,v in packets.items()},
                              'app_source_hashes':{f.path:cross.sha(cross.file_text(f)) for f in files},
                              'lock_hashes':{f.path:cross.sha(cross.file_text(f)) for f in locks}}
        print(case,'verified',fixed_result['scalar_outputs'],'outputs',file=sys.stderr,flush=True)
    for e in encoders:
        rows=[c['counts'][e.name] for c in result['cases'].values()]
        result.setdefault('totals',{})[e.name]={k:sum(row[k] for row in rows) for k in rows[0] if isinstance(rows[0][k],int)}
        result['totals'][e.name]['prior_other_language_whole']={lang:sum(row['other_languages'][lang]['whole'] for row in rows) for lang in rows[0]['other_languages']}
    independent=ROOT/'packages/sequence.nproj'
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        app=cli(d,'run',independent,'--ownership','checked')
        if app!='2\n1\n10\n6\n17\n':raise ValueError('independent app')
        embedded=cli(d,'test',independent,'--ownership','checked').splitlines()[-1]
        if embedded!='13/13 passed':raise ValueError('stdlib tests')
        if cli(d,'run',independent,'--backend','c','--ownership','checked')!=app:raise ValueError('independent C mismatch')
    result['independent_application']={'stdout':app.splitlines(),'embedded_tests':embedded,'native_matches_c':True}
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    import tiktoken
    result=measure([tiktoken.get_encoding(n) for n in ('o200k_base','cl100k_base')])
    with tempfile.TemporaryDirectory() as t:
        old=Path(t)/'controls.json'
        common=runpy.run_path(str(ROOT/'benchmarks/checked-ownership/verify.py'))
        common['verify'](args.baseline,old,PARENT,FRONTEND)
        result['historical_controls']=json.loads(old.read_bytes())
    args.output.write_text(json.dumps(result,indent=2)+'\n')

if __name__=='__main__':main()
