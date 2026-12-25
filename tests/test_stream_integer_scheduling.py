"""Branchless wrapping stream updates and fixed-register quotient trees."""
import json
import platform
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import niral
from native_x64 import generate,NativeError
from optimizer import wrap,INT_MIN,INT_MAX

HOST=sys.platform.startswith('linux') and platform.machine().lower() in ('amd64','x86_64')
BRANCH='--no-branchless-integer-updates'
TREE='--no-scheduled-quotient-trees'
NONTRAP='scheduled_quotient_trees'
DELTA='branchless_integer_updates'
CLI=ROOT/'cicada.py'

def parsed(src):
    fs=niral.Parser(src).program();niral.Checker(fs).check();return fs

def proc(*args):
    return subprocess.run(list(map(str,args)),capture_output=True,timeout=40)

def quo(n,d):
    return -(abs(n)//d) if n<0 else n//d

def rem(n,d):
    return n-quo(n,d)*d

STREAM=''' :names
@0()i{
 h:=x5(x11(1));n:=x1(h)/24;
 for j in n{
  a:=x7(h,j*24);b:=x7(h,j*24+8);v:=x7(h,j*24+16);
  ?a<b{v+=100;}
  ?a>=b{v-=25;}
  ?a==0{v-=2147483648;}
  ?a!=b{v+=2147483647;}
  ?9223372036854775806<a{v+=3;}
  ?a<=-9223372036854775808{v-=7;}
  ?b>a{b+=13;}
  ?b==a{v+=9;}
  !a,b,v;
 }
 x4(h);^0;
}
'''
TREE_SRC=''' :names
@0()i{
 h:=x5(x11(1));n:=x1(h)/24;
 for j in n{
  a:=x7(h,j*24);b:=x7(h,j*24+8);c:=x7(h,j*24+16);
  %BODY%
 }
 x4(h);^0;
}
'''

@unittest.skipUnless(HOST,'native Linux x64')
class StreamIntegerScheduling(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name);self.data=self.d/'data'
        rng=random.Random(87);self.rows=[(a,b,c) for a in [INT_MIN,-1,0,1,INT_MAX] for b in [INT_MIN,-1,0,1,INT_MAX] for c in [INT_MIN,0,INT_MAX]]
        self.rows += [tuple(rng.randrange(INT_MIN,INT_MAX+1) for _ in range(3)) for _ in range(200)]
        self.data.write_bytes(b''.join(struct.pack('<3q',*r) for r in self.rows))
    def cli(self,*args):
        p=proc(sys.executable,CLI,*args);self.assertEqual(p.returncode,0,p.stderr);return p.stdout
    def build(self,src,*,want_branch=False,want_tree=False,packed=False):
        path=self.d/'p.cicada';path.write_text(src)
        stats=json.loads(self.cli('opt-report',path,'-O3'))['counts']
        self.assertEqual(stats.get(DELTA,0)>0,want_branch,stats)
        self.assertEqual(stats.get(NONTRAP,0)>0,want_tree,stats)
        self.exes=[]
        for n,flags in [('on',()),('off',(BRANCH,TREE)),('o0',('-O0',)),('c',('--backend','c'))]:
            e=self.d/n;self.cli('build',path,'-O3',*flags,'-o',e);self.exes.append(e)
        if packed:
            p,e=self.d/'packed.nb',self.d/'packed'
            self.cli('pack',path,'-o',p);self.cli('build',p,'-O3','-o',e)
            self.assertEqual(e.read_bytes(),self.exes[0].read_bytes())
        return stats
    def check(self,rows,error=None):
        want=(70 if error else 0,b''.join(f'{x}\n'.encode() for x in rows),
              b'Niral trap: '+error+b'\n' if error else b'')
        for e in self.exes:
            p=proc(e,self.data);self.assertEqual((p.returncode,p.stdout,p.stderr),want,(e,p))
    def test_signed_comparisons_and_wrapping_deltas_including_target_as_operand(self):
        stats=self.build(STREAM,want_branch=True,packed=True)
        self.assertGreaterEqual(stats[DELTA],6)
        result=[]
        for a,b,v in self.rows:
            v=wrap(v+100*(a<b)-25*(a>=b)-(1<<31)*(a==0)+2147483647*(a!=b)+3*(a==INT_MAX)-7*(a==INT_MIN))
            if b>a:b=wrap(b+13)
            v=wrap(v+9*(b==a));result.extend((a,b,v))
        self.check(result)
    def test_multiple_storage_classes_and_equal_delta_path(self):
        # Change register pressure with extra live values and compare the
        # update target itself against the field (including both orientations).
        src=TREE_SRC.replace('%BODY%','''u:=a+b;v:=a-c;w:=b+c;p:=a*b;q:=b*c;t:=c*a;
          ?a<=b{a-=1;}?c>b{b+=2;}?a>=c{c-=2147483648;}
          !a,b,c,u,v,w,p,q,t;''')
        self.build(src,want_branch=True)
        rows=[]
        for a,b,c in self.rows:
            extra=[wrap(x) for x in (a+b,a-c,b+c,a*b,b*c,c*a)]
            if a<=b:a=wrap(a-1)
            if c>b:b=wrap(b+2)
            if a>=c:c=wrap(c-(1<<31))
            rows.extend((a,b,c,*extra))
        self.check(rows)
    def test_full_range_quotient_and_remainder_more_than_one_use(self):
        for d in (3,8,10,97,2147483649,INT_MAX):
            # Reuse the same exact quotient or remainder more than once;
            # wrap the numerator before dividing and test both signs.
            body=f'z:=(a*b-c)*3+((a+c)/{d})*7-((a+c)/{d})+b;!z;'
            self.build(TREE_SRC.replace('%BODY%',body),want_tree=True,packed=d==97)
            self.check([wrap(wrap(wrap(a*b)-c)*3+quo(wrap(a+c),d)*6+b) for a,b,c in self.rows])
            body=f'z:=(a*b-c)%{d}*17-(b*c-a)*9;!z;'
            self.build(TREE_SRC.replace('%BODY%',body),want_tree=True)
            self.check([wrap(rem(wrap(a*b-c),d)*17-(b*c-a)*9) for a,b,c in self.rows])
    def test_residual_bounded_reciprocals_and_register_pressure(self):
        # Force one wide signed remainder and one separate unsigned bounded
        # remainder, with deeply nested subtraction and product trees.
        body='''p:=j;u:=p%7;v:=p/11;
          z:=(((a+b)*(b+c)-(a*c-b*b))*((a-c)*(b-c)-(a+b)*(a+b)))-
              (((a%97)+(p%13))*((v+p/17)*(u+p%19)))+c;
          !z;'''
        stats=self.build(TREE_SRC.replace('n:=x1(h)/24','n:=275').replace('%BODY%',body),want_tree=True)
        self.assertGreater(stats.get('bounded_reciprocal_operations',0),0)
        expected=[]
        for p,(a,b,c) in enumerate(self.rows):
            u=p%7;v=p//11
            z=((a+b)*(b+c)-(a*c-b*b))*((a-c)*(b-c)-(a+b)*(a+b))-((rem(a,97)+p%13)*((v+p//17)*(u+p%19)))+c
            expected.append(wrap(z))
        self.check(expected)
    def test_effects_traps_and_multiple_wide_sites_stay_original(self):
        self.data.write_bytes(struct.pack('<3q',INT_MIN,0,7))
        for body,err,expected in [
            ('!77;z:=(a/b)*3+(c/97)*5;!z;',b'division by zero',[77]),
            ('!77;z:=(a/-1)*3+(c/97)*5;!z;',b'division overflow',[77]),
            ('!77;z:=x7(h,24)*3+(c/97)*5;!z;',b'buffer access out of bounds',[77]),
            ('!77;z:=(a/10)*3+(c%97)*5;!z;',None,[77,wrap(quo(INT_MIN,10)*3+rem(7,97)*5)])]:
            self.build(TREE_SRC.replace('%BODY%',body));self.check(expected,err)
        # A branch with actual work in either arm is not a wrapping delta.
        for b in ['?a<b{c+=1;}:{c-=1;}!c;', '?a<b{c+=b;}!c;',
                  '?a<b{c+=1;!c;}!c;', '?a/b<c{c+=1;}!c;']:
            self.build(TREE_SRC.replace('%BODY%',b))
    def test_zero_trip_and_prior_effects_survive(self):
        self.data.write_bytes(b'')
        self.build(STREAM,want_branch=True);self.check([])
        self.data.write_bytes(struct.pack('<3q',0,0,INT_MAX))
        src=STREAM.replace('?a<b{v+=100;}','!11;?a<b{v+=100;}').replace('?a>=b{v-=25;}','!13;?a>=b{v-=25;}').replace('!a,b,v;','!a,b,v;!x7(h,24);')
        self.build(src,want_branch=True)
        expected=wrap(INT_MAX-25-(1<<31)+9);self.check([11,13,0,0,expected],b'buffer access out of bounds')
    def test_disabled_targets_and_no_buffer_condition(self):
        pure=''' :names
        @0()i{a:=x10();b:=x10();?a>b{a+=3;}!a;!a*3+(b%97)*2;^0;}
        '''
        self.build(pure,want_tree=True)
        for kwargs in [dict(opt='0'),dict(opt='1'),dict(opt='2'),dict(opt='s'),dict(batch_workers=2),
                       dict(register_arithmetic=False)]:
            stats={};a=generate(parsed(STREAM),report=stats,**kwargs)
            b=generate(parsed(STREAM),branchless_integer_updates=False,scheduled_quotient_trees=False,**kwargs)
            self.assertNotIn(DELTA,stats);self.assertEqual(a,b)
        for target in ['windows-x64','linux-x64']:
            kwargs=dict(target=target,freestanding=target=='linux-x64')
            src='@1(ii)i=$0*3+($1%97)*7; @0()i=0;'
            a=generate(parsed(src),**kwargs)
            b=generate(parsed(src),branchless_integer_updates=False,scheduled_quotient_trees=False,**kwargs)
            self.assertEqual(a,b)

if __name__=='__main__':unittest.main()
