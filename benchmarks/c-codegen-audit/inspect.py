#!/usr/bin/env python3
"""Audit machine code for the same fused reflective-room algorithm in C and Cicada."""
import argparse,collections,hashlib,json,os,platform,random,re,statistics,subprocess,sys,tempfile,time
from pathlib import Path

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
ROOM=ROOT/'benchmarks/unnormalized-lighting'
CACHE=ROOT/'benchmarks/adaptive-light-cache'
FLAGS=['-O3','-std=c17','-march=x86-64','-fno-fast-math','-ffp-contract=off',
       '-DADAPTIVE=1','-DCACHE_DIFFUSE=0','-DSPEC_CULL=0','-DBYTE_MAP=1','-DCHECKSUM_ONLY=1']
C_MODES={'gcc':[],
         'gcc-no-vectorization':['-fno-tree-vectorize'],
         'gcc-frame-pointer':['-fno-omit-frame-pointer'],
         'gcc-no-postreload-scheduling':['-fno-schedule-insns2']}
N_MODES={'star':[],'star-eight-xmm':['--no-extra-fp-registers'],'star-unsplit-types':['--no-split-typed-slots']}
EXPECTED=[814910394356,815012108391,814605063537,826932657695,808017891547,817679403368]

def run(*a):
    return subprocess.check_output([str(x) for x in a],timeout=120)
def sha(b):return hashlib.sha256(b).hexdigest()
def count(dis,stack):
    ops=collections.Counter();stack_refs=0;stack_moves=0;xmm_reg_copies=0
    for line in dis.decode().splitlines():
        p=re.match(r'^\s*[0-9a-f]+:\s+([a-z][a-z0-9.]*)\s*(.*)$',line)
        if not p:continue
        op,args=p.groups();ops[op]+=1
        # Use parenthesized addresses, not register mentions. GCC's RBP
        # is a general register in the default omit-frame-pointer build.
        # LEA computes an address without reading/writing stack memory.
        if any(re.search(r'\([^)]*%'+r+r'\b',args) for r in stack) and not op.startswith('lea'):
            stack_refs+=1;stack_moves+=op=='movsd'
        if op in ('movapd','movaps','movsd','movq','movq2dq') and re.match(r'^%xmm\d+,\s*%xmm\d+$',args.strip()):xmm_reg_copies+=1
    return {'static_instructions':sum(ops.values()),'stack_memory_instruction_count':stack_refs,
            'stack_movsd':stack_moves,'xmm_register_copy_instructions':xmm_reg_copies,
            'scalar_FP_arithmetic':sum(ops[m] for m in ('addsd','subsd','mulsd','divsd','sqrtsd','minsd','maxsd')),
            'packed_FP_arithmetic':sum(ops[m] for m in ('addpd','subpd','mulpd','divpd','sqrtpd','minpd','maxpd')),
            'conditional_branches':sum(v for k,v in ops.items() if k.startswith('j') and k not in ('jmp','jmpq')),
            'unconditional_jumps':ops['jmp']+ops['jmpq'],'calls':ops['call']+ops['callq'],
            'mnemonics':dict(ops)}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--assembly',type=Path);p.add_argument('--cpu',type=int,action='append',default=[]);p.add_argument('--rounds',type=int,default=12)
    a=p.parse_args();assert a.rounds>0 and all(cpu in os.sched_getaffinity(0) for cpu in a.cpu)
    if a.assembly:a.assembly.mkdir(parents=True,exist_ok=True)
    expected=''.join(f'{v}\n' for v in EXPECTED).encode();check=0
    for v in EXPECTED:check=(check*3141592653+v)%(1<<64)
    report={'compiler_parent':'5aaa1ccf851f7f83c459e48913e8e4845475ed65',
            'source_sha256':{str(s.relative_to(ROOT)):sha(s.read_bytes()) for s in (ROOM/'room.c',ROOM/'room.cicada',ROOT/'native_x64.py',ROOT/'typed_x64.py',ROOT/'slot_reuse.py')},
            'gcc':run('gcc','--version').decode().splitlines()[0],
            'cpu':next(x.split(':',1)[1].strip() for x in Path('/proc/cpuinfo').read_text().splitlines() if x.startswith('model name')),
            'platform':platform.platform(),'gcc_flags':FLAGS+['-lm'],
            'method':'Exactly the fused source in C and Cicada, same prebuilt 24,608-byte exported visibility map and six camera positions at 320x200, checksum only. Counts are STATIC disassembled instructions within GCC main or Star Thought fn:0 (both include cold setup, control branches, all paths, finalization; not equivalent whole-program instruction counts or dynamic hot-loop/profile measurements). GCC stack refs are RSP memory operands (RBP also with forced frame pointer); Star Thought stack refs are RBP/RSP memory operands. LEA excluded. Code assembly is generated without changing compiler code. Paired external wall time includes startup, map load and checksum output; 2 warmup process rounds.',
            'counts':{},'timings':[]}
    with tempfile.TemporaryDirectory() as name:
        d=Path(name);export=d/'export';cache=d/'cache'
        run('gcc','-O3','-std=c17','-march=x86-64','-fno-fast-math','-ffp-contract=off',CACHE/'export.c','-lm','-o',export);run(export,cache)
        assert len(cache.read_bytes())==24608
        report['map_sha256']=sha(cache.read_bytes())
        bins={}
        for n,flags in C_MODES.items():
            ex=d/n;run('gcc',*FLAGS,*flags,ROOM/'room.c','-lm','-o',ex);bins[n]=ex
            dis=run('objdump','-d','--no-show-raw-insn','--disassemble=main',ex)
            report['counts'][n]=count(dis,['rsp','rbp'] if n=='gcc-frame-pointer' else ['rsp'])
            report['counts'][n]['extra_flags']=flags
            if a.assembly:(a.assembly/(n+'-main.asm')).write_bytes(dis)
        if a.assembly:
            run('gcc',*FLAGS,'-fverbose-asm','-S','-fopt-info-vec-all='+str(a.assembly/'gcc-vector.txt'),ROOM/'room.c','-o',a.assembly/'gcc.s')
        # Capture the native assembler's already-finalized machine bytes
        # and label offsets via a local wrapper: compiler source untouched.
        helper=d/'generate.py'
        helper.write_text("""import json,sys,pathlib
root,raw,labels,*rest=sys.argv[1:]
sys.path.insert(0,root)
from native_x64 import Machine
old=Machine.finalize
def dump(self,*a,**kw):
    b=old(self,*a,**kw);pathlib.Path(raw).write_bytes(b)
    pathlib.Path(labels).write_text(json.dumps(self.labels));return b
Machine.finalize=dump
import niral
sys.argv=['cicada',*rest]
niral.main()
""")
        for n,flags in N_MODES.items():
            ex=d/n;raw=d/'machine.bin';lab=d/'labels'
            run(sys.executable,helper,ROOT,raw,lab,'build',ROOM/'room.cicada','--ownership','manual','-O3',*flags,'-o',ex);bins[n]=ex
            # Verify instrumentation has not changed emitted image bytes.
            clean=d/'ordinary';run(sys.executable,ROOT/'cicada.py','build',ROOM/'room.cicada','--ownership','manual','-O3',*flags,'-o',clean)
            assert clean.read_bytes()==ex.read_bytes()
            labels=json.loads(lab.read_text());begin=labels['fn:0'];end=labels['main']
            dis=run('objdump','-D','-b','binary','-m','i386:x86-64','--no-show-raw-insn',f'--start-address={begin}',f'--stop-address={end}',raw)
            q=count(dis,['rbp','rsp']);q['entry_offset']=begin;q['end_offset']=end;q['body_bytes']=end-begin
            q['extra_flags']=flags;q['compiler_report']=json.loads(run(sys.executable,ROOT/'cicada.py','opt-report',ROOM/'room.cicada','--ownership','manual','-O3',*flags))['counts']
            report['counts'][n]=q
            if a.assembly:(a.assembly/(n+'-fn0.asm')).write_bytes(dis)
        def check_run(n):
            if n.startswith('gcc'):
                r=json.loads(run(bins[n],'--map',cache,'--frames',6,'--cycle'));assert r['checksum']==check
            else:assert run(bins[n],cache,0,6)==expected,n
        for n in bins:check_run(n)
        for cpu in a.cpu:
            times={n:[] for n in bins};rng=random.Random(1225+cpu);saved=os.sched_getaffinity(0)
            try:
                os.sched_setaffinity(0,{cpu})
                for i in range(a.rounds+2):
                    order=list(bins);rng.shuffle(order)
                    for n in order:
                        t=time.perf_counter_ns();check_run(n);ms=(time.perf_counter_ns()-t)/1e6
                        if i>=2:times[n].append(ms)
            finally:os.sched_setaffinity(0,saved)
            row={'cpu':cpu,'rounds':a.rounds,'raw_six_frame_process_ms':times,'median_ms_per_frame':{n:statistics.median(v)/6 for n,v in times.items()}}
            report['timings'].append(row);print(cpu,row['median_ms_per_frame'],flush=True)
    a.output.write_text(json.dumps(report,sort_keys=True,separators=(',',':'))+'\n')
if __name__=='__main__':main()
