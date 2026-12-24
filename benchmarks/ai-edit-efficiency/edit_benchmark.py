#!/usr/bin/env python3
"""Offline paired edit packets, authored grading and optional imported usage ledgers.

No inference SDK, credentials, model calls or automatic candidate execution.
Use only trusted candidate code: Niral executables are not a sandbox.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
import niral as nr
from fixtures import CASES, AIR, DEMO, heldout

CASE={c.key:c for c in CASES}
ARMS=('whole','targeted')
LIMITS={'max_calls':8,'max_output_tokens_per_call':2048,'max_total_output_tokens':4096}
CARD="""Edit Niral definitions. @ID(args)returnType=expression or {...}; arguments use $0,$1,...;
:= declares a local, $1= updates it, ^ returns, ?condition{...}:{...} branches, ~condition{...} loops.
i = signed wrapping i64, d = binary64, b = boolean, I/D/B = scalar arrays; l(array) gives length,
$0[index] accesses an element; f(array); releases it. @ID(...) calls; &ID defines a test.
Each module has LOCAL IDs; use file paths + local IDs for edits, never remapped global IDs.
Keep all signatures, ownership rules, imports, exports, other functions and tests unchanged.
Respond with exactly {"edits":[{"file":"relative/path.nr","id":1,"definition":"@1(i)i=..."}]}.
The provided source is a fixture copy; no arbitrary shell or network use. A reference test gate
checks the submitted definitions. Hidden tests are graded separately and never supplied as retry feedback.
Your trial budget is 8 calls, at most 2048 output tokens each and 4096 total output tokens."""
DEMO_STDOUT=b'42\n5050\n6\n144\n3\n'


def json_text(obj):
    return json.dumps(obj,sort_keys=True,ensure_ascii=True,separators=(',',':'))


def sha(data):
    if isinstance(data,str):data=data.encode('utf-8')
    return hashlib.sha256(data).hexdigest()


def source_files(case):
    if case.paths==(DEMO,):return {DEMO:(ROOT/'examples/demo.nr').read_bytes()}
    return {name:(ROOT/AIR/name).read_bytes() for name in case.paths}


def populate(case,folder):
    for name,data in source_files(case).items():
        p=folder/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)


def run_cli(folder,*args):
    try:
        p=subprocess.run([sys.executable,str(ROOT/'niral.py'),*map(str,args)],cwd=folder,
                         capture_output=True,timeout=12)
        return p.returncode,p.stdout.decode('utf-8','replace'),p.stderr.decode('utf-8','replace')
    except subprocess.TimeoutExpired:return 124,'','command exceeded 12 seconds'


def require_cli(folder,*args):
    rc,out,err=run_cli(folder,*args)
    if rc:raise RuntimeError(f'fixture command {args} failed ({rc}): {err}')
    return out


def canonical_files(case,folder):
    result=[]
    for name in case.paths:
        if name.endswith('.nr'):
            fs,_=nr.parse_bytes((folder/name).read_bytes())
            result.append('FILE '+name+'\n'+'\n'.join(nr.fmtfn(f) for f in fs))
    return '\n\n'.join(result)+'\n'


def topology(case,folder):
    return '\n'.join('FILE '+name+'\n'+json_text(json.loads((folder/name).read_bytes()))
                     for name in case.paths if not name.endswith('.nr'))


def packet(case,arm,folder):
    events=[dict(role='system',content=CARD),dict(role='user',content=case.task+
            '\nAvailable files: '+', '.join(case.paths)+
            ('\nModule descriptors (shared in both arms):\n'+topology(case,folder) if case.project else ''))]
    turns=[]
    steps=[]
    def tool(name,request,result):
        turns.append(len(events))
        events.append(dict(role='assistant',content=json_text({'request':request})))
        events.append(dict(role='tool',content=json_text({'tool':name,'result':result})))
        steps.append(name)
    full=lambda:canonical_files(case,folder)
    if arm=='whole':
        tool('full_read',{'files':list(case.paths)},full())
    elif case.key=='known_fibonacci':
        command=('edit-context',DEMO,'4','--tiny')
        tool('focused_retrieval',list(command),'FILE '+DEMO+'\n'+require_cli(folder,*command))
    elif case.key=='cold_shared_clamp':
        # Scripted cold lookup and conservative fallback: no model is credited
        # with discovering math.nonnegative. Preserve both consumers' contexts.
        command=('index','report.nproj','--query','shared reading normalizer','--limit','2','--tiny')
        tool('cold_search',list(command),require_cli(folder,*command))
        for project in case.project:
            command=('index',project,'--tiny')
            tool('index_fallback',list(command),require_cli(folder,*command))
        for project in case.project:
            command=('edit-context',project,'math.nonnegative','--tiny')
            tool('focused_retrieval',list(command),require_cli(folder,*command))
    else:
        # Deliberate broad negative control. Discovery overhead is charged before
        # the policy recognizes a whole-source edit is the sensible fallback.
        command=('index',DEMO,'--tiny')
        tool('index',list(command),require_cli(folder,*command))
        tool('full_fallback',{'files':list(case.paths)},full())
    return events,turns,steps


def apply_candidate(case,folder,candidate):
    """Exact allowlisted file+local-ID replacements, no edits to tests/metadata."""
    if not isinstance(candidate,dict) or set(candidate)!={'edits'} or not isinstance(candidate['edits'],list):
        raise ValueError('expected one edits array')
    edits=candidate['edits']; allowed=set(case.allowed); claimed=set()
    if len(edits)!=len(allowed):raise ValueError('wrong number of definitions')
    for e in edits:
        if not isinstance(e,dict) or set(e)!={'file','id','definition'}:raise ValueError('wrong edit schema')
        if not isinstance(e['file'],str) or type(e['id']) is not int or not isinstance(e['definition'],str):
            raise ValueError('wrong edit type')
        key=e['file'],e['id']
        if key not in allowed or key in claimed:raise ValueError('out-of-scope or duplicate edit')
        if len(e['definition'].encode())>32768:raise ValueError('candidate definition exceeds 32 KiB')
        claimed.add(key)
        path=folder/e['file']
        text=path.read_text();fs=nr.Parser(text).program()
        old=next(f for f in fs if f.id==e['id'])
        new=nr.replacement(old,None,e['definition'])
        if old.args!=new.args or old.ret!=new.ret or new.test:raise ValueError('signature changed')
        if new.body.op=='foreign' or any(n.op in ('foreign','sys','bytes','print') for n in nr.walk(new.body)):
            raise ValueError('candidate introduces effects outside these pure/numeric fixtures')
        # The scope allows only existing numeric/borrowed-array code. Avoid
        # recursive Fibonacci candidates before running the high-n holdout.
        if case.key=='known_fibonacci' and any(n.op=='call' and n.a[0]==4 for n in nr.walk(new.body)):
            raise ValueError('Fibonacci remains recursive')
        a,b=old.span
        path.write_text(text[:a]+nr.fmtfn(new)+text[b:])
    # Verify indirect recursion in the linked call graph, before executing.
    if case.key=='known_fibonacci':
        fs=nr.load(folder/DEMO)[0];index=nr.make_index(fs);prev=set();stack=list(index[4]['calls'])
        while stack:
            fid=stack.pop()
            if fid==4:raise ValueError('Fibonacci remains indirectly recursive')
            if fid not in prev:prev.add(fid);stack.extend(index[fid]['calls'])


def grade(case,candidate,public_only=False):
    """Trusted local code only, scratch copy, public and then hold-out gates."""
    with tempfile.TemporaryDirectory(prefix='niral-edit-grade-') as tmp:
        folder=Path(tmp);populate(case,folder)
        gate={'scope_and_signatures':False,'reference':False}
        if not public_only:gate.update(heldout=False,success=False)
        try:
            apply_candidate(case,folder,candidate)
            gate['scope_and_signatures']=True
        except (ValueError,nr.Error,RecursionError):
            gate['failure']='scope_signature_or_structure';return gate
        entries=case.project or (DEMO,)
        flags=('--ownership','checked') if case.project else ()
        # Reference: full old embedded suites and observable application outputs.
        stdout=(['10\n10\n','3\n'] if case.project else [DEMO_STDOUT.decode()])
        for entry,want in zip(entries,stdout):
            if run_cli(folder,'test',entry,*flags)[0] or run_cli(folder,'run',entry,*flags)[:2]!=(0,want):
                gate['failure']='reference';return gate
        gate['reference']=True
        if public_only:return gate
        for filename,tests in heldout(case).items():
            p=folder/filename;p.write_text(p.read_text()+'\n'+tests)
        for entry in entries:
            if run_cli(folder,'test',entry,*flags)[0]:
                gate['failure']='heldout';return gate
        gate['heldout']=gate['success']=True
        return gate


def tokens(enc,events):
    # Exact counts of the serialized text, not the hidden model chat framing.
    return len(enc.encode_ordinary(json_text(events)))


def count_plan(enc,events,turns,wrong,reference,bad_gate):
    # Cumulative full-history replay estimates; one-shot packet size is
    # separately measured. A scripted assistant request precedes each tool.
    retrieval=sum(tokens(enc,events[:i]) for i in turns)
    initial=tokens(enc,events)
    answer=dict(role='assistant',content=json_text(reference))
    failed=dict(role='assistant',content=json_text(wrong))
    # Feedback from public gates only: no hidden assertion, no expected answer.
    public_message=('Reference gate did not pass; revise the candidate.'
                    if not bad_gate['reference'] else
                    'Reference gate passed. Candidate requires separate hold-out grading; no retry feedback from held-out tests.')
    permitted_retry=not bad_gate['reference']
    prefix=events+[failed,dict(role='tool',content=public_message)]
    out={'initial_packet_tokens':initial,
         'scripted_retrieval_turn_input_replay_tokens':retrieval,
         'scripted_first_submission_input_replay_tokens':retrieval+initial,
         'scripted_request_and_authored_answer_tokens':sum(tokens(enc,[events[i]]) for i in turns)+tokens(enc,[answer]),
         'retry_feedback_available':permitted_retry}
    if permitted_retry:
        out['scripted_one_rejected_submission_then_revision_input_tokens']=retrieval+initial+tokens(enc,prefix)
        out['scripted_request_rejected_and_revised_answer_tokens']=out['scripted_request_and_authored_answer_tokens']+tokens(enc,[failed])
    return out


def build_manifest():
    """Materialize exact model-visible initial transcripts; no held-out data."""
    manifest={'format':1,'protocol':'niral-paired-edit-v1','budget':LIMITS,
              'grader_contract_sha256':sha((HERE/'fixtures.py').read_bytes()+Path(__file__).read_bytes()),
              'arms':{}}
    for case in CASES:
        with tempfile.TemporaryDirectory(prefix='niral-edit-packet-') as tmp:
            folder=Path(tmp);populate(case,folder)
            record={'source_sha256':{k:sha(v) for k,v in source_files(case).items()},
                    'task_sha256':sha(case.task),'arms':{}}
            for arm in ARMS:
                events,turns,steps=packet(case,arm,folder)
                record['arms'][arm]={'packet':events,'packet_sha256':sha(json_text(events)),
                                     'scripted_retrieval_turns':turns,'steps':steps}
            manifest['arms'][case.key]=record
    return manifest


def measure(manifest,encoders):
    results={}
    for case in CASES:
        correct={'edits':list(case.reference)}
        wrong={'edits':list(case.wrong)}
        good,bad=grade(case,correct),grade(case,wrong)
        if not good['success'] or bad['success']:raise RuntimeError(f'bad fixture: {case.key}: {good}, {bad}')
        row={'reference_authored_grade':good,'negative_authored_grade':bad,'arms':{}}
        for arm,p in manifest['arms'][case.key]['arms'].items():
            row['arms'][arm]={'packet_sha256':p['packet_sha256'],'steps':p['steps'],
                             'packet_utf8_bytes':len(json_text(p['packet']).encode()),
                             'counts':{e.name:count_plan(e,p['packet'],p['scripted_retrieval_turns'],wrong,correct,bad)
                                       for e in encoders}}
        results[case.key]=row
    return {'scope':'Offline tokenizer packet measurements and authored candidate graders, not AI performance or API billing.',
            'tokenizer':{'name':'tiktoken','version':importlib.metadata.version('tiktoken'),
                         'encodings':[e.name for e in encoders],'method':'encode_ordinary on canonical JSON UTF-8 text'},
            'manifest_sha256':sha(json_text(manifest)),'budget':LIMITS,'cases':results}


def strict_count(obj,key):
    n=obj.get(key)
    if type(n) is not int or n<0:raise ValueError(f'invalid usage count: {key}')
    return n


def import_ledger(manifest,ledger):
    """Import all paired attempts; never fabricate or infer provider usage.

    Provider-supplied usage is caller-attested. Imported candidates are local,
    trusted Niral code. Every actual submit is regraded, even unsuccessful ones.
    """
    if not isinstance(ledger,dict) or ledger.get('format')!=1 or ledger.get('manifest_sha256')!=sha(json_text(manifest)):
        raise ValueError('ledger must match the exact exported manifest')
    records=ledger.get('trials')
    if not isinstance(records,list) or not records:raise ValueError('at least one complete trial pair is required')
    repeats=ledger.get('planned_repeats')
    if type(repeats) is not int or not 1<=repeats<=1000:
        raise ValueError('planned_repeats must declare complete paired coverage')
    if len(records)!=repeats*len(CASE)*len(ARMS):
        raise ValueError('missing or extra trials; include both arms for every planned case/repeat')
    provenance=ledger.get('provenance')
    if provenance not in ('provider_usage_attested','offline_mock'):raise ValueError('declare provenance explicitly')
    pairs={};request_ids=set()
    for trial in records:
        casekey,arm,repeat=trial['case'],trial['arm'],trial['repeat']
        if casekey not in CASE or arm not in ARMS or type(repeat) is not int or not 1<=repeat<=repeats:raise ValueError('unknown trial identity')
        expected=manifest['arms'][casekey]['arms'][arm]['packet_sha256']
        if trial['packet_sha256']!=expected:raise ValueError('trial packet digest differs')
        settings=trial['settings']
        required={'provider','model','revision','reasoning_effort','temperature','seed','budget'}
        if not isinstance(settings,dict) or set(settings)!=required or settings['budget']!=LIMITS:
            raise ValueError('record all matched model settings and the fixed budget')
        if any(not isinstance(settings[k],str) or not settings[k] for k in ('provider','model','revision','reasoning_effort')):
            raise ValueError('missing model settings')
        if settings['seed'] is not None and type(settings['seed']) is not int:raise ValueError('invalid seed')
        if settings['temperature'] is not None and (isinstance(settings['temperature'],bool) or
                                                 not isinstance(settings['temperature'],(float,int)) or not 0<=settings['temperature']<=2):
            raise ValueError('invalid temperature')
        pair=pairs.setdefault((casekey,repeat),{})
        if arm in pair:raise ValueError('duplicate trial arm')
        calls=trial['calls']
        if not isinstance(calls,list) or not calls:raise ValueError('include every call, including failed attempts')
        sums={key:0 for key in ('input_tokens','output_tokens','cached_input_tokens','reasoning_output_tokens')}
        overbudget=len(calls)>LIMITS['max_calls'];attempts=[];last=None
        for call in calls:
            request_id=call['request_id']
            if not isinstance(request_id,str) or not request_id or request_id in request_ids:raise ValueError('missing/duplicate request ID')
            request_ids.add(request_id)
            if call['status'] not in ('retrieval','fallback','retry','error','submission'):raise ValueError('invalid call status')
            if (call['status']=='submission')!=('candidate' in call):raise ValueError('every submission must include its candidate')
            usage=call['usage']
            for k in sums:sums[k]+=strict_count(usage,k)
            if usage['cached_input_tokens']>usage['input_tokens'] or usage['reasoning_output_tokens']>usage['output_tokens']:
                raise ValueError('cached/reasoning counts are subsets, not additive totals')
            if usage['output_tokens']>LIMITS['max_output_tokens_per_call']:overbudget=True
            if 'candidate' in call:
                last=grade(CASE[casekey],call['candidate'])
                attempts.append(last)
        overbudget=overbudget or sums['output_tokens']>LIMITS['max_total_output_tokens']
        success=bool(last and last['success'] and not overbudget)
        pair[arm]={'settings':settings,'call_count':len(calls),'submissions':attempts,'total_usage':sums,
                   'over_budget':overbudget,'success':success}
    totals={a:{'trials':0,'successful':0,'input_tokens':0,'output_tokens':0,'cached_input_tokens':0,'reasoning_output_tokens':0}
            for a in ARMS}
    rows=[]
    for (case,repeat),pair in sorted(pairs.items()):
        if set(pair)!=set(ARMS) or pair['whole']['settings']!=pair['targeted']['settings']:
            raise ValueError('unpaired or mismatched model settings: '+case)
        rows.append({'case':case,'repeat':repeat,'arms':pair})
        for arm,data in pair.items():
            t=totals[arm];t['trials']+=1;t['successful']+=int(data['success'])
            for k,v in data['total_usage'].items():t[k]+=v
    for t in totals.values():
        t['tokens_per_successful_trial_including_all_failures']=(t['input_tokens']+t['output_tokens'])/t['successful'] if t['successful'] else None
    return {'provenance':provenance,'planned_repeats':repeats,'usage_warning':'Caller-attested usage, not independently verified; offline_mock is not model usage.',
            'pairs':rows,'all_trials_totals':totals}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--manifest',type=Path,help='export the exact packets for an independent paired trial')
    p.add_argument('--output',type=Path,help='write report JSON')
    p.add_argument('--import-ledger',type=Path,help='grade an explicitly trusted local trial ledger; no model calls')
    p.add_argument('--grade',choices=sorted(CASE),help='grade one explicitly trusted local candidate JSON')
    p.add_argument('--candidate',type=Path)
    p.add_argument('--public-only',action='store_true',help='run only the public reference gate; no hold-out data or result')
    args=p.parse_args()
    if args.grade:
        if not args.candidate:p.error('--grade requires --candidate')
        result=grade(CASE[args.grade],json.loads(args.candidate.read_bytes()),public_only=args.public_only)
    else:
        if args.public_only or args.candidate:p.error('--public-only/--candidate require --grade')
        manifest=build_manifest()
        if args.manifest:args.manifest.write_text(json_text(manifest)+'\n')
        if args.import_ledger:
            result=import_ledger(manifest,json.loads(args.import_ledger.read_bytes()))
        else:
            try:import tiktoken
            except ImportError:p.error('install optional tiktoken==0.12.0 and cache the public vocabulary')
            result=measure(manifest,[tiktoken.get_encoding(n) for n in ('o200k_base','cl100k_base')])
    data=json.dumps(result,indent=2)+'\n'
    if args.output:args.output.write_text(data)
    print(data,end='')


if __name__=='__main__':main()
