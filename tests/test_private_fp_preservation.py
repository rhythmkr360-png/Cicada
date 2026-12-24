"""Independent private high-XMM callgraph and ABI preservation checks."""
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import niral,native_x64
from private_fp_preservation import analyze
ADDED="private_fp_ancestor_preservations_added"

# Multiple recursive intermediates own no FP locals; an external printf
# and x12/fflush are allowed under SysV to clobber ALL XMM registers.
HOLE=""":names
@1:emit(n:i)i{?n>0{^emit(n-1);} !77;^0;}
@2:through(n:i)i{?n>1{^through(n-1);}^emit(2);}
@4:flush(n:i)i{?n>0{^flush(n-1);} mark:=x0(0);x12(mark);x4(mark);^0;}
@0()i{
 a:=d(x10());b:=a+2.0;c:=a+3.0;e:=a+4.0;g:=a+5.0;h:=a+6.0;j:=a+7.0;k:=a+8.0;
 through(2);!a,b,c,e,g,h,j,k;
 flush(2);!a,b,c,e,g,h,j,k;^0;
}
"""
GOOD=b"77\n1\n3\n4\n5\n6\n7\n8\n9\n1\n3\n4\n5\n6\n7\n8\n9\n"
CLOBBER=r'''
#define _GNU_SOURCE
#include <stdarg.h>
#include <stdio.h>
#include <dlfcn.h>
static inline void smash(void){
 __asm__ volatile("pxor %%xmm8,%%xmm8;pxor %%xmm9,%%xmm9;pxor %%xmm10,%%xmm10;pxor %%xmm11,%%xmm11;pxor %%xmm12,%%xmm12;pxor %%xmm13,%%xmm13;pxor %%xmm14,%%xmm14;pxor %%xmm15,%%xmm15":::"xmm8","xmm9","xmm10","xmm11","xmm12","xmm13","xmm14","xmm15");
}
int printf(const char *fmt,...){va_list ap;va_start(ap,fmt);int r=vfprintf(stdout,fmt,ap);va_end(ap);smash();return r;}
int fflush(FILE *f){static int (*real)(FILE*);if(!real)real=dlsym(RTLD_NEXT,"fflush");int r=real(f);smash();return r;}
'''

def compile_(source,enabled=True,**kw):
    fs=niral.Parser(source).program();niral.Checker(fs).check()
    report={}
    if enabled:code=native_x64.generate(fs,report=report,**kw)
    else:
        # Exercise conservative safety fallback, not the historical
        # incorrect ABI or the discarded performance experiment.
        from unittest.mock import patch
        with patch('private_fp_preservation.analyze',return_value=None):
            code=native_x64.generate(fs,report=report,**kw)
    return code,report

def run(*args,env=None):
    return subprocess.run(list(map(str,args)),env=env,capture_output=True,timeout=60)

class Proof(unittest.TestCase):
    def test_transitive_union_cycles_and_external_unallocated_registers(self):
        # Function IDs need not be in caller order. Multiple paths to a
        # common leaf and mutually recursive SCC must reach fixed point.
        source="@1()i=@2() @2()i{?F{^@3();}^@4();} @3()i=@2() @4()i{!9;^0;} @6()i=@4() @0()i=@1()"
        fs=niral.Parser(source).program();niral.Checker(fs).check()
        own={0:1,1:0,2:3,3:5,4:0,6:8}
        p={f.id:(f,own[f.id]) for f in fs}
        got=analyze(p)
        self.assertEqual(got[0],(8,))
        self.assertEqual(got[1],())
        self.assertEqual(got[2],(8,9,10))
        self.assertEqual(got[3],(8,9,10,11,12))
        self.assertEqual(got[4],tuple(range(8,16))) # print may clobber all ancestor lanes
        self.assertIsNone(analyze(p,node_budget=1))
        self.assertIsNone(analyze(p,function_budget=1))
        incomplete=dict(p);incomplete.pop(2);self.assertIsNone(analyze(incomplete))
    def test_ablation_old_modes_and_ffi(self):
        src='@1(idd)d{?$0<1{^$1+$2;}^@1($0-1,$1,$2);} @0()i{!@1(2,3.0,4.0);^0;}'
        for args in ([{"opt":o} for o in ("0","1","s")]+[
            {"target":"windows-x64"}
        ]):
            a,report=compile_(src,True,**args);b,_=compile_(src,False,**args)
            self.assertEqual(a,b,args)
        # Unsuccessful parallel proof introduces no callback: serial and
        # worker-requested builds must keep the same precise private ABI.
        self.assertEqual(compile_(src,True)[0],compile_(src,True,batch_workers=8)[0])
        # Callback-like x21 is intentionally excluded, as are FFI and
        # generated test roots; existing ABI artifacts stay byte-identical.
        ffi='@1(dd)d=extern("libm.so.6","hypot") @0()i{!@1(3.0,4.0);^0;}'
        kwargs={"allow_ffi":("libm.so.6:hypot(dd)d",)}
        self.assertEqual(compile_(ffi,True,**kwargs)[0],compile_(ffi,False,**kwargs)[0])
        threaded='@1(ii)i=$0+$1 @0()i{$0:=x0(8);!x21(1,$0,1,2,1);^0;}'
        self.assertEqual(compile_(threaded,True)[0],compile_(threaded,False)[0])
        freestanding='@1(idd)d{?$0<1{^$1+$2;}^@1($0-1,$1,$2);} @0()i=i(@1(2,3.0,4.0))'
        self.assertEqual(compile_(freestanding,True,freestanding=True)[0],compile_(freestanding,False,freestanding=True)[0])
        tests='@1(idd)d{?$0<1{^$1+$2;}^@1($0-1,$1,$2);} &2{^@1(2,3.0,4.0)==7.0;}'
        self.assertEqual(compile_(tests,True,tests=True)[0],compile_(tests,False,tests=True)[0])

@unittest.skipUnless(sys.platform.startswith("linux") and platform.machine().lower() in ("x86_64","amd64"),"native Linux x64")
class Execution(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
    def pair(self,src):
        exes=[];reports=[]
        for on in (False,True):
            b,r=compile_(src,on);p=self.d/str(on);p.write_bytes(b);p.chmod(0o755);exes.append(p);reports.append(r)
        return exes,reports
    @unittest.skipUnless(shutil.which("cc"),"C clobber shim requires compiler")
    def test_ancestor_live_through_recursive_external_calls(self):
        source=self.d/"clobber.c";shim=self.d/"clobber.so"
        source.write_text(CLOBBER)
        r=run("cc","-O2","-fPIC","-shared",source,"-ldl","-o",shim);self.assertEqual(r.returncode,0,r.stderr)
        exes,reports=self.pair(HOLE)
        self.assertGreaterEqual(reports[1].get(ADDED,0),16)
        env={**os.environ,"LD_PRELOAD":str(shim)}
        q=run(exes[1],env=env);self.assertEqual((q.returncode,q.stdout,q.stderr),(0,GOOD,b""))
        # Falling back to conservative full high-XMM saves must also
        # preserve ancestor values, not reintroduce the historical bug.
        q=run(exes[0],env=env);self.assertEqual((q.returncode,q.stdout,q.stderr),(0,GOOD,b""))
        q=run(exes[1]);self.assertEqual((q.returncode,q.stdout),(0,GOOD))
        from unittest.mock import patch
        for level,extra in [('2',{}),('3',{'batch_workers':8})]:
            for enabled in (True,False):
                code,_=compile_(HOLE,enabled,opt=level,**extra)
                out=self.d/f"fallback-{level}-{enabled}";out.write_bytes(code);out.chmod(0o755)
                q=run(out,env=env);self.assertEqual((q.returncode,q.stdout,q.stderr),(0,GOOD,b""))
        with patch('private_fp_preservation.analyze',return_value=None):
            code,_=compile_(HOLE,True)
        out=self.d/"budget-fallback";out.write_bytes(code);out.chmod(0o755)
        q=run(out,env=env);self.assertEqual((q.returncode,q.stdout,q.stderr),(0,GOOD,b""))

    @unittest.skipUnless(shutil.which("cc"),"MXCSR ABI test needs C shim")
    def test_external_preservation_raw_bits_and_fp_control(self):
        # Moves/save/restores must not quiet signalling NaNs or raise FP
        # exceptions, including when invalid is unmasked. No arithmetic
        # before the call; read/write raw binary64 payloads and flags.
        source=self.d/"mode.c";shim=self.d/"mode.so"
        source.write_text(CLOBBER+r"""
#include <xmmintrin.h>
#include <stdlib.h>
__attribute__((constructor)) static void setup_mode(void){
 unsigned old=_mm_getcsr();
 _mm_setcsr((old&~0xe07fu)|(unsigned)strtoul(getenv("CIC_MODE"),0,0));
 if(getenv("CIC_UNMASK_INVALID"))_mm_setcsr(_mm_getcsr()&~0x80u);
}
__attribute__((destructor)) static void report_mode(void){fprintf(stderr,"flags=%u\n",_mm_getcsr()&63u);}
""")
        q=run("cc","-O2","-shared","-fPIC",source,"-ldl","-o",shim);self.assertEqual(q.returncode,0,q.stderr)
        src="@1(i)i{?$0>0{^@1($0-1);}$1:=x0(0);x12($1);x4($1);^0;} @0()i{$0:=x5(x11(1));$1:=x0(64);"
        src+="".join(f"${i+2}:=x16($0,{i*8});" for i in range(8))+"@1(x10());"
        src+="".join(f"x17($1,{i*8},${i+2});" for i in range(8))+"x6(x11(2),$1);^0;}"
        exes,reports=self.pair(src)
        self.assertGreater(reports[1].get(ADDED,0),0)
        import struct
        vals=[0x7ff0000000000011,0xfff0000000000022,0x7ff8000000000033,0x8000000000000000,1,0x8000000000000001,0x3ff0000000000000,0x7fefffffffffffff]
        inp=self.d/"raw";inp.write_bytes(struct.pack("<8Q",*vals))
        for mode in (0,0x2000,0x4000,0x6000,0x8040):
            for invalid in (False,True):
                results=[]
                env={**os.environ,"LD_PRELOAD":str(shim),"CIC_MODE":hex(mode)}
                if invalid:env["CIC_UNMASK_INVALID"]="1"
                for k,exe in enumerate(exes):
                    dst=self.d/f"raw-{k}";q=run(exe,inp,dst,env=env)
                    self.assertEqual(q.returncode,0,q.stderr)
                    results.append((dst.read_bytes(),q.stdout,q.stderr))
                self.assertEqual(results[0],results[1])
                self.assertEqual(results[1][0],inp.read_bytes())
    def test_private_nested_live_registers_and_recursion_match(self):
        src=""":names
@1:leaf(n:i,a:d,b:d,c:d,e:d,f0:d,g:d,h:d,j:d,k:d)d{
 ?n<1{^a+b+c+e+f0+g+h+j+k;}
 ^leaf(n-1,a+0.125,b-0.25,c+0.5,e-0.125,f0+1.0,g-0.5,h+0.75,j-1.0,k+2.0);
}
@2:inner(n:i,x:d)d{
 ?n<1{^leaf(2,x,x+1.0,x+2.0,x+3.0,x+4.0,x+5.0,x+6.0,x+7.0,x+8.0);}
 ^inner(n-1,x+0.25);
}
@0()i{
 a:=d(x10());b:=a+2.0;c:=a+3.0;e:=a+4.0;f0:=a+5.0;g:=a+6.0;h:=a+7.0;j:=a+8.0;
 q:=inner(2,a);!q,a,b,c,e,f0,g,h,j;
 r:=leaf(3,b,c,e,f0,g,h,j,a,q);!r,a,b,c,e,f0,g,h,j;^0;
}
"""
        exes,reports=self.pair(src)
        a,b=[run(p) for p in exes]
        self.assertEqual((a.returncode,a.stdout,a.stderr),(b.returncode,b.stdout,b.stderr))
        # Independent exact sums: recursive leaf increments sum by 2.5 per step.
        q=sum(1.5+i for i in range(9))+5
        r=sum([3.,4.,5.,6.,7.,8.,9.,1.,q])+7.5
        expected=[q,1,3,4,5,6,7,8,9,r,1,3,4,5,6,7,8,9]
        self.assertEqual(list(map(float,b.stdout.split())),expected)
        # Allocated high slots remain preserved in recursive callees.
        self.assertEqual(reports[1].get(ADDED,0),0)
