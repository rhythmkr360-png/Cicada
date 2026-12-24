"""Implicit named script entry: source/wire equality, scope and project guards."""
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest
import niral as nr
import ai_context as ac

ROOT=Path(__file__).resolve().parents[1]
CLI=ROOT/'niral.py'
HOST=sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64','amd64')

def parse(src,ownership='checked'):
    fs=nr.Parser(src).program();nr.Checker(fs).check(ownership);return fs

class Scripts(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
    def cli(self,*args,code=0):
        q=subprocess.run([sys.executable,CLI,*map(str,args)],capture_output=True,timeout=30)
        self.assertEqual(q.returncode,code,(q.args,q.stdout,q.stderr));return q
    def test_bare_loop_exact_explicit_ast_and_legacy(self):
        simple='for j in 5{!j;}'
        fs=parse(simple);self.assertEqual(len(fs),1);f=fs[0]
        self.assertEqual((f.id,f.args,f.ret,f.script),(0,'','i',True))
        self.assertTrue(f.named)
        self.assertEqual(nr.pack(fs),nr.pack(parse(':names @0()i{'+simple+'^0;}')))
        self.assertEqual(nr.pack(fs),nr.pack(parse('# header comment\n'+simple+'\n# ending')))
        binary=nr.parse_bytes(nr.pack(fs))[0]
        self.assertFalse(binary[0].script)
        self.assertEqual(nr.pack(binary),nr.pack(fs))
        self.assertFalse(parse('# numeric\n@0()i=0')[0].script)
        self.assertFalse(parse(':names @0()i=0')[0].script)
        self.assertEqual(parse(' # only trivia\n'),[])
        self.assertEqual(nr.pack(parse('@1(ii)i=$0+$1')).hex(),'4e524c0101011105114041')
    def test_definitions_precede_script_and_explicit_entry_guards(self):
        source=':names\n@1:twice(v:i)i=v*2\n&2=twice(3)==6\ntotal:=0;for j in 5{total+=twice(j);}!total;'
        wrapper=':names\n@1:twice(v:i)i=v*2\n&2=twice(3)==6\n@0()i{total:=0;for j in 5{total+=twice(j);}!total;^0;}'
        self.assertEqual(nr.pack(parse(source)),nr.pack(parse(wrapper)))
        self.assertEqual([f.id for f in parse(source)],[1,2,0])
        self.assertTrue(parse(':names @1(v:i)i=v; @1(2);')[1].script)
        for bad in (':names @0()i=0 !2;',':names @0()i=1; for j in 2{!j;}',
                    'for j in 2{!j;} @1()i=7','!2; &3=T','@1()i=0 !2;',
                    '@1:twice(v:i)i=v*2\n!twice(2);','^0;!2;','for j in 2{!j;}!j;',
                    '!missing;','x:=1.5;^x;'):
            with self.subTest(src=bad),self.assertRaises(nr.Error):parse(bad)
        self.assertEqual(nr.pack(parse('?T{^3;}:{^4;}')),nr.pack(parse(':names @0()i{?T{^3;}:{^4;}}')))
        self.assertEqual(nr.pack(parse('?F{^3;}')),nr.pack(parse(':names @0()i{?F{^3;}^0;}')))
        self.assertEqual(nr.pack(parse('^5;')),nr.pack(parse('@0()i{^5;}')))
    def test_context_slice_and_exact_fragment(self):
        p=self.d/'main.nr';original='# hi\nfor j in 5{!j;}\n';p.write_text(original)
        q=json.loads(self.cli('ai-context',p,'--target','0','--ownership','checked','--mode','slice','--json').stdout)
        self.assertIn('Top-level script',q['model_text'])
        self.assertEqual(q['units'][0]['source'],original)
        self.assertEqual(q['targets'][0]['ids'],['@0'])
        flags=['--ownership','checked','--expect',q['targets'][0]['sha256'],'--expect-context',q['snapshot_sha256']]
        self.cli('patch',p,'0','--replace','["5","3"]',*flags)
        self.assertEqual(p.read_text(),original.replace('5','3'))
        self.cli('patch',p,'0','--replace','["3","4"]',*flags,code=2)
        q=json.loads(self.cli('ai-context',p,'--target','0','--ownership','checked','--json').stdout)
        # A guarded named patch cannot secretly change the implicit source
        # declaration into an explicit function with the same numeric ID.
        self.cli('patch',p,'0','--definition','@0()i=0','--ownership','checked',
                 '--expect',q['targets'][0]['sha256'],'--expect-context',q['snapshot_sha256'],code=2)
        self.assertEqual(p.read_text(),original.replace('5','3'))
    def test_project_root_and_library_only(self):
        lib=self.d/'lib.nr';lib.write_text(':names @1:twice(v:i)i=v*2')
        app=self.d/'app.nr';app.write_text(':use lib;for j in 4{!lib.twice(j);}')
        p=self.d/'app.nproj'
        p.write_text(json.dumps({'format':1,'modules':{'app':{'id':0,'file':'app.nr'},'lib':{'id':3,'file':'lib.nr','exports':{'twice':1}}}}))
        self.cli('check',p,'--ownership','checked')
        self.assertEqual(self.cli('run',p,'--ownership','checked').stdout,b'0\n2\n4\n6\n')
        q=json.loads(self.cli('ai-context',p,'--target','app.@0','--ownership','checked','--mode','slice','--json').stdout)
        self.assertEqual(q['targets'][0]['ids'],['app.@0'])
        self.cli('patch',p,'app.@0','--replace','["4","2"]','--ownership','checked','--expect',q['targets'][0]['sha256'],'--expect-context',q['snapshot_sha256'])
        self.assertEqual(self.cli('run',p,'--ownership','checked').stdout,b'0\n2\n')
        app.write_text('!0;');lib.write_text('!7;')
        self.assertIn(b'root module',self.cli('check',p,'--ownership','checked',code=2).stderr)
        self.assertIn(b'not --lib',self.cli('check',app,'--lib',lib,'--ownership','checked',code=2).stderr)

    @unittest.skipUnless(HOST,'direct native Linux x86-64')
    def test_native_loop_and_helpers_source_packed_all_levels(self):
        examples=(
          ('for j in 5{!j;}','0\n1\n2\n3\n4\n',0),
          (':names @1:square(v:i)i=v*v &2=square(4)==16 for j in 3{!square(j);}','0\n1\n4\n',0),
          ('?F{^3;}!9;','9\n',0),
          ('?T{^3;}:{^4;}','',3),
          ('^fold total=0,j in 5:total+j;','',10),
        )
        for code,out,status in examples:
            p=self.d/'script.nr';nb=self.d/'script.nb';p.write_text(code)
            self.cli('pack',p,'--ownership','checked','-o',nb)
            for opt in ('0','2','3','s'):
                imgs=[]
                for path in (p,nb):
                    dst=self.d/'app';self.cli('build',path,'--ownership','checked','-O'+opt,'-o',dst)
                    imgs.append(dst.read_bytes());r=subprocess.run([dst],capture_output=True,timeout=4)
                    self.assertEqual((r.returncode,r.stdout),(status,out.encode()))
                self.assertEqual(*imgs)
        self.assertEqual(self.cli('run',self.d/'script.nr','--ownership','checked','--backend','c',code=10).stdout,b'')

    @unittest.skipUnless(HOST,'direct native Linux x86-64')
    def test_checked_script_owner_lifecycle_and_traps(self):
        p=self.d/'main.nr'
        p.write_text('v:I=map j in 5:j*j;!l(v);!v[4];f(v);')
        self.assertEqual(self.cli('run',p,'--ownership','checked').stdout,b'5\n16\n')
        for bad in ('v:=I(1);!v[0];','v:=I(1);f(v);!v[0];','v:=I(1);w:=v;f(v);f(w);',
                    'v:=I(1);?T{^0;}f(v);'):
            p.write_text(bad);self.cli('check',p,'--ownership','checked',code=2)
        p.write_text('v:=I(1);!v[1];f(v);')
        self.assertIn(b'access out of bounds',self.cli('run',p,'--ownership','checked',code=70).stderr)

if __name__=='__main__':unittest.main()
