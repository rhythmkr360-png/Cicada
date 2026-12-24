#!/usr/bin/env python3
"""Matched literal-only context edits, exact guard, and charged fallback."""
from pathlib import Path
import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[2];B=ROOT/'benchmarks'
sys.path.insert(0,str(ROOT))
import ai_context as ac
import niral as nr
def mod(name,path):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
guide=mod('literal_prior_guide',B/'compact-guide/measure.py')
body=mod('literal_prior_body',B/'compact-body/verify.py')
trans=mod('literal_prior_transforms',B/'array-transforms/verify.py')
s=guide.s;frag=s.frag;m=guide.m;w=guide.w;a=guide.a
ENC=a.ENC
PARENT='05c8e3199ec99281248ac30860a680ab29e70f8b'
def sha(x):return hashlib.sha256(x.encode() if isinstance(x,str) else x).hexdigest()
def canon(x):return json.dumps(x,separators=(',',':'))
def cli(compiler,d,*args,ok=True):
    got=subprocess.run([sys.executable,compiler/'cicada.py',*map(str,args)],cwd=d,capture_output=True,timeout=90)
    if (got.returncode==0)!=ok:raise ValueError((args,got.returncode,got.stderr.decode()))
    return got.stdout
def cost(enc,prompt,reply):
    i=len(enc.encode_ordinary(prompt));o=len(enc.encode_ordinary(reply))
    return {'input':i,'output':o,'total':i+o}

def task(parent,d,roots,target,include,header,ending,pair,file,expected,literal=True):
    root=roots[0];extra=[v for r in roots[1:] for v in ('--also',r)]
    flags=['ai-context',root,'--ownership','checked','--json','--model-payload',*extra]
    sel=['--target',target];inc=[v for x in include for v in ('--include',x)]
    prior={};view={};all_modes=('whole','focused','slice','catalog','slice-catalog','cold_whole')
    for mode in all_modes:
        selected=mode not in ('catalog','slice-catalog','cold_whole')
        args=flags+['--mode','whole' if mode=='cold_whole' else mode]+(sel if selected else [])+(inc if selected and mode!='slice' else [])
        q=json.loads(cli(parent,d,*args));same=json.loads(cli(ROOT,d,*args))
        if q!=same:raise ValueError(('legacy packet changed',root,mode))
        prior[mode]=q
    q=json.loads(cli(ROOT,d,*flags,'--mode','literal',*sel))
    target_meta=q['targets'][0];snapshot=q['snapshot_sha256']
    assert target_meta==prior['slice']['targets'][0] and snapshot==prior['slice']['snapshot_sha256']
    assert q['literal_only']
    reply=canon(list(pair));orig=(d/file).read_text()
    host={'file':root,'target':target,'also':roots[1:],'ownership':'checked','expect_context':snapshot,'expect':target_meta['sha256']}
    # Actual prepared answer patch via CLI. Nonliteral tasks explicitly refuse
    # this mode and retrieve the parent-equivalent full dependency view.
    args=['patch',root,target,'--ownership','checked','--expect-context',snapshot,'--expect',target_meta['sha256'],
          '--replace',reply,*extra]
    cli(ROOT,d,*args,'--literal-only',ok=literal)
    if not literal:
        assert (d/file).read_text()==orig
        fallback=json.loads(cli(ROOT,d,*flags,'--mode','focused',*sel,*inc,'--expect-context',snapshot))
        assert fallback==prior['focused']
        cli(ROOT,d,*args)
    assert (d/file).read_text()==expected
    row={'literal_edit':literal,'snapshot_bound':True,'legacy_packets_equal_parent':True,'source_sha256':sha(orig),
         'after_sha256':sha(expected),'retained':q['slice']['retained_body_ids'],'summarized':q['slice']['summarized_ids'],
         'counts':{}}
    for enc in ENC:
        z=row['counts'][enc.name]={}
        for mode in ('whole','focused','slice'):
            z[mode]=cost(enc,header+prior[mode]['model_text']+ending,reply)
        z['literal']=cost(enc,header+q['model_text']+ending,reply) if literal else None
        disc=cost(enc,header+prior['slice-catalog']['model_text']+s.DISCOVERY,target)
        z['discovery']=disc
        cold=cost(enc,header+prior['cold_whole']['model_text']+
                  'Find the target; return JSON [target,[old,new]] (one exact token-aligned body replacement).\n',canon([target,list(pair)]))
        z['cold_whole_no_target']=cold
        z['parent_warm_adaptive']=min(z[mode]['total'] for mode in ('whole','focused','slice'))
        z['parent_cold_adaptive']=min(cold['total'],disc['total']+z['parent_warm_adaptive'])
        z['parent_cold_catalog_then_best']=disc['total']+z['parent_warm_adaptive']
        z['parent_cold_catalog_retained']=2*disc['total']+z['parent_warm_adaptive']
        if literal:
            k=z['literal']['total']
            z['literal_cold_catalog_then_edit']=disc['total']+k
            z['literal_cold_catalog_retained']=2*disc['total']+k
            z['new_warm_adaptive']=min(k,z['parent_warm_adaptive'])
            z['new_cold_adaptive']=min(cold['total'],disc['total']+z['new_warm_adaptive'])
        # A distinct failed/inadequate retrieval counts its full prompt and
        # the actual scripted fallback request, then the original full edit.
        f=cost(enc,header+q['model_text']+ending,s.FALLBACK)
        z['literal_fallback_request']=f
        z['literal_then_focused_fallback']=f['total']+z['focused']['total']
        z['literal_cold_then_focused_fallback']=disc['total']+z['literal_then_focused_fallback']
        z['literal_cold_then_focused_retained_catalog']=2*disc['total']+z['literal_then_focused_fallback']
        z['literal_then_focused_retained_history']=2*f['total']+z['focused']['total']
        z['literal_cold_then_focused_retained_history']=3*disc['total']+2*f['total']+z['focused']['total']
        z['host_selector_tokens']=len(enc.encode_ordinary(canon(host)))
    return row

def standalone(parent,out,name,src,target,filename,header,ending,pair,driver,want,expect=None):
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);p=d/filename;p.write_text(src);edit=src.replace(*pair)
        r=task(parent,d,[filename],target,[],header,ending,pair,filename,edit)
        p.write_text(edit+driver)
        r['oracle']=m.native(d,p,want,opts=('2',))
        old=m.native(d,p,want,parent,opts=('2',))
        assert old==r['oracle']
        if expect:
            assert r['oracle']['packed']==expect['wire'] and r['oracle']['images']['-O2']==expect['native']['-O2']
        out[name]=r;print(name,'verified',flush=True)

def literal_tasks(parent,out):
    instruction='\nReturn JSON [old,new] for one exact unique-fragment replacement.\n'
    meter='Language: Cicada\nTask: Change the meter demand threshold from 750 to 700. Leave all other behavior and report fields unchanged.\n'
    meter_old=json.loads((B/'compact-body/verification.json').read_bytes())
    for variant in ('previous','combined','combined_minified'):
        src=body.sources()[variant]
        standalone(parent,out,'meter_'+variant,src,'0','meter.cicada',meter,instruction,('limit:=750','limit:=700'),'',
                   body.oracle(700),meter_old['meter'][variant]['evidence']['700'])
    for variant,src in (('previous',body.REPORT_OLD),('compact',body.REPORT_NEW)):
        header='Language: Cicada\nTask: '+meter_old['report']['task']+'\n'
        data=body.samples();want=''.join(f'{q}\n' for v in data for q in body.expected(v,14)).encode()
        standalone(parent,out,'sensor_'+variant,src,'report','report.cicada',header,instruction,('cut:=12','cut:=14'),
                   body.drivers['driver'](data,'Cicada'),want)
    for name,fixture,cut,root in (('ledger',a,5,'array-queries'),('alert',a,2,'array-queries'),
                                 ('rank',trans,3,'array-transforms'),('catalog',trans,4,'array-transforms')):
        record=json.loads((B/root/'verification.json').read_bytes())[name]
        for variant in ('explicit','queries'):
            old=record['versions'][variant];data=fixture.samples()
            want=''.join(f'{x}\n' for v in data for x in fixture.oracle(name,cut,v)).encode()
            standalone(parent,out,name+'_'+variant,old['source'],'report','report.cicada',
                 'Language: Cicada\nTask: '+record['task']+'\n',
                 '\nReturn a JSON [old,new] exact unique-fragment replacement.\n',
                 old['exact_edit'],a.driver(data,'Cicada'),want,old['evidence']['after'])
    standalone(parent,out,'window',w.NEW_WINDOW,'report','report.nr','Language: Niral\nTask: '+w.W_TASK+'\n',
               m.INSTR,('40','45'),w.driver('Niral'),w.expected(True))
    standalone(parent,out,'rows',m.NEW_ROWS,'report','rows.nr','Language: Niral\nTask: '+m.ROW_TASK+'\n',
               m.INSTR,('40','45'),m.row_driver(True,'Niral'),m.expected_rows(True).encode())

def fallback_tasks(parent,out):
    receipt=json.loads((B/'edit-slices/verification.json').read_bytes())
    for key in frag.TASKS:
        spec=s.prior.REWRITE[key];role=s.CASES[key]['target'];pair=frag.PATCHES[key]['Niral']
        path,_,_,updated=frag.exact_edit(spec,role,pair);target=frag.TARGETS[key]
        roots=['report.nproj','calibrate.nproj'] if key=='air' else [key+'.nproj']
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);h=list(frag.drivers(key,d));base=d/'base';base.mkdir();s.std.materialize(spec,base);shutil.copytree(s.std.LIBRARY,base/'std-v2')
            for root in roots:cli(parent,base,'lock',root,'--ownership','checked')
            r=task(parent,base,roots,target,frag.ctxb.INCLUDE[key],frag.header(key,'Niral'),s.INSTRUCTION,pair,path,frag.filetext(updated,path),False)
            oracle=frag.niral_run(base,key,h,True);assert oracle==receipt['cases'][key]['Niral']['oracle']['slice_patch']
            r['oracle']=oracle;out[key]=r
            print(key,'fallback verified',flush=True)

def main():
    p=argparse.ArgumentParser();p.add_argument('--baseline',required=True,type=Path);p.add_argument('--output',required=True,type=Path)
    args=p.parse_args();out={};literal_tasks(args.baseline.resolve(),out);fallback_tasks(args.baseline.resolve(),out)
    result={'parent':PARENT,'tokenizer':importlib.metadata.version('tiktoken'),
            'method':'Exact old compact whole/focused/slice/catalog packets retrieved from pinned parent and required equal current legacy packets. Literal scope explicitly selected only for scalar tasks; exact guarded fragment edit, then full native/packed oracle compared to parent compiler or previous artifact. Broad edits deliberately attempt literal guard (must fail) and then retrieve full focused context and apply exact edit. All model-visible prompts and successful scripted reference replies counted; prior catalog selection, fallback requests, full follow-up task and retained catalog history charged. Adaptive minima compare sufficient explicit views; no inference, billing, automatic target selection or proof that omitted bodies are unnecessary for arbitrary tasks. No hidden task-dependent edits to source.',
            'tasks':out}
    args.output.write_text(json.dumps(result,indent=2)+'\n')
    for k,row in out.items():
        v=row['counts']['o200k_base'];print(k,v['parent_warm_adaptive'],v['new_warm_adaptive'] if row['literal_edit'] else 'fallback',
              v['parent_cold_adaptive'],v.get('new_cold_adaptive'),v['literal_cold_then_focused_fallback'])
if __name__=='__main__':main()
