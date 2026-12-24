#!/usr/bin/env python3
"""Measure actual model envelopes on fixed editing tasks; not model inference."""
from pathlib import Path
import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import shutil
import sys
import tempfile
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import ai_context as ac
import niral as nr

def mod(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

B=ROOT/'benchmarks'
s=mod('guideslices',B/'edit-slices/measure.py');frag=s.frag
w=mod('guidewindows',B/'rolling-windows/measure.py');m=w.m
a=mod('guidequeries',B/'array-queries/verify.py')
ENC=a.ENC
OLD=json.loads((B/'edit-slices/verification.json').read_bytes())
ARRAY=json.loads((B/'array-queries/verification.json').read_bytes())
def sha(x):return hashlib.sha256(x.encode() if isinstance(x,str) else x).hexdigest()
def canon(x):return json.dumps(x,separators=(',',':'))
def cost(enc,q,a):
    i=len(enc.encode_ordinary(q));o=len(enc.encode_ordinary(a))
    return {'input':i,'output':o,'total':i+o}

def trial(directory,roots,target,include,task,ending,pair,oldfile,edited):
    ctx=ac.Context(nr,[directory/r for r in roots],'checked')
    ids=ctx.targets([target]);related=ctx.targets(include);reply=canon(list(pair))
    catalog=ctx.packet('slice-catalog',set(),'interface',False)['model_text']
    views={};packets={}
    for guide in ('full','compact'):
        packets[guide]={}
        views[guide]={}
        for k,mode,sel,inc in (('whole','whole',ids,related),('focused','focused',ids,related),
                               ('slice','slice',ids,set()),('cold_whole','whole',set(),set())):
            q=ctx.packet(mode,sel,'interface',True,inc,guide)
            packets[guide][k]=q;views[guide][k]=q['model_text']
            if guide=='compact':
                assert {key:v for key,v in q.items() if key!='model_text'}=={key:v for key,v in packets['full'][k].items() if key!='model_text'}
    cold_tail='Find the target; return JSON [target,[old,new]] (one exact token-aligned body replacement).\n'
    row={'checked_patch':True,'before':sha((directory/oldfile).read_bytes()),'after':sha(edited),'counts':{}}
    host={'file':roots[0],'target':target,'also':list(roots[1:]),'ownership':'checked','expect_context':ctx.snapshot_sha,
          'expect':packets['compact']['slice']['targets'][0]['sha256']}
    for enc in ENC:
        n=enc.name;result=row['counts'][n]={}
        discover=cost(enc,task+catalog+s.DISCOVERY,target)
        result['host_only_selector_tokens']=len(enc.encode_ordinary(canon(host)))
        result['discovery']=discover
        for g,v in views.items():
            z=result[g]={k:cost(enc,task+view+ending,reply) for k,view in v.items() if k!='cold_whole'}
            whole=packets[g]['whole']
            guide=(ac.model_card(whole) if g=='full' else ac.compact_guide.render(whole,nr.Parser,ac.model_card,ac.OWNERSHIP))
            z['whole_guide_alone']=len(enc.encode_ordinary(guide))  # non-additive BPE boundaries
            z['cold_whole_no_target']=cost(enc,task+v['cold_whole']+cold_tail,canon([target,list(pair)]))
            z['cold_slice_separate']=discover['total']+z['slice']['total']
            z['cold_slice_retained_history']=z['cold_slice_separate']+discover['total']
            ask=cost(enc,task+v['slice']+ending,s.FALLBACK)
            # The fallback deliberately retrieves the FULL guide with the
            # focused/whole source; both requests and both responses charged.
            for scope in ('focused','whole'):
                z['cold_then_full_'+scope]=discover['total']+ask['total']+result['full'][scope]['total']
    # CLI is authoritative; JSON envelope is host-side, hashes not in prompt.
    flags=['--ownership','checked','--json','--mode','slice','--target',target,'--model-payload',*(x for r in roots[1:] for x in ('--also',r))]
    q=json.loads(s.std.cli(directory,'ai-context',roots[0],*flags))
    assert canon(q)==canon(packets['compact']['slice'])
    full=json.loads(s.std.cli(directory,'ai-context',roots[0],*flags,'--guide','full','--expect-context',q['snapshot_sha256']))
    assert canon(full)==canon(packets['full']['slice'])
    s.std.cli(directory,'patch',roots[0],target,'--ownership','checked','--expect-context',ctx.snapshot_sha,
              '--expect',host['expect'],'--replace',reply,*(x for r in roots[1:] for x in ('--also',r)))
    assert (directory/oldfile).read_text()==edited
    return row

def arrays(out):
    transform=mod('guidetransforms',B/'array-transforms/verify.py')
    transform_receipt=json.loads((B/'array-transforms/verification.json').read_bytes())
    for name,fixture,cut,source in (('ledger',a,5,ARRAY),('alert',a,2,ARRAY),
                                     ('rank',transform,3,transform_receipt),('catalog',transform,4,transform_receipt)):
        spec=source[name]
        for key in ('explicit','queries'):
            old=spec['versions'][key];src=old['source'];pair=old['exact_edit'];pname='report.cicada'
            header='Language: Cicada\nTask: '+spec['task']+'\n'
            ending='\nReturn a JSON [old,new] exact unique-fragment replacement.\n'
            with tempfile.TemporaryDirectory() as tmp:
                d=Path(tmp);(d/pname).write_text(src);edited=src.replace(*pair)
                r=trial(d,[pname],'report',[],header,ending,pair,pname,edited)
                for e in ENC:
                    for mode in ('whole','focused','slice'):
                        assert r['counts'][e.name]['full'][mode]['total']==old['counts'][e.name]['compiler_context'][mode]['complete']
                data=fixture.samples();want=(''.join(f'{x}\n' for v in data for x in fixture.oracle(name,cut,v))).encode()
                got=a.build(d,edited+a.driver(data,'Cicada'),want,'2')
                assert got['wire']==old['evidence']['after']['wire'] and got['native']['-O2']==old['evidence']['after']['native']['-O2']
                r['oracle']=got;out[name+'_'+key]=r

def standalone(out,name,src,filename,target,task,pair,driver,expected):
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);p=d/filename;p.write_text(src);edited=src.replace(*pair)
        r=trial(d,[filename],target,[],'Language: Niral\nTask: '+task+'\n',m.INSTR,pair,filename,edited)
        p.write_text(edited+driver)
        r['oracle']=m.native(d,p,expected,opts=('2',))
        out[name]=r

def projects(out):
    for key in s.frag.TASKS:
        spec=s.prior.REWRITE[key];role=s.CASES[key]['target'];pair=frag.PATCHES[key]['Niral']
        path,_,_,updated=frag.exact_edit(spec,role,pair);target=frag.TARGETS[key]
        roots=['report.nproj','calibrate.nproj'] if key=='air' else [key+'.nproj']
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);h=list(frag.drivers(key,d));base=d/'base';base.mkdir();s.std.materialize(spec,base);shutil.copytree(s.std.LIBRARY,base/'std-v2')
            for root in roots:s.std.cli(base,'lock',root,'--ownership','checked')
            r=trial(base,roots,target,frag.ctxb.INCLUDE[key],frag.header(key,'Niral'),s.INSTRUCTION,pair,path,frag.filetext(updated,path))
            oracle=frag.niral_run(base,key,h,True);old=OLD['cases'][key]['Niral']
            assert oracle==old['oracle']['slice_patch']
            for e in ENC:
                for mode in ('whole','focused','slice'):
                    assert r['counts'][e.name]['full'][mode]==old['counts'][e.name]['warm'][mode]
            r['oracle']=oracle;out[key]=r

def classifier(out):
    path='classifier.nr';src=':names\n'+'\n'.join(frag.classifier.NEW)+'\n'
    pair=('v[j]>v[best]','v[j]>=v[best]');edited=src.replace(*pair)
    task='Language: Niral\n'+frag.classifier.TASK.replace(' Return the entire replacement declaration.','')
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);p=d/path;p.write_text(src)
        r=trial(d,[path],'winner',[],task,s.INSTRUCTION,pair,path,edited)
        drv,want,ties=frag.classifier.generated(True);p.write_text(edited+drv+'\n')
        evidence=m.native(d,p,(''.join(f'{n}\n' for n in want)).encode(),opts=('2',))
        assert evidence['images']['-O2']==OLD['independent']['Niral']['oracle']['slice_patch']['native']
        r['oracle']=evidence;out['classifier']=r

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    out={};arrays(out)
    meter=(B/'rolling-windows/meter.nr').read_text().replace('argmax j in','top j in').replace('argmin j in','bottom j in')
    standalone(out,'meter',meter,'meter.nr','0',m.TASK,('750','700'),'',m.oracle.output(700))
    standalone(out,'window',w.NEW_WINDOW,'report.nr','report',w.W_TASK,('40','45'),w.driver('Niral'),w.expected(True))
    standalone(out,'rows',m.NEW_ROWS,'rows.nr','report',m.ROW_TASK,('40','45'),m.row_driver(True,'Niral'),m.expected_rows(True).encode())
    projects(out);classifier(out)
    result={'baseline':'2809059f016e40ca54676ecc484e74241e6b5133','tokenizer':importlib.metadata.version('tiktoken'),
            'method':'Unchanged historical task header, authored body, exact JSON edit and mode. Counts are complete input plus reference output; each discovery or explicit full-guide fallback charged separately, or catalog history re-sent where indicated. Host-only provenance separately counted. No model inference, accuracy, billing or timing claims. Verified actual snapshot-bound CLI edits, fallback/full provenance equality, exact modified source, native/packed oracle output. Catalog selection scripted, not a guess by a model. Source-only counts not treated as edit costs.','tasks':out}
    # Compare on both vocabularies; never count the shorter body alone.
    for r in out.values():
        for z in r['counts'].values():
            for mode in ('whole','focused','slice','cold_whole_no_target'):
                assert z['compact'][mode]['total']<=z['full'][mode]['total'],(mode,z)
    args.output.write_text(json.dumps(result,indent=2)+'\n')
    for k,r in out.items():
        z=r['counts']['o200k_base'];print(k,z['full']['whole']['total'],z['compact']['whole']['total'],z['full']['slice']['total'],z['compact']['slice']['total'])
if __name__=='__main__':main()
