"""Borrowed volatile local XMMs: ABI, exact IEEE bits and fallback gates."""
import json
import os
import platform
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
CLI=ROOT/'cicada.py'
HOST=sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64','amd64')
OFF='--no-extra-fp-registers'
BENCH=ROOT/'benchmarks/extra-fp-registers'


def call(*args,env=None):
    return subprocess.run(list(map(str,args)),capture_output=True,timeout=30,env=env)


def wide_program(deep=False,ordinary=False):
    # More than six integer and eight FP ABI arguments, interleaved.
    # The 12 floating values remain distinct, live across runtime allocation,
    # checked buffer reads/writes, free, and printf. Force a real leaf call.
    params=[];args=[];offset=0
    for j in range(12):
        if j<9:
            params.append(f'n{j}:i');args.append(f'x7(data,{offset})');offset+=8
        params.append(f'a{j}:d');args.append(f'x16(data,{offset})');offset+=8
    params.append('out:i');args.append('out')
    assignments=''.join(f'x17(out,{8*j},{vec}.{lane});' for j,(vec,lane) in enumerate((v,l) for v in 'pquv' for l in 'xyz'))
    extra='p.x=p.x+(p.y+(p.z+(q.x+(q.y+(q.z+(u.x+u.y))))));' if deep else ''
    ordinary_call='nested(j%3);' if ordinary else ''
    helper='@2:nested(n:i)i{?n==0{^0;}^nested(n-1)+1;}\n' if ordinary else ''
    source=f''':names
{helper}@1:calc({','.join(params)})i{{
 p:=v3(a0,a1,a2);q:=v3(a3,a4,a5);u:=v3(a6,a7,a8);v:=v3(a9,a10,a11);
 for j in n0{{
  p=p*0.997+u*0.002;q=q*0.998+v*0.003;
  u=u*0.996-p*0.004;v=v*0.995-q*0.005;
  p=p+q*0.000031;q=q-p*0.000017;
  ?j%19==0{{u=u+cross(p,q)*0.00002;v=v+cross(q,u)*0.000013;}}
  {extra}{ordinary_call}
 }}
 tmp:=x0(8);x17(tmp,0,p.x);p.x=x16(tmp,0);x4(tmp);
 !n0;
 {assignments}
 ^n1+n2+n3+n4+n5+n6+n7+n8;
}}
@0()i{{data:=x5(x11(1));out:=x0(104);x8(out,96,calc({','.join(args)}));x6(x11(2),out);^0;}}
'''
    return source


def input_blob(words,rounds=61):
    result=b''
    for j,w in enumerate(words):
        if j<9:result+=struct.pack('<q',rounds if j==0 else -4000000000+17*j)
        result+=struct.pack('<Q',w)
    return result


def finite_oracle(values,rounds):
    """Ordinary Python binary64, same ordered lane operations, no FMA."""
    p,q,u,v=(list(values[j:j+3]) for j in range(0,12,3))
    def cross(a,b):return [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]]
    for j in range(rounds):
        p=[a*.997+b*.002 for a,b in zip(p,u)]
        q=[a*.998+b*.003 for a,b in zip(q,v)]
        u=[a*.996-b*.004 for a,b in zip(u,p)]
        v=[a*.995-b*.005 for a,b in zip(v,q)]
        p=[a+b*.000031 for a,b in zip(p,q)]
        q=[a-b*.000017 for a,b in zip(q,p)]
        if j%19==0:
            u=[a+b*.00002 for a,b in zip(u,cross(p,q))]
            v=[a+b*.000013 for a,b in zip(v,cross(q,u))]
    return struct.pack('<12d',*p,*q,*u,*v)


@unittest.skipUnless(HOST,'native Linux x86-64')
class ExtraFPRegisters(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
        self.src=self.d/'input.cicada';self.on=self.d/'on';self.off=self.d/'off'

    def cli(self,*args,ok=True):
        r=call(sys.executable,CLI,*args)
        self.assertEqual(r.returncode,0 if ok else 2,(args,r.stdout,r.stderr));return r

    def build(self,source=None,extra=(),expect=True):
        if source is not None:self.src.write_text(source)
        self.cli('build',self.src,'-O3',*extra,'-o',self.on)
        self.cli('build',self.src,'-O3',OFF,*extra,'-o',self.off)
        report=json.loads(self.cli('opt-report',self.src,'-O3',*extra).stdout)['counts']
        self.assertEqual(bool(report.get('borrowed_volatile_float_slots')),expect,report)
        self.assertEqual(json.loads(self.cli('opt-report',self.src,'-O3',OFF,*extra).stdout)['counts'].get('borrowed_volatile_float_slots',0),0)
        return report

    def compare(self,blob,env=None,rc=0):
        inp=self.d/'data';out=self.d/'raw';inp.write_bytes(blob);results=[]
        for exe in (self.off,self.on):
            out.unlink(missing_ok=True);q=call(exe,inp,out,env=env)
            results.append((q.returncode,q.stdout,q.stderr,out.read_bytes() if out.exists() else None))
        self.assertEqual(*results);self.assertEqual(results[0][0],rc,results)
        return results[0]

    def test_interleaved_stack_abi_runtime_preservation_and_packed_parity(self):
        report=self.build(wide_program())
        self.assertGreaterEqual(report['borrowed_volatile_float_slots'],1)
        rng=random.Random(71961)
        for _ in range(10):
            vals=[rng.uniform(-3,3) for _ in range(12)]
            words=[struct.unpack('<Q',struct.pack('<d',v))[0] for v in vals]
            r=self.compare(input_blob(words))
            self.assertEqual(r[1],b'61\n');self.assertEqual(len(r[-1]),104)
            self.assertEqual(r[-1][:96],finite_oracle(vals,61))
            self.assertEqual(struct.unpack_from('<q',r[-1],96)[0],sum(-4000000000+17*j for j in range(1,9)))
        packed=self.d/'input.nb';self.cli('pack',self.src,'-o',packed)
        for flags,exe in (((),self.on),((OFF,),self.off)):
            other=self.d/'packed-exe';self.cli('build',packed,'-O3',*flags,'-o',other)
            self.assertEqual(exe.read_bytes(),other.read_bytes())
        report2=json.loads(self.cli('opt-report',packed).stdout)['counts']
        self.assertEqual(report,report2)

    def test_scratch_budget_and_nonleaf_fallback(self):
        self.src.write_text(wide_program(deep=True))
        # Deep RHS pressure may reduce or entirely eliminate borrowing.
        self.cli('build',self.src,'-O3','-o',self.on)
        self.cli('build',self.src,'-O3',OFF,'-o',self.off)
        deep=json.loads(self.cli('opt-report',self.src).stdout)['counts']
        self.assertLess(deep.get('borrowed_volatile_float_slots',0),4)
        data=input_blob([struct.unpack('<Q',struct.pack('<d',(j-4)/7))[0] for j in range(12)],rounds=19)
        self.compare(data)
        self.build(wide_program(ordinary=True),expect=False)
        self.assertEqual(self.on.read_bytes(),self.off.read_bytes());self.compare(data)

    def test_disabled_other_levels_targets_and_specialized_loops(self):
        src=BENCH/'coupled.cicada'
        for flag in ('-O0','-O1','-O2','-Os'):
            a=self.cli('opt-report',src,flag).stdout;b=self.cli('opt-report',src,flag,OFF).stdout
            self.assertEqual(a,b)
        a=self.cli('opt-report',src,'--target','windows-x64').stdout
        b=self.cli('opt-report',src,'--target','windows-x64',OFF).stdout
        self.assertEqual(a,b)
        for path in ('packed-doubles/uv.nr','row-tiles/matrix.nr','packed-reductions/exposure.nr'):
            a=self.cli('opt-report',ROOT/'benchmarks'/path).stdout
            b=self.cli('opt-report',ROOT/'benchmarks'/path,OFF).stdout
            self.assertEqual(a,b)
        self.assertIn(b'direct native backend only',self.cli('build',src,'--backend','c',OFF,'-o',self.on,ok=False).stderr)
        # Same high-pressure pure calculation, but no hosted prints/runtime.
        text=src.read_text().replace(' !p.x,p.y,p.z,q.x,q.y,q.z,u.x,u.y,u.z,v.x,v.y,v.z;','').replace('@0(){!integrate(200000);^0;}','@0(){^i(integrate(200000));}')
        self.src.write_text(text)
        for flag,out in (((),self.on),((OFF,),self.off)):
            self.cli('build',self.src,'--target','linux-x64','--freestanding',*flag,'-o',out)
        self.assertEqual(self.on.read_bytes(),self.off.read_bytes())

    @unittest.skipUnless(shutil.which('cc'),'optional C compiler for MXCSR setup')
    def test_raw_nan_signed_zero_rounding_flags_and_unmasked_traps(self):
        self.build(wide_program())
        c=self.d/'mx.c';so=self.d/'mx.so'
        c.write_text(r'''
#include <xmmintrin.h>
#include <stdlib.h>
#include <unistd.h>
__attribute__((constructor)) static void setup(void){_mm_setcsr((unsigned)strtoul(getenv("NRMX"),0,0));}
__attribute__((destructor)) static void read_flags(void){
 unsigned x=_mm_getcsr()&63;const char *digits="0123456789abcdef";char msg[]="NR_FLAGS=00\n";
 msg[9]=digits[x/16];msg[10]=digits[x%16];write(2,msg,sizeof(msg)-1);
}
''')
        q=call('cc','-O2','-shared','-fPIC',c,'-o',so);self.assertEqual(q.returncode,0,q.stderr)
        env=lambda x:{**os.environ,'LD_PRELOAD':str(so),'NRMX':str(x)}
        I=0x7ff0000000000000;S=1<<63;Q=1<<51
        edges=[0,S,1,S|1,0x0010000000000000,I-1,I,S|I,I|Q|31,I|Q|51,I|95,S|I|57]
        rng=random.Random(73048)
        rows=[edges,list(reversed(edges)),[rng.getrandbits(64) for _ in range(12)],
              [struct.unpack('<Q',struct.pack('<d',(i-5)/11))[0] for i in range(12)]]
        for rounding in (0,0x2000,0x4000,0x6000):
            for denorm in (0,0x8040):
                for words in rows:
                    with self.subTest(rounding=rounding,denorm=denorm):
                        r=self.compare(input_blob(words,rounds=7),env=env(0x1f80|rounding|denorm|4))
                        self.assertIn(b'NR_FLAGS=',r[2])
        # Both scalar schedules must still take the same first synchronous
        # exception, rather than introducing a speculative packed lane.
        self.compare(input_blob([I|31]+[0x3ff0000000000000]*11,rounds=1),env=env(0x1f00),rc=-8)
        self.compare(input_blob([0x3ff0000000000000]*12,rounds=1),env=env(0x0f80),rc=-8)


if __name__=='__main__':unittest.main()
