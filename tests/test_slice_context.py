"""Checked edit slices retain target semantics and make omissions explicit."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import niral as nr
import ai_context as ac

ROOT=Path(__file__).resolve().parents[1]
CLI=ROOT/'niral.py'

class SliceContexts(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
    def cli(self,*args,code=0):
        r=subprocess.run([sys.executable,CLI,*map(str,args)],capture_output=True,timeout=40)
        self.assertEqual(r.returncode,code,(r.args,r.stdout,r.stderr))
        return r
    def packet(self,path,target,*more):
        return json.loads(self.cli('ai-context',path,'--ownership','checked','--mode','slice','--target',target,'--json',*more).stdout)
    def test_target_dependency_tests_and_precise_omissions(self):
        p=self.d/'main.nr';src=''' :names
@1:increment(v:i)i=v+1
@2:target(v:I)i{v[0]=increment(v[0]);!x10();^v[0];}
@3:consumer(v:I)i{?target(v)>0{^99;}^77;}
@4:outer(v:I)i=consumer(v)
@5:unrelated()i=100
&6{v:=I(1);r:=outer(v)==99&&unrelated()==100;f(v);^r;}
'''
        p.write_text(src);q=self.packet(p,'target');s=q['slice']
        self.assertEqual(s['target_body_ids'],['@2'])
        self.assertEqual(s['retained_body_ids'],['@1','@2','&6'])
        self.assertEqual(s['summarized_ids'],['@3','@4','@5'])
        self.assertEqual(q['affected_tests'],['&6'])
        self.assertIn('@1:increment',q['model_text']);self.assertNotIn('@3:consumer(v:',q['model_text'])
        self.assertIn('if @2($0)>0:b [$0:I]',q['model_text'])
        self.assertIn('possible print/argc',q['model_text'])
        rows={row['id']:row for row in s['summaries']}
        self.assertEqual(rows['@3']['effects']['writer_args'],[0])
        self.assertTrue(rows['@3']['effects']['print']);self.assertTrue(rows['@3']['effects']['argc'])
        self.assertEqual(rows['@4']['effects']['writer_args'],[0])
        self.assertFalse(rows['@5']['effects']['print'])
        self.assertIn('omit surrounding flow',q['model_text'])
        focused=json.loads(self.cli('ai-context',p,'--ownership','checked','--mode','focused','--target','target','--json').stdout)
        self.assertIn('@3:consumer(v:',focused['model_text'])
        self.assertEqual(q['snapshot_sha256'],focused['snapshot_sha256'])
        catalog=json.loads(self.cli('ai-context',p,'--ownership','checked','--mode','slice-catalog','--json').stdout)
        self.assertEqual(catalog['snapshot_sha256'],q['snapshot_sha256'])
        self.assertIn('@2(I)i target',catalog['model_text'])
        self.assertNotIn('increment(v[0])',catalog['model_text'])
        self.cli('ai-context',p,'--ownership','checked','--mode','slice-catalog','--target','target',code=2)
        self.assertEqual(q['targets'],focused['targets'])
        reretrieved=self.packet(p,'target','--include','consumer','--expect-context',q['snapshot_sha256'])
        self.assertIn('@3:consumer(v:',reretrieved['model_text'])
        self.assertNotIn('@3',reretrieved['slice']['summarized_ids'])
        self.assertEqual(p.read_text(),src)

    def test_named_generic_family_and_recursive_cycle(self):
        p=self.d/'f.nr'; # valid recursive family fixture
        p.write_text(':names\n@<i:1,d:2>:choose(v:t)t{?v==t(0){^v;}^again.t(v-t(1));}\n'
                     '@<i:3,d:4>:again(v:t)t=choose.t(v)\n@5(z:i)i=choose.i(z)\n')
        q=self.packet(p,'choose.d')
        self.assertEqual(q['slice']['target_body_ids'],['@1','@2'])
        self.assertEqual(q['slice']['retained_body_ids'],['@1','@2','@3','@4'])
        self.assertEqual(q['units'][0]['source'].count('@<i:1,d:2>'),1)
        self.assertEqual(q['slice']['summarized_ids'],['@5'])
        self.assertEqual(q['targets'][0]['digest_kind'],'source')
        self.cli('ai-context',p,'--ownership','checked','--mode','slice','--target','choose.i','--target','again.i',code=2)
        self.cli('ai-context',p,'--mode','slice','--target','choose.i',code=2)

    def test_trusted_contracts_and_unreviewed_source(self):
        shutil.copytree(ROOT/'packages/std-v2',self.d/'std-v2')
        p=self.d/'app.nproj';app=self.d/'app.nr'
        app.write_text(':names\n:use seq;\n@<i:1,d:2>:find(v:a,key:t)i=seq.first.t(v,key)\n@3(v:I)i=find.i(v,1)')
        p.write_text(json.dumps({'format':1,'modules':{'app':{'id':0,'file':'app.nr'}},
                         'packages':{'std':{'path':'std-v2/std.npkg','version':'0.2.0'}}}))
        self.cli('lock',p,'--ownership','checked')
        q=self.packet(p,'app.find.i')
        self.assertIn('seq.first_',q['model_text'])
        catalog=json.loads(self.cli('ai-context',p,'--ownership','checked','--mode','slice-catalog','--json').stdout)
        self.assertNotIn('seq.first',catalog['model_text'])
        self.assertIn('find.i',catalog['model_text'])
        self.assertEqual(catalog['snapshot_sha256'],q['snapshot_sha256'])
        self.assertIn('Sorted non-NaN',q['model_text'])
        self.assertTrue(q['interface_body_count']>=2)
        with_source=self.packet(p,'app.find.i','--library','source')
        self.assertTrue(any(u.get('package')=='std' and 'source' in u for u in with_source['units']))
        self.cli('ai-context',p,'--ownership','checked','--mode','slice','--target','seq.first.i',code=2)
        # Unknown ordinary module bodies retain actual source.
        lib=self.d/'lib.nr';lib.write_text(':names @1:read(v:I)i=v[0]')
        app.write_text(':names\n:use lib;\n@1:main(v:I)i=lib.read(v)')
        p=self.d/'q.nproj';p.write_text(json.dumps({'format':1,'modules':{'app':{'id':0,'file':'app.nr'},'lib':{'id':3,'file':'lib.nr','exports':{'read':1}}}}))
        q=self.packet(p,'app.main');self.assertIn('@1:read(v:I)i=v[0]',q['model_text'])

    def test_combined_roots_guarded_fragment_and_other_alias_rejection(self):
        shared=self.d/'math.nr';shared.write_text(':names @1:read(v:I,w:I)i{^v[0]+w[0];}')
        for name,args in (('one','v,w'),('two','v,v')):
            (self.d/(name+'.nr')).write_text(':names :use math; @0()i{v:=I(1);w:=I(1);!math.sum('+args+');f(w);f(v);^0;}')
            modules={name:{'id':0,'file':name+'.nr'},'math':{'id':3,'file':'math.nr','exports':{'sum':1}}}
            (self.d/(name+'.nproj')).write_text(json.dumps({'format':1,'modules':modules}))
        a,b=self.d/'one.nproj',self.d/'two.nproj';q=self.packet(a,'math.sum','--also',b)
        rows={row['id']:row for row in q['slice']['summaries']}
        self.assertEqual(set(rows),{'one.@0','two.@0'})
        self.assertEqual(rows['one.@0']['direct_sites'][0]['expression'],'math.@1($0,$1)')
        self.assertEqual(rows['two.@0']['direct_sites'][0]['expression'],'math.@1($0,$0)')
        self.assertEqual(q['slice']['target_effects'][0]['writer_args'],[])
        old=shared.read_bytes()
        flags=['--also',b,'--ownership','checked','--expect-context',q['snapshot_sha256'],'--expect',q['targets'][0]['sha256']]
        bad=json.dumps(['^v[0]+w[0];','v[0]=1;^v[0]+w[0];'])
        self.assertIn(b'overlapping borrows',self.cli('patch',a,'math.sum','--replace',bad,*flags,code=2).stderr)
        self.assertEqual(shared.read_bytes(),old)
        self.cli('patch',a,'one.@0','--replace',json.dumps(['^0;','^1;']),*flags,code=2)
        self.assertEqual(shared.read_bytes(),old)
        good=json.dumps(['v[0]+w[0]','v[0]+w[0]+1'])
        self.cli('patch',a,'math.sum','--replace',good,*flags)
        self.assertEqual(self.cli('run',a,'--ownership','checked').stdout,b'1\n')
        self.assertEqual(self.cli('run',b,'--ownership','checked').stdout,b'1\n')
        self.cli('patch',a,'math.sum','--replace',good,*flags,code=2)
        self.cli('ai-context',a,'--ownership','checked','--mode','slice','--target','math.sum','--also',b,
                 '--expect-context',q['snapshot_sha256'],code=2)

if __name__=='__main__':unittest.main()
