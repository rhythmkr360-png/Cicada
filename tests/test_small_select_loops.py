"""Strict semantics and bounded growth for native small-loop specialization."""
import json
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import niral
from native_x64 import generate
from optimizer import walk
from small_select_loops import apply

HOST=sys.platform.startswith('linux') and platform.machine().lower() in ('amd64','x86_64')
CLI=ROOT/'cicada.py'
OFF='--no-small-select-loops'
METRIC='specialized_small_loops'
FLOW=""":names
@0(){
 seed:=x10();c:=seed;j:=-2;
 ~j<2{
  q:=j;
  ?q%2==0{c=c*3+q;}: {c=c-q;}
  ?q<0{c+=9;}: {c-=4;}
  ?seed>1{q=99;}
  ?q==1{c+=100;}
  !c;j+=1;
 }
 !j;^0;
}
"""
PURE='@0()i{$1:=0;$0:=0;~$0<4{?$0%2==0{$1=$1+3;}?$0>=2{$1=$1+7;}$0=$0+1;}^$1;}'


def cmd(*args,env=None):
    return subprocess.run(list(map(str,args)),capture_output=True,timeout=60,env=env)


def parsed(src):
    fs=niral.Parser(src).program()
    niral.Checker(fs).check()
    return fs


def images(src,**kwargs):
    out=[]
    for enabled in (False,True):
        counts={}
        img=generate(parsed(src),target='linux-x64',report=counts,
                     small_select_loops=enabled,**kwargs)
        out.append((img,counts))
    return out


class SelectProof(unittest.TestCase):
    def test_budget_private_clones_and_stable_source(self):
        f=parsed(PURE)[0]
        original=niral.pack([f])
        for budget in ([0,10000],[4096,0],[5,10000],[4096,5]):
            stats={};self.assertIs(apply(f,stats,budget),f);self.assertFalse(stats)
        stats={};b=[4096,32768];new=apply(f,stats,b)
        self.assertEqual(stats[METRIC],1);self.assertEqual(stats['specialized_index_conditions'],8)
        self.assertGreaterEqual(min(b),0);self.assertEqual(niral.pack([f]),original)
        copies=new.body.a[0][2].a[0];self.assertEqual(len(copies),4)
        seen=set()
        for body in copies:
            ids={id(n) for n in walk(body)}
            self.assertFalse(seen&ids);seen.update(ids)
        self.assertTrue(any(n.op=='while' for n in walk(f.body)))
        self.assertFalse(any(n.op=='while' for n in walk(new.body)))

    def test_dynamic_shape_false_profitability_and_abi_fallbacks(self):
        # Nonliteral/mutating bound, unknown/duplicate/nested increment, one
        # rather than two varying decisions, and candidate beyond growth cap.
        for src in (
            FLOW.replace('j:=-2','j:=seed-3'),
            FLOW.replace('j:=-2','bound:=seed+1;j:=-2').replace('~j<2','~j<bound'),
            FLOW.replace('j:=-2','bound:=2;j:=-2').replace('~j<2','~j<bound').replace('j+=1;','bound-=1;j+=1;'),
            FLOW.replace('j+=1;','j+=seed;'),
            FLOW.replace('j+=1;','?seed>1{j+=1;}j+=1;'),
            FLOW.replace('j+=1;','?seed>0{j+=1;}'),
            FLOW.replace('~j<2','~j<12'),
            FLOW.replace('?q%2==0','?seed>1'),
            FLOW.replace('!c;j+=1;',('c=c*c+seed;'*100)+'!c;j+=1;'),
        ):
            with self.subTest(src=src):
                old,new=images(src);self.assertEqual(old[0],new[0]);self.assertNotIn(METRIC,new[1])
        for kwargs in ({'opt':o} for o in ('0','1','2','s')):
            old,new=images(PURE,**kwargs);self.assertEqual(old[0],new[0]);self.assertNotIn(METRIC,new[1])
        for target,free,workers in [('windows-x64',False,1),('linux-x64',True,1),('linux-x64',False,8)]:
            stats={}
            args=dict(target=target,freestanding=free,batch_workers=workers)
            old=generate(parsed(PURE),small_select_loops=False,**args)
            new=generate(parsed(PURE),report=stats,**args)
            self.assertEqual(old,new);self.assertNotIn(METRIC,stats)


@unittest.skipUnless(HOST,'native Linux x86-64')
class SelectExecution(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
        self.src=self.d/'app.cicada';self.off=self.d/'off';self.on=self.d/'on'

    def cli(self,*args):
        p=cmd(sys.executable,CLI,*args);self.assertEqual(p.returncode,0,p.stderr);return p

    def build(self,src):
        self.src.write_text(src)
        for exe,flags in ((self.on,()),(self.off,(OFF,))):
            self.cli('build',self.src,'-O3',*flags,'-o',exe)
        r=json.loads(self.cli('opt-report',self.src,'-O3').stdout)['counts']
        self.assertGreater(r.get(METRIC,0),0,r)
        self.assertNotEqual(self.on.read_bytes(),self.off.read_bytes())

    def compare(self,*args,env=None,rc=0):
        results=[]
        for exe in (self.off,self.on):
            p=cmd(exe,*args,env=env);results.append((p.returncode,p.stdout,p.stderr))
        self.assertEqual(*results);self.assertEqual(results[0][0],rc,results[0])
        return results[0]

    def test_alias_scope_join_and_packed_source_parity(self):
        self.build(FLOW)
        for extra in range(4):
            seed=1+extra;c=seed;expected=[]
            for q in range(-2,2):
                c=c*3+q if q%2==0 else c-q;c+=9 if q<0 else -4
                if seed==1 and q==1:c+=100
                expected.append(c)
            expected.append(2)
            out=self.compare(*(['x']*extra))[1]
            self.assertEqual(list(map(int,out.split())),expected)
        p=self.d/'packed.nb';self.cli('pack',self.src,'-o',p)
        for exe,flags in ((self.on,()),(self.off,(OFF,))):
            b=self.d/'from-pack';self.cli('build',p,'-O3',*flags,'-o',b)
            self.assertEqual(exe.read_bytes(),b.read_bytes())
        e=self.d/'c';self.cli('build',self.src,'--backend','c','-o',e)
        self.assertEqual(cmd(e).stdout,cmd(self.on).stdout)
        fail=cmd(sys.executable,CLI,'build',self.src,'--backend','c',OFF,'-o',e)
        self.assertNotEqual(fail.returncode,0);self.assertIn(b'direct native backend only',fail.stderr)

    def test_signed_boundaries_turnover_and_counter_liveout(self):
        for lo,hi in ((-(1<<63),-(1<<63)+4),((1<<63)-5,(1<<63)-1),(-3,1)):
            src=(':names @0(){j:='+str(lo)+'; ~j<'+str(hi)+'{!j;'
                 '?j%2==0{!10;}?j>='+str(lo+2)+'{!20;}j+=1;}!j;^0;}')
            self.build(src)
            want=[]
            for j in range(lo,hi):
                want.append(j)
                if j%2==0:want.append(10)
                if j>=lo+2:want.append(20)
            self.assertEqual(list(map(int,self.compare()[1].split())),want+[hi])

    def test_short_circuit_effects_early_return_and_first_error(self):
        start=':names @0(){z:=x0(0);for j in 4{?j%2==0{!10+j;}?j>=2{!20+j;}'
        end='}^0;}'
        for mid,rc,want,err in [
            ('?j==1{^17;}!j;',17,[10,0],b''),
            ('?j<0&&x2(z,0)==0{!99;}!j;',0,[10,0,1,12,22,2,23,3],b''),
            ('?j==1&&x2(z,0)==0{!99;}!j;',70,[10,0],b'buffer access out of bounds'),
            ('?j==1{!j/(j-1);}?j==2{!x2(z,0);}!j;',70,[10,0],b'division by zero'),
            ('?j==1{!(-9223372036854775808%(j-2));} !j;',0,[10,0,0,1,12,22,2,23,3],b''),
            ('?j==1{!(-9223372036854775808/(j-2));}!j;',70,[10,0],b'division overflow'),
        ]:
            with self.subTest(mid=mid):
                self.build(start+mid+end);_,out,stderr=self.compare(rc=rc)
                self.assertEqual(list(map(int,out.split())),want)
                self.assertIn(err,stderr)

    @unittest.skipUnless(shutil.which('cc'),'C compiler for MXCSR fixture')
    def test_binary64_outputs_flags_and_unmasked_trap_order(self):
        src=''' :names @0(){
 data:=x5(x11(1));a:=x16(data,0);b:=x16(data,8);out:=x0(32);
 for j in 4{
  ?j%2==0{a+=b;}:{a-=b;}
  ?j>=2{a=a/b;}:{a=a*b;}
  x17(out,j*8,a);
 }
 x6(x11(2),out);^0;
}'''
        self.build(src)
        c=self.d/'mx.c';so=self.d/'mx.so'
        c.write_text(r"""
#define _GNU_SOURCE
#include <signal.h>
#include <stdlib.h>
#include <unistd.h>
#include <xmmintrin.h>
static void trapped(int s,siginfo_t *i,void *c) {
 (void)s;(void)c;char x='0'+(i->si_code&15); write(2,&x,1); _exit(100+i->si_code);
}
__attribute__((constructor)) static void setup(void){
 struct sigaction sa={0};sa.sa_sigaction=trapped;sa.sa_flags=SA_SIGINFO;
 sigaction(SIGFPE,&sa,0);_mm_setcsr(strtoul(getenv("CICADA_CSR"),0,0));
}
__attribute__((destructor)) static void flags(void){
 unsigned v=_mm_getcsr()&63;char c[2]={'A'+(v>>4),'A'+(v&15)};write(2,c,2);
}
""")
        q=cmd('cc','-O2','-shared','-fPIC',c,'-o',so);self.assertEqual(q.returncode,0,q.stderr)
        inp=self.d/'in';dst=self.d/'out'
        def pair(bits,csr):
            inp.write_bytes(struct.pack('<QQ',*bits));got=[]
            for exe in (self.off,self.on):
                dst.unlink(missing_ok=True)
                q=cmd(exe,inp,dst,env={**os.environ,'CICADA_CSR':str(csr),'LD_PRELOAD':str(so)})
                got.append((q.returncode,q.stderr,dst.read_bytes() if dst.exists() else None))
            self.assertEqual(*got);return got[0]
        rows=[(0x8000000000000000,0),(1,0x8000000000000001),
              (0x7ff8000000000031,0xfff80000000000a2),
              (0x7ff0000000000011,0x3ff0000000000000),
              (0x3fe0000000000000,0x3fd5555555555555)]
        for rnd in (0,0x2000,0x4000,0x6000):
            for denorm in (0,0x8040):
                for row in rows:
                    rc,flags,raw=pair(row,0x1f80|rnd|denorm|4)
                    self.assertEqual(rc,0);self.assertEqual(len(flags),2);self.assertEqual(len(raw),32)
        for bits,csr in [(rows[3],0x1f00),(rows[-1],0x0f80)]:
            rc,code,raw=pair(bits,csr);self.assertGreaterEqual(rc,101)
            self.assertEqual(len(code),1);self.assertIsNone(raw)


if __name__=='__main__':unittest.main()
