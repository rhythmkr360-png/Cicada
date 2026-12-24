"""Compact contexts preserve real dependencies, shared source and patch provenance."""
import base64
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

import ai_context as ac
import niral as nr

ROOT=pathlib.Path(__file__).resolve().parents[1]
CLI=ROOT/'niral.py'

def cli(*args,code=0):
    p=subprocess.run([sys.executable,CLI,*map(str,args)],capture_output=True,timeout=40)
    if p.returncode!=code:raise AssertionError((args,p.returncode,p.stdout,p.stderr))
    return p


def read(*args):return json.loads(cli(*args).stdout)


class ContextTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=pathlib.Path(t.name)

    def test_named_family_dedup_and_affected_all_variants(self):
        p=self.d/'a.nr'
        p.write_text(':names\n# Shared generic.\n@<i:1,d:2>:identity(v:t)t=v\n'
                     '@3:twice(v:i)i=identity.i(v)+identity.i(v)\n'
                     '@4:other(v:d)d=identity.d(v)\n'
                     '&5=twice(3)==6\n&6=other(2.5)==2.5\n@7()i=42\n')
        ctx=ac.Context(nr,[p]);targets=ctx.targets(['identity.i'])
        q=ctx.packet('focused',targets,'interface')
        self.assertEqual(q['targets'][0]['ids'],['@1','@2'])
        self.assertEqual(q['affected_tests'],['&5','&6'])
        self.assertEqual(q['affected'],['@3','@4','&5','&6'])
        body=q['units'][0]['source']
        self.assertEqual(body.count('@<i:1,d:2>:identity'),1)
        self.assertIn('# Shared generic.',body)
        self.assertNotIn('@7()i',body)
        self.assertEqual(q['omitted_function_count'],1)
        self.assertIn(body.rstrip(),q['model_text'])
        self.assertIn('Affected :@3,@4,&5,&6'.replace(' :',' '),q['model_text'])
        self.assertNotIn(ctx.snapshot_sha,q['model_text'])
        full=ctx.packet('whole',targets,'interface')
        self.assertEqual(full['units'][0]['source'],p.read_text())
        self.assertEqual(ac.choose(ctx,'auto',targets,'interface',True)['text'],
                         min((q['text'],full['text']),key=lambda x:len(x.encode())))
        c=ctx.packet('catalog',set(),'interface')
        self.assertIn('identity.i',c['text']);self.assertNotIn(']=',c['text'])
        packet=ctx.exact()
        self.assertEqual(base64.b64decode(packet['inputs']['a.nr']),p.read_bytes())
        self.assertEqual(packet['file_sha256']['a.nr'],ac.digest(p.read_bytes()))

    def test_snapshot_staleness_and_bound_patch(self):
        p=self.d/'a.nr';p.write_text(':names\n@1:foo(v:i)i=v\n@0()i=foo(0)\n')
        r=read('ai-context',p,'--ownership','checked','--target','foo','--json')
        s=r['snapshot_sha256']
        h=r['targets'][0]['sha256']
        before=p.read_bytes()
        r2=read('ai-context',p,'--ownership','checked','--expect-context',s,'--mode','catalog','--json')
        self.assertEqual(r2['snapshot_sha256'],s)
        p.write_bytes(before+b'# changed\n')
        self.assertIn(b'snapshot digest mismatch',cli('ai-context',p,'--ownership','checked','--expect-context',s,code=2).stderr)
        changed=p.read_bytes()
        cli('patch',p,'foo','--ownership','checked','--expect-context',s,'--definition','@1:foo(v:i)i=v+0',code=2)
        self.assertEqual(p.read_bytes(),changed)
        now=read('ai-context',p,'--ownership','checked','--target','foo','--json')
        self.assertEqual(now['targets'][0]['sha256'],h)  # unrelated trivia still invalidates snapshot
        cli('patch',p,'foo','--ownership','checked','--expect-context',now['snapshot_sha256'],
            '--expect',h,'--definition','@1:foo(v:i)i=v+0')
        self.assertIn('@1:foo(v:i)i=v+0',p.read_text())

    def test_exact_locked_contracts_and_modified_library_fallback(self):
        shutil.copytree(ROOT/'packages/std-v2',self.d/'std-v2')
        (self.d/'app.nr').write_text(':names\n:use seq;\n@1:read(v:I,key:i)i=seq.first.i(v,key)\n')
        p=self.d/'app.nproj'
        p.write_text(json.dumps({'format':1,'modules':{'app':{'id':0,'file':'app.nr'}},
            'packages':{'std':{'path':'std-v2/std.npkg','version':'0.2.0'}}}))
        cli('lock',p,'--ownership','checked')
        c=ac.Context(nr,[p])
        r=c.packet('whole',c.targets(['app.read']),'interface')
        seq=next(u for u in r['units'] if u['name']=='seq')
        self.assertNotIn('source',seq);self.assertEqual([a['family'] for a in seq['apis']],['first'])
        self.assertIn('Sorted non-NaN',r['text'])
        self.assertIn('Sorted non-NaN',r['model_text'])
        self.assertIn('seq.first.i(Ii)i',r['model_text'])
        self.assertEqual(r['interface_body_count'],1)
        payload=read('ai-context',p,'--ownership','checked','--target','app.read','--model-payload','--json')
        self.assertEqual(payload['snapshot_sha256'],c.snapshot_sha)
        self.assertIn('model_text',payload)
        cli('ai-context',p,'--ownership','checked','--model-payload',code=2)
        audit=c.packet('whole',set(),'source');self.assertIn('@<i:1,d:2>:bound',audit['text'])
        exact=c.exact()
        self.assertIn('app.nlock',exact['inputs']);self.assertIn('std-v2/seq.nr',exact['inputs'])
        self.assertNotIn('unrelated.txt',exact['inputs'])
        f=self.d/'std-v2/seq.nr';f.write_text(f.read_text()+'\n# changed but same version\n')
        cli('ai-context',p,'--ownership','checked',code=2)  # stale lock
        cli('lock',p,'--ownership','checked')
        changed=ac.Context(nr,[p])
        r=changed.packet('whole',set(),'interface')
        seq=next(u for u in r['units'] if u['name']=='seq')
        self.assertFalse(seq['apis']);self.assertIn('@<i:4,d:5>:first',seq['source'])
        self.assertNotEqual(changed.snapshot_sha,c.snapshot_sha)

    def make_roots(self):
        lib=self.d/'lib.nr';lib.write_text('@1(i)i=$0\n')
        one=self.d/'one.nr';one.write_text('@0()i=0\n')
        two=self.d/'two.nr';two.write_text('@0()i=@9(3)-3\n')
        shared={'id':1,'file':'lib.nr','exports':{'same':1}}
        a,b=self.d/'one.nproj',self.d/'two.nproj'
        for p,name in ((a,'one'),(b,'two')):
            p.write_text(json.dumps({'format':1,'modules':{'lib':shared,name:{'id':0,'file':name+'.nr','imports':{'9':'lib.same'}}}}))
        return a,b,lib,two

    def test_multi_roots_snapshot_dedup_and_preflight_other_consumer(self):
        a,b,lib,two=self.make_roots();ctx=ac.Context(nr,[a,b]);target=ctx.targets(['lib.same'])
        r=ctx.packet('focused',target,'interface')
        self.assertEqual([u['name'] for u in r['units']].count('lib'),1)
        self.assertIn('two.@0',r['affected'])
        whole=ctx.packet('whole',target,'interface')
        self.assertEqual({u['name'] for u in whole['units']},{'one','two','lib'})
        original=lib.read_bytes()
        # one does not call lib.same, but two would become ill-typed.
        cli('patch',a,'lib.same','--also',b,'--ownership','checked','--expect-context',ctx.snapshot_sha,
            '--definition','@1(d)d=$0',code=2)
        self.assertEqual(lib.read_bytes(),original)
        two.write_text(two.read_text()+'# second root changed\n')
        cli('patch',a,'lib.same','--also',b,'--ownership','checked','--expect-context',ctx.snapshot_sha,
            '--definition','@1(i)i=$0+0',code=2)
        self.assertEqual(lib.read_bytes(),original)
        current=ac.Context(nr,[a,b])
        cli('patch',a,'lib.same','--also',b,'--ownership','checked','--expect-context',current.snapshot_sha,
            '--definition','@1(i)i=$0+0')
        self.assertIn('$0+0',lib.read_text())
        for p in (a,b):cli('check',p,'--ownership','checked')

    def test_relocation_exact_packed_and_reject_conflicting_root_identity(self):
        a,b,_,_=self.make_roots();ctx=ac.Context(nr,[a,b])
        p=self.d/'recovered';p.mkdir()
        for name,payload in ctx.exact()['inputs'].items():(p/name).write_bytes(base64.b64decode(payload))
        other=ac.Context(nr,[p/a.name,p/b.name])
        self.assertEqual(ctx.snapshot_sha,other.snapshot_sha)
        self.assertEqual(ctx.packet('whole',set(),'interface')['text'],other.packet('whole',set(),'interface')['text'])
        for root in (a.name,b.name):
            out1,out2=self.d/'a.nb',self.d/'b.nb'
            cli('pack',self.d/root,'-o',out1);cli('pack',p/root,'-o',out2)
            self.assertEqual(out1.read_bytes(),out2.read_bytes())
        data=json.loads(b.read_bytes());data['modules']['one']=data['modules'].pop('two');b.write_text(json.dumps(data))
        with self.assertRaisesRegex(nr.Error,'conflicting module'):ac.Context(nr,[a,b])

    def test_packed_input_has_canonical_projection_and_exact_export(self):
        src=self.d/'a.nr';nb=self.d/'a.nb';src.write_text('@1(i)i=$0+1')
        cli('pack',src,'-o',nb)
        ctx=ac.Context(nr,[nb]);r=ctx.packet('focused',ctx.targets(['1']),'interface')
        self.assertEqual(r['units'][0]['style'],'packed-canonical')
        self.assertEqual(r['units'][0]['source'],'@1(i)i=$0+1\n')
        self.assertEqual(base64.b64decode(ctx.exact()['inputs']['a.nb']),nb.read_bytes())
