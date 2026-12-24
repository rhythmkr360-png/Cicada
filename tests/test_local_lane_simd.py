"""Persistent paired local SSE2: raw IEEE state, order and fail-closed gates."""
import hashlib
import json
import os
import platform
from pathlib import Path
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
CLI=ROOT/'cicada.py'
BENCH=ROOT/'benchmarks/local-lane-simd/springs.cicada'
HOST=sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64','amd64')
OFF='--no-local-lane-simd'
SOURCE=""":names
@1:run(k:i,stop:i,data:i,out:i)i{
 a:=x16(data,16);b0:=x16(data,24);c:=x16(data,32);e:=x16(data,40);
 g:=x16(data,48);h:=x16(data,56);m:=x16(data,64);n:=x16(data,72);
 ~k<stop{
  a=a*c+g;b0=b0*e+h;
  c=s(c*c+m);e=s(e*e+n);
  c=-c;e=-e;
  a=a/c;b0=b0/e;
  k+=1;
 }
 x17(out,0,a);x17(out,8,b0);x17(out,16,c);x17(out,24,e);x8(out,32,k);
 ^0;
}
@0(){data:=x5(x11(1));out:=x0(40);run(x7(data,0),x7(data,8),data,out);x6(x11(2),out);^0;}
"""


def cmd(*args,env=None):
    return subprocess.run(list(map(str,args)),capture_output=True,timeout=20,env=env)


def words(v):return struct.pack('<'+'Q'*len(v),*v)


def blob(start,end,values):return struct.pack('<qq',start,end)+words(values)


@unittest.skipUnless(HOST,'native Linux x86-64')
class LocalLaneSIMD(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
        self.src=self.d/'input.cicada';self.on=self.d/'on';self.off=self.d/'off'

    def cli(self,*args,ok=True):
        q=cmd(sys.executable,CLI,*args)
        self.assertEqual(q.returncode,0 if ok else 2,(args,q.stdout,q.stderr));return q

    def build(self,source=SOURCE,expect=True,flags=()):
        self.src.write_text(source)
        for args,exe in (((),self.on),((OFF,),self.off)):
            self.cli('build',self.src,'-O3',*flags,*args,'-o',exe)
        a=json.loads(self.cli('opt-report',self.src,'-O3',*flags).stdout)['counts']
        b=json.loads(self.cli('opt-report',self.src,'-O3',*flags,OFF).stdout)['counts']
        self.assertEqual(bool(a.get('local_lane_simd_loops')),expect,a)
        self.assertFalse(b.get('local_lane_simd_loops'))
        if expect:self.assertGreaterEqual(a['local_lane_simd_operations'],4)
        else:self.assertEqual(self.on.read_bytes(),self.off.read_bytes())
        return a

    def compare(self,data,env=None,rc=0):
        inp=self.d/'data';out=self.d/'raw';inp.write_bytes(data);values=[]
        for exe in (self.off,self.on):
            out.unlink(missing_ok=True);q=cmd(exe,inp,out,env=env)
            values.append((q.returncode,q.stdout,q.stderr,out.read_bytes() if out.exists() else None))
        self.assertEqual(*values);self.assertEqual(values[0][0],rc,values)
        return values[0]

    def test_scalar_raw_input_counter_edges_and_packed_parity(self):
        report=self.build()
        self.assertEqual(report['local_lane_simd_width'],2)
        for opcode in (b'\x66\x0f\x59',b'\x66\x0f\x51',b'\x66\x0f\x5e'):
            self.assertIn(opcode,self.on.read_bytes())
        rng=random.Random(56721)
        vals=[struct.unpack('<Q',struct.pack('<d',(j+1)/9))[0] for j in range(8)]
        for start,end in [(0,0),(7,-3),(-5,3),(0,1),(0,3),(0,4),
                          (-(1<<63),-(1<<63)+7),((1<<63)-8,(1<<63)-1)]:
            result=self.compare(blob(start,end,vals))[-1]
            self.assertEqual(struct.unpack_from('<q',result,32)[0],max(start,end))
            if start>=end:self.assertEqual(result[:32],words(vals[:4]))
        for _ in range(28):
            row=[rng.getrandbits(64) for _ in range(8)]
            self.compare(blob(-2,5,row))
        nb=self.d/'input.nb';self.cli('pack',self.src,'-o',nb)
        for f,exe in (((),self.on),((OFF,),self.off)):
            packed=self.d/'packed';self.cli('build',nb,'-O3',*f,'-o',packed)
            self.assertEqual(exe.read_bytes(),packed.read_bytes())

    def test_dependency_and_operation_bailouts(self):
        for src in (
            SOURCE.replace('b0=b0*e+h','b0=b0*a+h'), # second reads new first slot
            SOURCE.replace('a=a*c+g','a=a*c+d(k)+g'), # integer-dependent lane
            SOURCE.replace('b0=b0/e','b0=b0+e'), # different opcode
            SOURCE.replace('c=-c;e=-e','c=-c;e=-c'), # cross-lane dependency
            SOURCE.replace('k+=1;','!k;k+=1;'), # effect
            SOURCE.replace('k+=1;','?k==3{^1;}k+=1;'), # early exit
            SOURCE.replace('a=a/c;b0=b0/e','a=a/2.0;b0=b0/3.0'), # one exact reciprocal, one division
            SOURCE.replace('a=a/c;b0=b0/e','a=a/2.0;b0=b0/e'), # literal vs variable reciprocal
            SOURCE.replace('k+=1;','a=-a;k+=1;'), # odd lane assignment
        ):
            with self.subTest(source=src):self.build(src,expect=False)
        # Both original scalar operations would be reciprocal products.
        src=SOURCE.replace('a=a/c;b0=b0/e','a=a/2.0;b0=b0/8.0')
        self.build(src);self.compare(blob(-3,6,[0x3ff0000000000000]*8))
        # Disabling exact scale rewriting permits a true packed division
        # of two distinct literal divisors. A single mutable-lane divisor
        # and a literal would require a new mixed gather, so stays scalar.
        src=SOURCE.replace('a=a/c;b0=b0/e','a=a/2.0;b0=b0/3.0')
        self.build(src,flags=('--no-exact-fp-scales',))
        self.compare(blob(0,7,[0x3ff0000000000000]*8))
        self.build(SOURCE.replace('a=a/c;b0=b0/e','a=a/2.0;b0=b0/e'),
                   flags=('--no-exact-fp-scales',),expect=False)

    @unittest.skipUnless(shutil.which('cc'),'optional native C compiler for MXCSR test fixture')
    def test_masked_rounding_nan_payloads_flags_and_unmasked_order(self):
        self.build()
        c=self.d/'mx.c';so=self.d/'mx.so'
        c.write_text(r'''
#define _GNU_SOURCE
#include <xmmintrin.h>
#include <signal.h>
#include <stdlib.h>
#include <unistd.h>
static void trap(int sig,siginfo_t *info,void *ctx){
 (void)sig;(void)ctx;char msg[]="FPE=00\n";const char *d="0123456789abcdef";
 unsigned code=(unsigned)info->si_code;msg[4]=d[(code>>4)&15];msg[5]=d[code&15];
 write(2,msg,sizeof(msg)-1);_exit(100+(code&31));
}
__attribute__((constructor)) static void set(void){
 struct sigaction sa={0};sa.sa_sigaction=trap;sa.sa_flags=SA_SIGINFO;
 sigaction(SIGFPE,&sa,0);_mm_setcsr((unsigned) strtoul(getenv("NRMX"),0,0));
}
__attribute__((destructor)) static void flags(void){
 unsigned x=_mm_getcsr()&63;const char *d="0123456789abcdef";char msg[]="NR_FLAGS=00\n";
 msg[9]=d[x/16];msg[10]=d[x%16];write(2,msg,sizeof(msg)-1);
}
''')
        q=cmd('cc','-O2','-shared','-fPIC',c,'-o',so);self.assertEqual(q.returncode,0,q.stderr)
        env=lambda csr:{**os.environ,'LD_PRELOAD':str(so),'NRMX':str(csr)}
        I=0x7ff0000000000000;S=1<<63;Q=1<<51
        cases=[
            [0,S,1,S|1,I|Q|11,I|Q|35,0,S],
            [I|Q|15,S|I|Q|17,I|Q|22,I|Q|77,I|Q|81,S|I|Q|65,0,0],
            [I|11,S|I|17,I,I|99,1,2,S,S|1],
            [0x0010000000000000,0x8010000000000000,0x7fefffffffffffff,0x7ff0000000000000,0,1,0,S],
            [struct.unpack('<Q',struct.pack('<d',(j-2)/13))[0] for j in range(8)],
        ]
        for rounding in (0,0x2000,0x4000,0x6000):
            for denorm in (0,0x8040):
                for row in cases:
                    r=self.compare(blob(0,5,row),env=env(0x1f80|rounding|denorm|0x04))
                    self.assertIn(b'NR_FLAGS=',r[2])
        # An empty loop preserves raw signaling NaNs without executing an FP
        # operation, even when exceptions are unmasked.
        r=self.compare(blob(9,2,cases[2]),env=env(0x1f00))
        self.assertEqual(r[-1][:32],words(cases[2][:4]))
        # Linux si_code distinguishes the first unmasked invalid/precision
        # exception. Compare errors and absent output, not just return code.
        for csr,row in [(0x1f00,cases[2]),(0x0f80,cases[-1])]:
            inp=self.d/'probe';inp.write_bytes(blob(0,5,row))
            probe=cmd(self.off,inp,self.d/'probe-out',env=env(csr))
            self.assertGreaterEqual(probe.returncode,101,probe)
            r=self.compare(blob(0,5,row),env=env(csr),rc=probe.returncode)
            self.assertIn(b'FPE=',r[2]);self.assertIsNone(r[-1])

    def test_spring_oracle_and_controls(self):
        self.build(BENCH.read_text())
        out=cmd(self.on).stdout
        self.assertEqual(out,cmd(self.off).stdout)
        p=[.12,-.37,.81,-.55];v=[.07,.91,-.5,.32];goal=[-.88,.19,.43,.22]
        for _ in range(400000):
            v=[a*.9997+(b-c)*.00037 for a,b,c in zip(v,goal,p)]
            p=[a+b*.0125 for a,b in zip(p,v)]
        self.assertEqual([float(x) for x in out.split()],p+v)
        if shutil.which('g++'):
            cpp=self.d/'cpp'
            q=cmd('g++','-O3','-fno-fast-math','-ffp-contract=off',BENCH.with_suffix('.cpp'),'-o',cpp)
            self.assertEqual(q.returncode,0,q.stderr);self.assertEqual(cmd(cpp).stdout,out)
        for flag in ('-O0','-O1','-O2','-Os'):
            self.assertEqual(self.cli('opt-report',BENCH,flag).stdout,self.cli('opt-report',BENCH,flag,OFF).stdout)
        self.assertEqual(self.cli('opt-report',BENCH,'--target','windows-x64').stdout,
                         self.cli('opt-report',BENCH,'--target','windows-x64',OFF).stdout)
        for source in ('extra-fp-registers/coupled.cicada','extra-fp-registers/room-explicit.cicada',
                       'packed-doubles/uv.nr','row-tiles/matrix.nr','packed-reductions/exposure.nr'):
            flags=('--ownership','checked') if source.endswith('room-explicit.cicada') else ()
            a=self.cli('opt-report',ROOT/'benchmarks'/source,*flags).stdout
            b=self.cli('opt-report',ROOT/'benchmarks'/source,*flags,OFF).stdout
            self.assertEqual(a,b)
        self.assertIn(b'direct native backend only',self.cli('build',BENCH,'--backend','c',OFF,'-o',self.on,ok=False).stderr)


if __name__=='__main__':unittest.main()
