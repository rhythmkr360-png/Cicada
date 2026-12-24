"""Narrow checked literal retrieval and strictly source-bound scalar edits."""
from pathlib import Path
import json
import sys
import subprocess
import tempfile
import unittest
import ai_context as ac
import niral as nr

CLI=Path(__file__).resolve().parents[1]/'cicada.py'
class LiteralContextTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup);self.d=Path(d.name);self.p=self.d/'app.cicada'
    def cli(self,*args,code=0):
        result=subprocess.run([sys.executable,CLI,*args],capture_output=True,timeout=40)
        self.assertEqual(result.returncode,code,(args,result.stderr.decode()));return result.stdout
    def packet(self,target='main',path=None,*extra):
        return json.loads(self.cli('ai-context',path or self.p,'--ownership','checked','--target',target,
                      '--json','--model-payload','--mode','literal',*extra))
    def change(self,q,old,new,target='main',path=None,*extra,code=0):
        return self.cli('patch',path or self.p,target,'--ownership','checked','--expect-context',q['snapshot_sha256'],
                        '--expect',q['targets'][0]['sha256'],'--literal-only','--replace',json.dumps([old,new]),*extra,code=code)
    def test_target_only_dependencies_tests_effects_and_fallback(self):
        src=''' :names
@1:main(v:I)i{limit:=2;^helper(v,limit);}
@2:helper(v:I,n:i)i{v[0]=n;^nested(v);}
@3:nested(v:I)i=v[0]+8
@4:consumer(v:I)i=main(v)
&5{using v:=I(1);^consumer(v)==10;}
'''
        self.p.write_text(src)
        q=self.packet();model=q['model_text']
        self.assertTrue(q['literal_only']);self.assertIn('@1:main(v:I)i',model)
        self.assertNotIn('@2:helper(v:I,n:i)i',model);self.assertNotIn('@3:nested',model)
        self.assertIn('&5{using v',model);self.assertIn('@2 helper(Ii)i W0',model)
        self.assertIn('@4 consumer(I)i W0',model);self.assertIn('Uses/effects not behavior',model)
        self.assertEqual(q['slice']['retained_body_ids'],['@1','&5']);self.assertIn('--literal-only',model)
        old=json.loads(self.cli('ai-context',self.p,'--ownership','checked','--target','main','--mode','slice',
                                 '--json','--model-payload','--expect-context',q['snapshot_sha256']))
        self.assertEqual(q['targets'],old['targets']);self.assertIn('@2:helper(v:I,n:i)i',old['model_text'])
        self.change(q,'limit:=2','limit:=3');self.assertEqual(self.p.read_text(),src.replace('limit:=2','limit:=3'))
        self.change(q,'limit:=2','limit:=3',code=2)
    def test_literal_guard_rejects_unrelated_tokens_signatures_and_calls(self):
        src=':names\n@1:main(n:i)i{ # retained\n x:=9; y:=4; ^@2(x)+y;}\n@2:helper(n:i)i=n+1\n@3:other(n:i)i=n+2\n'
        self.p.write_text(src);q=self.packet()
        for old,new in (('x:=9','x:=9+1'),('x:=9','x:=9.0'),('x:=9','x :=8'),('x:=9; y:=4','x:=8; y:=5'),
                        ('@2(x)','@3(x)'),('@1:main','@3:main'),('n:i','n:d'),('x:=9','x:=09'),('y:=4','y:=-3'),
                        ('# retained',' # edited')):
            with self.subTest(old=old,new=new):
                self.change(q,old,new,code=2);self.assertEqual(self.p.read_text(),src)
        self.change(q,'x:=9','x:=7');self.assertEqual(self.p.read_text(),src.replace('x:=9','x:=7'))
    def test_generic_literals_and_checked_edit_provenance(self):
        src=':names\n@<i:1,d:2>:pick(v:t)t=v+t(4)\n'
        self.p.write_text(src);q=self.packet('pick.i')
        self.assertEqual(q['targets'][0]['ids'],['@1','@2'])
        self.change(q,'t(4)','t(6)','pick.i');self.assertEqual(self.p.read_text(),src.replace('4','6'))
        self.p.write_text(':names @1:main(v:d)d=v+1.0')
        q=self.packet();self.change(q,'1.0','2.5')
        self.p.write_text(':names @1:main()b=T')
        q=self.packet();self.change(q,'T','F')
    def test_literal_edit_rejects_ambiguous_exact_fragments_and_missing_guards(self):
        self.p.write_text(':names @1:main(n:i)i{^n+2+2;}')
        q=self.packet();self.change(q,'2','3',code=2)
        self.cli('patch',self.p,'main','--ownership','checked','--literal-only','--replace','["2","3"]',code=2)
        self.cli('patch',self.p,'main','--literal-only','--definition',':names @1:main(n:i)i=n',code=2)
        self.cli('ai-context',self.p,'--mode','literal','--target','main','--ownership','manual',code=2)
        self.cli('ai-context',self.p,'--mode','literal','--ownership','checked',code=2)
        self.cli('ai-context',self.p,'--mode','literal','--target','main','--ownership','checked','--library','source',code=2)
    def test_project_multi_root_use_and_stale_source(self):
        shared=self.d/'lib.nr';shared.write_text(':names @1:read(n:i)i=n+2')
        roots=[]
        for name in ('one','two'):
            (self.d/(name+'.nr')).write_text(':names :use shared; @0()i{!shared.read(5);^0;}')
            root=self.d/(name+'.nproj');roots.append(root)
            root.write_text(json.dumps({'format':1,'modules':{name:{'id':0,'file':name+'.nr'},
                       'shared':{'id':3,'file':'lib.nr','exports':{'read':1}}}}))
        q=self.packet('shared.read',roots[0],'--also',roots[1]);self.assertIn('one.@0',q['slice']['summarized_ids']);self.assertIn('two.@0',q['slice']['summarized_ids'])
        self.change(q,'n+2','n+3','shared.read',roots[0],'--also',roots[1])
        self.assertEqual(shared.read_text(),':names @1:read(n:i)i=n+3')
        self.change(q,'n+2','n+3','shared.read',roots[0],'--also',roots[1],code=2)

if __name__=='__main__':unittest.main()
