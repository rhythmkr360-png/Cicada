#!/usr/bin/env python3
"""Check the two rejected native candidates against unbounded Python integers and checked reference paths."""
import json, random, struct, subprocess, sys, tempfile
from pathlib import Path
from itertools import product

def tool(cmd):
    return subprocess.run([str(x) for x in cmd],capture_output=True,text=True,timeout=30)

def build(tree, program, path, *flags):
    source=path.with_suffix('.nr'); source.write_text(program)
    command=[sys.executable,tree/'niral.py']
    out=tool([*command,'build',source,'-o',path,*flags])
    if out.returncode:raise ValueError(out.stderr)
    return json.loads(tool([*command,'opt-report',source]).stdout)['counts']

def run(exe, inp, values):
    inp.write_bytes(struct.pack('<'+'q'*len(values),*values))
    out=tool([exe,inp]);return out.returncode,out.stdout,out.stderr

def require(actual,expected):
    if actual!=expected:raise AssertionError((actual,expected))

def main():
    if len(sys.argv)!=3:raise SystemExit('usage: verify_candidates.py FACE_CHECKOUT DIVISION_CHECKOUT')
    face,div=(Path(p).resolve() for p in sys.argv[1:])
    with tempfile.TemporaryDirectory() as temp:
        t=Path(temp); controls=t/'controls.bin'; exe=t/'candidate'
        lo=-(1<<63);hi=(1<<63)-1
        vals=[lo,lo+1,-(1<<40)-1,-(1<<32),-3,-2,-1,0,1,2,3,7,(1<<16)-1,1<<16,(1<<31)-1,1<<31,(1<<32)-1,1<<32,(1<<32)+1,(1<<40)+1,hi]
        rng=random.Random(3708816)
        pairs=[(a,b) for a,b in product(vals,repeat=2) if b!=0 and (a,b)!=(lo,-1)]
        pairs.extend((rng.randrange(lo,hi+1),rng.randrange(1,hi+1)) for _ in range(128))
        words=[x for ab in pairs for x in ab]
        out=[]
        for a,b in pairs:
            q=(abs(a)//abs(b))*(-1 if (a<0)!=(b<0) else 1)
            out.extend((str(q),str(a-b*q)))
        program='@0()i{$0:=x5(x11(1));$1:=x1($0);$2:=0;~$2<$1{$3:=x7($0,$2);$4:=x7($0,$2+8);!$3/$4;!$3%$4;$2=$2+16;}^0;}'
        counts=build(div,program,exe)
        if counts.get('dynamic_u32_divisions',0)<2:raise ValueError('width test was not selected')
        expected='\n'.join(out)+'\n'
        for opts in [(),('-O','0'),('--prove-division-ranges',)]:
            build(div,program,exe,*opts);require(run(exe,controls,words),(0,expected,''))
        for op,zero in [('/','division'),('%','remainder')]:
            program='@0()i{$0:=x5(x11(1));!x7($0,0)'+op+'x7($0,8);^0;}'
            build(div,program,exe)
            require(run(exe,controls,[4,0]),(70,'','Niral trap: '+zero+' by zero\n'))
            require(run(exe,controls,[lo,-1]),(70,'','Niral trap: division overflow\n') if op=='/' else (0,'0\n',''))

        # The recursive callee cannot be inlined; it writes a future record
        # through an alias. A safe cached pointer must not cache field values.
        source="""@2(iiii)i{?$3>0{^@2($0,$1,$2,$3-1);}x8($0,$1,$2);^0;}
@1(iiiii)i{
 ~$1<$2{$5:=x7($0,$1);$6:=x2($0,$1+8);?$3==42{^$5;}
  ?$1+16<$2{@2($0,$1+16,$5+$6,$3);}
  $4=$4+$5+$6;$1=$1+16;}^$4;}
@0()i{$0:=x5(x11(1));$1:=x0(65);x8($1,1,4);x3($1,9,3);x3($1,25,2);x3($1,41,1);
 ?x7($0,24)==1{x4($1);}
 !@1($1,x7($0,0),x7($0,8),x7($0,16),0);^0;}"""
        counts=build(face,source,exe)
        if counts.get('checked_call_safe_record_prefixes',0)<1:raise ValueError('prefix test was not selected')
        cases=[([1,49,0,0],(0,'26\n','')),([1,65,0,0],(0,'36\n','')),
               ([1,44,42,0],(0,'4\n','')),([65,1,0,1],(0,'0\n','')),
               ([1,65,42,1],(70,'','Niral trap: invalid buffer handle\n')),
               ([-1,31,42,0],(70,'','Niral trap: buffer access out of bounds\n')),
               ([1,81,0,0],(70,'','Niral trap: buffer access out of bounds\n'))]
        for opts in [(),('-O','0'),('--no-hoist-buffer-ranges',),('--backend','c')]:
            build(face,source,exe,*opts)
            for data,wanted in cases:require(run(exe,controls,data),wanted)
        # The same loop with a callee that may free the buffer, even through
        # an additional function call, must not obtain the proof.
        unsafe=source.replace('x8($0,$1,$2);^0;','x4($0);^0;')
        if build(face,unsafe,exe).get('checked_call_safe_record_prefixes',0):
            raise AssertionError('freeing callee accepted')
        print(json.dumps({'integer_division_pairs':len(pairs),'division_special_cases':4,
            'face_alias_and_guard_cases':len(cases),'face_comparison_modes':4,
            'transitively_freeing_call_rejected':True,'passed':True},indent=2))

if __name__=='__main__':main()

