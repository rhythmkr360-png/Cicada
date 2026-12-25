"""Exact raw binary64 XMM checked accesses: payloads, bounds and FP order."""
import json
import os
from pathlib import Path
import platform
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import niral
from native_x64 import generate

HOST=sys.platform.startswith('linux') and platform.machine().lower() in ('amd64','x86_64')
OFF='--no-direct-fp-memory'
SIGN=1<<63
INF=0x7ff0000000000000
QUIET=1<<51
WORDS=[0,SIGN,1,SIGN|1,(1<<52)-1,1<<52,0x3ff0000000000001,0x7fefffffffffffff,
       INF,SIGN|INF,INF|QUIET|37,SIGN|INF|QUIET|91,INF|1,SIGN|INF|391]
TRAP=b'Niral trap: '

def words(values):
    return b''.join(struct.pack('<Q',v) for v in values)

def run(*args,env=None):
    return subprocess.run(list(map(str,args)),capture_output=True,timeout=40,env=env)

def parsed(src):
    fs=niral.Parser(src).program();niral.Checker(fs).check();return fs

ROUNDTRIP=''' :names
@0()i{
 h:=x5(x11(1));n:=(x1(h)-1)/8;out:=x0(1+n*8);
 for j in n{
   a:=x16(h,j*8+1);x17(out,j*8+1,a);
   !x7(out,j*8+1);
 }
 x6(x11(2),out);x4(h);x4(out);^0;
}
'''
BOUNDS=''' :names
@0()i{
 cfg:=x5(x11(1));size:=x7(cfg,0);off:=x7(cfg,8);mode:=x7(cfg,16);
 a:=x16(cfg,24);b:=x16(cfg,32);
 h:=x0(size);?mode==1{x4(h);}
 for j in 1{
  !10;
  ?mode==2||mode==3{v:=x16(h,off);!v;}
  :{x17(h,off,a/b);!x7(h,off);}
 }
 ^0;
}
'''
ARITH=''' :names
@0()i{
 h:=x5(x11(1));n:=x1(h)/16;out:=x0(n*16);
 for j in n{
  a:=x16(h,j*16);b:=x16(h,j*16+8);
  x17(out,j*16,(a*b+a)/b);
  x17(out,j*16+8,s(a)+b);
 }
 x6(x11(2),out);x4(h);x4(out);^0;
}
'''

@unittest.skipUnless(HOST,'native Linux x64')
class DirectFPMemory(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
        self.src=self.d/'p.cicada';self.data=self.d/'input';self.out=self.d/'out'
    def cli(self,*args):
        p=run(sys.executable,ROOT/'cicada.py',*args)
        self.assertEqual(p.returncode,0,p.stderr);return p.stdout
    def build(self,src,*,flags=(),load=True,store=True,packed=False,other=('-O0',)):
        self.src.write_text(src)
        stats=json.loads(self.cli('opt-report',self.src,'-O3',*flags))['counts']
        self.assertEqual(stats.get('direct_fp_loads',0)>0,load,stats)
        self.assertEqual(stats.get('direct_fp_stores',0)>0,store,stats)
        self.exes=[]
        for n,opts in [('on',flags),('off',(*flags,OFF)),('ref',other)]:
            exe=self.d/n
            self.cli('build',self.src,'-O3',*opts,'-o',exe);self.exes.append(exe)
        if packed:
            p,e=self.d/'packed.nb',self.d/'packed'
            self.cli('pack',self.src,'-o',p);self.cli('build',p,'-O3',*flags,'-o',e)
            self.assertEqual(e.read_bytes(),self.exes[0].read_bytes())
        return stats
    def compare(self,env=None,which=None):
        rows=[]
        for exe in (self.exes if which is None else which):
            self.out.unlink(missing_ok=True)
            p=run(exe,self.data,self.out,env=env)
            rows.append((p.returncode,p.stdout,p.stderr,self.out.read_bytes() if self.out.exists() else None))
        for row in rows[1:]:self.assertEqual(row,rows[0])
        return rows[0]
    def test_raw_payloads_unaligned_lazy_eager_uncached_and_packed(self):
        rng=random.Random(18);raw=WORDS+[rng.getrandbits(64) for _ in range(31)]
        self.data.write_bytes(b'A'+words(raw))
        for flags,src in [((),ROUNDTRIP),(('--no-hoist-buffer-ranges',),ROUNDTRIP),
                          ((),ROUNDTRIP.replace('a:=x16','!x2(h,0),x2(out,0);a:=x16'))]:
            stats=self.build(src,flags=flags,packed=True)
            expected=b''
            for v in raw:
                if src!=ROUNDTRIP:expected+=b'65\n0\n'
                expected+=f'{v if v<SIGN else v-(1<<64)}\n'.encode()
            self.assertEqual(self.compare(),(0,expected,b'','\0'.encode()+words(raw)))
            if '--no-hoist-buffer-ranges' in flags:self.assertNotIn('buffer_slice_cache_loops',stats)
            elif src!=ROUNDTRIP:self.assertGreater(stats.get('eager_buffer_descriptors',0),0)
            else:self.assertGreater(stats.get('buffer_slice_cache_loops',0),0)
    def test_bounds_handle_priority_zero_trip_and_source_effects(self):
        for flags in [(),('--no-hoist-buffer-ranges',)]:
            self.build(BOUNDS,flags=flags)
            for size in [0,7,8,17]:
                for off in [-SIGN,-1,0,1,size-8,size-7,size,(1<<63)-1]:
                    for mode in [0,1,2,3]:
                        self.data.write_bytes(struct.pack('<qqqdd',size,off,mode,8.,2.))
                        error=b'invalid buffer handle' if mode==1 else b'buffer access out of bounds' if not 0<=off<=size-8 else None
                        res=self.compare()
                        if error:self.assertEqual(res,(70,b'10\n',TRAP+error+b'\n',None))
                        elif mode in (2,3):self.assertEqual(res,(0,b'10\n0\n',b'',None))
                        else:self.assertEqual(res,(0,b'10\n4616189618054758400\n',b'',None))
        # Eager descriptors can fail on stale handles too. The byte accesses
        # are deliberately dormant, but contribute two eligible cache sites.
        eager=BOUNDS.replace('!10;','!10;?off==123{x2(h,0);x2(h,1);}')
        stats=self.build(eager);self.assertGreater(stats['eager_buffer_descriptors'],0)
        self.data.write_bytes(struct.pack('<qqqdd',8,-1,1,8.,2.))
        self.assertEqual(self.compare(),(70,b'10\n',TRAP+b'invalid buffer handle\n',None))
        self.build(BOUNDS.replace('for j in 1','for j in mode'))
        self.data.write_bytes(struct.pack('<qqqdd',0,-1,0,1.,0.))
        self.assertEqual(self.compare(),(0,b'',b'',None))
        # An effectful offset or value (or integer division) must remain on
        # the original path. An independent raw load still uses direct XMM.
        src=BOUNDS.replace('x17(h,off,a/b);','x17(h,off/(mode-1),a/b);')
        self.build(src,store=False)
        self.data.write_bytes(struct.pack('<qqqdd',0,-1,1,1.,0.))
        self.assertEqual(self.compare(),(70,b'10\n',TRAP+b'division by zero\n',None))
        src=BOUNDS.replace('x17(h,off,a/b);','x17(h,off,x16(cfg,24+mode));')
        self.build(src,store=False)
        self.data.write_bytes(struct.pack('<qqqdd',0,-1,0,1.,0.))
        self.assertEqual(self.compare(),(70,b'10\n',TRAP+b'buffer access out of bounds\n',None))
    def test_nested_arithmetic_and_register_pressure(self):
        # Force more live float locals than allocatable XMMs, use unaligned
        # remote fields and fold them into nested arithmetic/stores.
        loads=''.join(f'f{i}:=x16(h,j*256+{i*11});' for i in range(20))
        stores=''.join(f'x17(out,j*160+{i*8},(f{i}+f{(i+1)%20})*0.5);' for i in range(20))
        src=f''':names
@0()i{{h:=x5(x11(1));n:=x1(h)/256;out:=x0(n*160);
 for j in n{{{loads}{stores}}}
 x6(x11(2),out);x4(out);x4(h);^0;}}'''
        r=random.Random(5);raw=bytearray(256*17);out=bytearray()
        for j in range(17):
            v=[r.randrange(-1024,1024)/16 for i in range(20)]
            for i,x in enumerate(v):struct.pack_into('<d',raw,j*256+i*11,x)
            out+=b''.join(struct.pack('<d',(v[i]+v[(i+1)%20])*.5) for i in range(20))
        self.data.write_bytes(raw)
        stats=self.build(src);self.assertGreater(stats['direct_fp_stores'],12)
        self.assertEqual(self.compare(),(0,b'',b'',bytes(out)))
        src=ROUNDTRIP.replace('a:=x16(h,j*8+1);','a:=(x16(h,j*8+1)*3.0+2.0)/(x16(h,j*8+1)+4.0);')
        v=[i/16 for i in range(1,121)];self.data.write_bytes(b'A'+struct.pack('<120d',*v))
        self.build(src);res=self.compare()
        expect=struct.pack('<120d',*[(x*3.+2.)/(x+4.) for x in v])
        self.assertEqual(res[-1],b'\0'+expect)
    def test_induction_table_store_keeps_integer_offset(self):
        src='@0()i{$0:=x0(32*32);$1:=0;~$1<32{$2:=d($1-4)/8.0;$3:=$2+0.125;x17($0,32*$1,$3);x17($0,32*$1+8,$3*$3);x17($0,32*$1+16,$2*0.25);x17($0,32*$1+24,$2/3.0);$1=$1+1;}x6(x11(2),$0);^0;}'
        self.data.write_bytes(b'')
        stats=self.build(src,flags=('--no-polynomial-loops',),load=False)
        self.assertGreater(stats.get('induction_table_data_bytes',0),0)
        expected=b''.join(struct.pack('<4d',q+.125,(q+.125)*(q+.125),q*.25,q/3.) for q in ((j-4)/8 for j in range(32)))
        self.assertEqual(self.compare(),(0,b'',b'',expected))
    @unittest.skipUnless(shutil.which('cc'),'native C FP environment fixture')
    def test_rounding_sticky_flags_denormal_modes_and_unmasked_fault_order(self):
        c=self.d/'mx.c';so=self.d/'mx.so'
        c.write_text(r'''
#define _GNU_SOURCE
#include <xmmintrin.h>
#include <signal.h>
#include <stdlib.h>
#include <unistd.h>
static void handler(int sig,siginfo_t *i,void *ctx) {
 (void)sig;(void)ctx;
 if(i->si_code==FPE_FLTDIV)write(2,"divide\n",7);else write(2,"other\n",6);
 _exit(83);
}
__attribute__((constructor))static void setup(void){
 struct sigaction sa={0};sa.sa_sigaction=handler;sa.sa_flags=SA_SIGINFO;
 sigaction(SIGFPE,&sa,0);
 _mm_setcsr((unsigned)strtoul(getenv("FP_CSR"),0,0));
}
__attribute__((destructor))static void flag(void){
 unsigned x=_mm_getcsr()&63;const char *d="0123456789abcdef";
 char msg[]="flags=00\n";msg[6]=d[x/16];msg[7]=d[x%16];write(2,msg,sizeof(msg)-1);
}
''')
        p=run('cc','-O2','-shared','-fPIC',c,'-o',so);self.assertEqual(p.returncode,0,p.stderr)
        env=lambda csr:{**os.environ,'LD_PRELOAD':str(so),'FP_CSR':str(csr)}
        self.build(ARITH)
        self.data.write_bytes(words(WORDS+WORDS[::-1]))
        for mode in (0,0x2000,0x4000,0x6000):
            for denorm in (0,0x8040):
                r=self.compare(env(0x1f80|mode|denorm|0x04),which=self.exes[:2]);self.assertEqual(r[0],0)
                self.assertIn(b'flags=',r[2])
        # A raw signaling NaN move must not itself cause an unmasked fault.
        self.build(ROUNDTRIP)
        self.data.write_bytes(b'A'+words([INF|17,SIGN|INF|24]))
        self.assertEqual(self.compare(env(0x1f00),which=self.exes[:2])[-1],b'\0'+words([INF|17,SIGN|INF|24]))
        # FP division by zero before checking even an invalid buffer handle
        # must remain the first synchronous fault.
        self.build(BOUNDS)
        for mode in (0,1):
            self.data.write_bytes(struct.pack('<qqqdd',8,-1,mode,1.,0.))
            self.assertEqual(self.compare(env(0x1d80),which=self.exes[:2]),(83,b'',b'divide\n',None))
    def test_switch_and_target_controls(self):
        src=ROUNDTRIP
        for kwargs in [dict(opt='0'),dict(opt='1'),dict(opt='2'),dict(opt='s'),
                       dict(register_arithmetic=False),dict(inline_buffers=False)]:
            r={};a=generate(parsed(src),report=r,**kwargs)
            b=generate(parsed(src),direct_fp_memory=False,**kwargs)
            self.assertEqual(a,b);self.assertNotIn('direct_fp_stores',r)
        # Inactive worker requests must preserve the enabled serial image.
        r={};a=generate(parsed(src),report=r,batch_workers=4)
        self.assertEqual(a,generate(parsed(src)));self.assertGreater(r['direct_fp_stores'],0)
        # A real admitted record driver retains the old emitter, including in
        # the serial fallback/shard helpers it generates.
        import runpy
        driver=runpy.run_path(str(ROOT/'tests/test_parallel_records.py'))['sample']()
        r={};a=generate(parsed(driver),report=r,batch_workers=4)
        self.assertGreater(r['parallel_record_functions'],0)
        self.assertNotIn('direct_fp_stores',r);self.assertNotIn('direct_fp_loads',r)
        self.assertEqual(a,generate(parsed(driver),direct_fp_memory=False,batch_workers=4))
        self.src.write_text(src)
        p=run(sys.executable,ROOT/'cicada.py','build',self.src,'--backend','c',OFF,'-o',self.d/'c')
        self.assertNotEqual(p.returncode,0);self.assertIn(b'direct native backend only',p.stderr)

if __name__=='__main__':unittest.main()
