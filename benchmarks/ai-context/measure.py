#!/usr/bin/env python3
"""Matched compact input packets and independent snapshot/compiled checks."""
from __future__ import annotations
import argparse
import base64
import importlib.metadata
import importlib.util
import json
from pathlib import Path
import runpy
import shutil
import sys
import tempfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'benchmarks/cross-language-ai'),str(ROOT/'benchmarks/stdlib-v02')]
import niral as nr
import ai_context as ac
import compare as cross
# Use the exact previous fixtures and independent verifier, not rewritten tasks.
spec=importlib.util.spec_from_file_location('context_stdlib_compare',ROOT/'benchmarks/stdlib-v02/compare.py')
std=importlib.util.module_from_spec(spec);spec.loader.exec_module(std)

PARENT='5d14fefe35114b9c3f9bb117372e679571dec2cf'
FRONTEND='561a16664bd3d05b6f9ab95ba569ae5e8559a5f698465e04e326b09a69643a2c'
TARGETS={'search':('app.first.i',),'signal':('app.rolling',),'air':('math.nonnegative',)}
INCLUDE={'search':('app.bound.i',),'signal':('app.clip',),'air':()}


def header(case,lang):
    return f'Language {lang}\nTask: {case["task"]}\nContract: {case["contract"]}\n{cross.COMMON}\n'


def plain_packet(case,lang,focused=False,catalog=False):
    """Same compact file envelope and same selected roles in every language."""
    files=case['programs'][lang]
    included=set(case['target_roles'])|{'context'}
    # A content digest costs tokens for all languages; no privileged Niral oracle.
    snapshot=cross.sha(cross.json_text({f.path:cross.sha(cross.file_text(f)) for f in files}))
    text=header(case,lang)+'snapshot='+snapshot+'\n'
    if catalog:
        text+='catalog\n'+''.join(f.path+':'+','.join(role for role,_ in f.regions if role!='context')+'\n' for f in files)
    for f in files:
        text+='file '+f.path+'\n'
        text+='\n'.join(s for role,s in f.regions if not focused or role in included)
    return text


def restore_and_pack(ctx,folder):
    """Verify exact-input export, portable digest and ordinary packed equality."""
    packet=ctx.exact()
    recovered={}
    for name,payload in packet['inputs'].items():
        raw=base64.b64decode(payload,validate=True)
        if ac.digest(raw)!=packet['file_sha256'][name]:raise ValueError('exact export hash mismatch')
        p=folder/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
        recovered[name]=raw
    if recovered!={p.relative_to(ctx.root).as_posix():v for p,v in ctx.inputs.items()}:
        raise ValueError('input export not exact')
    roots=[x[0] for x in ctx.root_entries]
    reloaded=ac.Context(nr,[folder/name for name in roots],ctx.ownership)
    if reloaded.snapshot_sha!=ctx.snapshot_sha:raise ValueError('snapshot not relocatable')
    if reloaded.packet('whole',set(),'interface')['text']!=ctx.packet('whole',set(),'interface')['text']:
        raise ValueError('context not deterministic on relocation')
    hashes={}
    for name in roots:
        a,b=folder/'original.nb',folder/'relocated.nb'
        std.cli(ctx.root,'pack',name,'--ownership',ctx.ownership,'-o',a)
        std.cli(folder,'pack',name,'--ownership',ctx.ownership,'-o',b)
        if a.read_bytes()!=b.read_bytes():raise ValueError('reconstructed input changed packed AST')
        hashes[name]=ac.digest(a.read_bytes())
    return {'file_count':len(recovered),'snapshot_sha256':ctx.snapshot_sha,'packed_sha256':hashes}


def audit_text(ctx):
    # Full original text, not base64 or omitted lock/manifest/vendor bodies.
    lines=[]
    for path,data in sorted(ctx.inputs.items()):
        try:s=data.decode('utf8')
        except UnicodeError:s='binary(base64) '+base64.b64encode(data).decode('ascii')
        lines.append('file '+path.relative_to(ctx.root).as_posix()+'\n'+s)
    return '\n'.join(lines)


def case_packets(case):
    spec=std.REWRITES[case]
    roots=('report.nproj','calibrate.nproj') if case=='air' else (case+'.nproj',)
    with tempfile.TemporaryDirectory(prefix='niral-ctx-fixed-') as t:
        folder=Path(t);original=folder/'original';original.mkdir()
        std.materialize(spec,original)
        shutil.copytree(std.LIBRARY,original/'std-v2')
        for root in roots:std.cli(original,'lock',root,'--ownership','checked')
        ctx=ac.Context(nr,[original/root for root in roots],'checked')
        target,include=ctx.targets(TARGETS[case]),ctx.targets(INCLUDE[case])
        task=header(cross.CASES[case],'Niral')
        whole=ctx.packet('whole',target,'interface',True,include)
        focused=ctx.packet('focused',target,'interface',True,include)
        catalog=ctx.packet('catalog',set(),'interface',False)
        detailed=ctx.packet('whole',target,'source',True,include)
        # Assert that concrete app roles match the original benchmark's
        # meaningful region selection, not a narrower hidden target oracle.
        actual={key for key in ctx.select('focused',target,'interface',include)[0] if not ctx.units[key[0]].package}
        expected=set()
        selected=set(cross.CASES[case]['target_roles'])
        for file in spec:
            if not file.path.endswith('.nr'):continue
            name=next(u.name for u in ctx.units.values() if u.file==file.path)
            src=ctx.units[name].src
            for role,text in file.regions:
                if role in selected:
                    # Each authored region's exact declarations are matched to
                    # source spans in the validated local parser.
                    a=src.index(text);b=a+len(text)
                    expected.update((name,lid) for lid,f in ctx.units[name].fs.items() if a<=f.span[0] and f.span[1]<=b)
        if actual!=expected:raise ValueError(f'actual focused app scope differs from fixed semantic roles: {case}, {actual}, {expected}')
        packet={'whole_full':task+whole['text'],'focused_full':task+focused['text'],
                'focused_plus_catalog':task+catalog['text']+focused['text'],
                'whole_model':task+whole['model_text'],'focused_model':task+focused['model_text'],
                'focused_model_plus_catalog':task+catalog['model_text']+focused['model_text'],
                'whole_no_syntax_card':task+ctx.packet('whole',target,'interface',False,include)['text'],
                'focused_no_syntax_card':task+ctx.packet('focused',target,'interface',False,include)['text'],
                'full_library_source':task+detailed['text'],
                'exact_raw_vendor_audit':task+'snapshot='+ctx.snapshot_sha+'\n'+audit_text(ctx)}
        result={'roundtrip':restore_and_pack(ctx,folder/'recovered'),
                'whole_body_modules':[u['name'] for u in whole['units'] if 'source' in u],
                'focused_application_ids':ctx.labels(actual),
                'summarized_apis':[u['name']+'.'+a['family'] for u in focused['units'] for a in u['apis']],
                'package_sources_explicit_in_audit':all(any(p.endswith('/'+n) for p in ctx.file_hashes) for n in ('seq.nr','num.nr','arrays.nr','numbers.nr'))}
    # Execute prior independently generated drivers using identical std sources.
    result['oracle']=std.fixed(case)[0]
    if case=='air':result['capped_reference_edit']=std.fixed(case,10)[0]
    return packet,result


def broader(encoders):
    """Separate two-consumer package fixture with a genuinely unknown API."""
    with tempfile.TemporaryDirectory(prefix='niral-ctx-broad-') as t:
        d=Path(t);p=d/'original';shutil.copytree(ROOT/'packages',p)
        # Existing projects both use root name "app"; give the two root modules
        # distinct logical names for a combined context. Actual source/pins/locks
        # stay identical, and the baseline consumer outputs are rechecked.
        for root in ('report','lookup'):
            f=p/(root+'.nproj');obj=json.loads(f.read_text())
            obj['modules'][root]=obj['modules'].pop('app')
            f.write_text(json.dumps(obj,separators=(',',':')))
        ctx=ac.Context(nr,[p/'report.nproj',p/'lookup.nproj'],'checked')
        targets=ctx.targets(['readings.count_at_least_sorted'])
        focused=ctx.packet('focused',targets,'interface')
        whole=ctx.packet('whole',targets,'interface')
        sources=[u for u in focused['units'] if 'source' in u]
        if any(u['apis'] for u in focused['units']):raise ValueError('unreviewed package got summary')
        if not {'report','lookup','readings'} <= {u['name'] for u in sources}:raise ValueError('missing shared consumer')
        expected={'report':'2\n3\n80\n91\n','lookup':'1\n3\n4\n-1\n'}
        for root,v in expected.items():
            if std.cli(p,'run',root+'.nproj','--ownership','checked')!=v:raise ValueError('broader fixture wrong results')
        packet={'whole':whole['text'],'focused':focused['text'],'whole_model':whole['model_text'],'focused_model':focused['model_text'],'raw_all':audit_text(ctx)}
        return {'description':'Independent telemetry 1.0/std0.1 two consumers, distinct root identities, no trusted summary.',
                'outputs':{k:v.splitlines() for k,v in expected.items()},'roundtrip':restore_and_pack(ctx,d/'recovered'),
                'affected':focused['affected'],'affected_tests':focused['affected_tests'],
                'body_modules':[u['name'] for u in sources],
                'counts':{e.name:{k:len(e.encode_ordinary(v)) for k,v in packet.items()} for e in encoders}}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',type=Path);p.add_argument('--output',type=Path)
    a=p.parse_args()
    import tiktoken
    encoders=[tiktoken.get_encoding(n) for n in ('o200k_base','cl100k_base')]
    previous=json.loads((ROOT/'benchmarks/stdlib-v02/verification.json').read_bytes())
    result={'scope':'Exact local public tokenizer packets and deterministic checked behaviors. No model calls or billed usage. Other languages receive the identical compact file envelope, target roles and content-hash overhead. Familiar std APIs assumed for other languages; Niral includes complete card, reviewed called contracts, project topology and exact snapshot digest. Audit counts include all vendor/lock bytes. The model payload separates machine-only snapshot and concrete-ID provenance; host must keep exact JSON and enforce snapshot guard. Full transport-text counts are retained separately.',
            'parent':PARENT,'tokenizer':{'version':importlib.metadata.version('tiktoken'),'encodings':[e.name for e in encoders]},
            'previous_receipt_sha256':ac.digest((ROOT/'benchmarks/stdlib-v02/verification.json').read_bytes()),'cases':{}}
    for case in std.REWRITES:
        packets,evidence=case_packets(case)
        counts={}
        for e in encoders:
            count=lambda v:len(e.encode_ordinary(v))
            new={k:count(v) for k,v in packets.items()}
            prior=previous['cases'][case]['counts'][e.name]
            # Preserve full prior receipt row below rather than select a favorable baseline.
            others={lang:{'whole':count(plain_packet(cross.CASES[case],lang)),
                          'focused':count(plain_packet(cross.CASES[case],lang,True)),
                          'focused_plus_catalog':count(plain_packet(cross.CASES[case],lang,True,True))}
                    for lang in cross.LANGUAGES}
            counts[e.name]={'compact':new,'auto_full':min(new['whole_full'],new['focused_full']),
                            'auto_model':min(new['whole_model'],new['focused_model']),
                            'matched_plain_originals':others,'previous_std_receipt':prior}
        result['cases'][case]={'evidence':evidence,'counts':counts,'packet_sha256':{k:ac.digest(v) for k,v in packets.items()}}
        print(case,counts['o200k_base']['compact'],file=sys.stderr,flush=True)
    result['broader']=broader(encoders)
    if a.baseline:
        helper=runpy.run_path(str(ROOT/'benchmarks/checked-ownership/verify.py'))
        with tempfile.TemporaryDirectory() as t:
            out=Path(t)/'controls.json'
            helper['verify'](a.baseline,out,PARENT,FRONTEND)
            result['historical_controls']=json.loads(out.read_bytes())
    data=json.dumps(result,indent=2)+'\n'
    if a.output:a.output.write_text(data)
    print(data,end='')

if __name__=='__main__':main()
