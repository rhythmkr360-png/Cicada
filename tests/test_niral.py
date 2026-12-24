import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT/'niral.py'
DEMO = ROOT/'examples'/'demo.nr'

class NiralTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d=Path(self.tmp.name)

    def file(self,s,name='x.nr'):
        f=self.d/name
        f.write_text(s,encoding='utf-8')
        return f

    def cmd(self,*args,code=0):
        p=subprocess.run([sys.executable,str(CLI),*map(str,args)],text=True,capture_output=True)
        self.assertEqual(p.returncode,code,p.stdout+p.stderr)
        return p

    def test_demo_native(self):
        self.assertEqual(self.cmd('run',DEMO).stdout,'42\n5050\n6\n144\n3\n')
        self.assertIn('7/7 passed',self.cmd('test',DEMO).stdout)

    def test_pack_roundtrip_exact(self):
        b=self.d/'demo.nb'; t=self.d/'demo.nr'; b2=self.d/'again.nb'
        self.cmd('pack',DEMO,'-o',b)
        self.cmd('unpack',b,'-o',t)
        self.cmd('pack',t,'-o',b2)
        self.assertEqual(b.read_bytes(),b2.read_bytes())
        self.assertLess(b.stat().st_size,t.stat().st_size)
        self.assertEqual(self.cmd('run',b).stdout,self.cmd('run',t).stdout)
        self.assertIn('7/7 passed',self.cmd('test',b).stdout)

    def test_many_args(self):
        f=self.file('@1('+'i'*33+')i=$32\n@0()i{!@1('+','.join(str(i) for i in range(33))+');^0;}')
        b=self.d/'many.nb'
        self.cmd('pack',f,'-o',b)
        self.assertEqual(self.cmd('run',b).stdout,'32\n')

    def test_index_and_dependencies(self):
        obj=json.loads(self.cmd('inspect',DEMO,4,'--deps').stdout)
        self.assertEqual(len(obj),1)
        self.assertEqual(obj[0]['calls'],[4])
        self.assertIn('@0()i:1,2,3,4,5!',self.cmd('index',DEMO,'--tiny').stdout)
        self.assertEqual(self.cmd('inspect',DEMO,1,'--tiny').stdout,'@1(ii)i=$0+$1\n')

    def test_targeted_patch(self):
        f=self.file('# keep comment\n@1(ii)i=$0+$1 # keep trailing\n@0()i{!@1(2,3);^0;}\n')
        before=f.read_text()
        old=json.loads(self.cmd('inspect',f,1).stdout)[0]['sha256']
        self.cmd('patch',f,1,'--expect',old,'--expr','$0*$1')
        self.assertEqual(f.read_text(),before.replace('$0+$1','$0*$1'))
        self.assertEqual(self.cmd('run',f).stdout,'6\n')
        after=f.read_bytes()
        self.cmd('patch',f,1,'--expect',old,'--expr','$0-$1',code=2)
        self.cmd('patch',f,1,'--expr','T',code=2)
        self.cmd('patch',f,1,'--definition','@2(ii)i=$0+$1',code=2)
        self.assertEqual(f.read_bytes(),after)

    def test_packed_patch(self):
        f=self.file('@1(i)i=$0+1\n@0()i{!@1(5);^0;}')
        b=self.d/'x.nb'
        self.cmd('pack',f,'-o',b)
        self.cmd('patch',b,1,'--expr','$0+2')
        self.assertEqual(self.cmd('run',b).stdout,'7\n')

    def test_scope_and_types(self):
        invalid=[
          '@0()i=$0',
          '@0()i=T',
          '@0()i{?T{^0;}}',
          '@0()i{$0:=1;$0:=2;^0;}',
          '@0()i{?T{$0:=1;}^$0;}',
          '@0()i{^0;!1;}',
          '@1(i)i=$0\n@0()i=@1(T)',
          '@0()i=@9()',
          '@0()i=@0()',
          '@0()b=T',
          '@1()i=1\n&1=T',
          '@0()i=9223372036854775808',
          '@0()i=i(1e999)',
          '@0()i=1+F',
          '@0()i{2;}',
        ]
        for s in invalid:
            with self.subTest(source=s): self.cmd('check',self.file(s),code=2)

    def test_lexical_scopes_and_casts(self):
        f=self.file('@0()i{$0:=1;?T{$1:d=d($0)+2.5;!$1;}!i(3.9);!b(0);^0;}')
        self.assertEqual(self.cmd('run',f).stdout,'3.5\n3\nfalse\n')

    def test_order_short_circuit(self):
        f=self.file('@1(i)i{!$0;^$0;}\n@0()i{!@1(1)+@1(2);!F&&(@1(9)==9);!T||(@1(9)==9);^0;}')
        self.assertEqual(self.cmd('run',f).stdout,'1\n2\n3\nfalse\ntrue\n')

    def test_wrap_and_traps(self):
        f=self.file('@0()i{!9223372036854775807+1;!-(-9223372036854775808);!-9223372036854775808%-1;^0;}')
        self.assertEqual(self.cmd('run',f).stdout,'-9223372036854775808\n-9223372036854775808\n0\n')
        for expr in ['1/0','1%0','-9223372036854775808/-1','i(1e30)']:
            with self.subTest(expr=expr):
                p=self.cmd('run',self.file('@0()i='+expr),code=70)
                self.assertIn('Niral trap:',p.stderr)

    def test_invalid_binary(self):
        b=self.d/'x.nb'
        self.cmd('pack',DEMO,'-o',b)
        ok=b.read_bytes()
        for data in [ok[:-1],ok+b'\x00',b'NRL\x01\xff'*5,b'NRL\x01\x01\x00\x00']:
            b.write_bytes(data)
            self.cmd('check',b,code=2)

    def test_failure_test_exit(self):
        self.cmd('test',self.file('&123=F'),code=1)

    def test_compilation_output_protection(self):
        f=self.file('@0()i=0')
        self.cmd('build',f,'-o',f,code=2)
        self.assertEqual(f.read_text(),'@0()i=0')

if __name__=='__main__':
    unittest.main(verbosity=2)
