"""Narrow named edits preserve the exact snapshot, selected bounds and shared signatures."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import niral as nr
import ai_context as ac

ROOT=Path(__file__).resolve().parents[1]
CLI=ROOT/'niral.py'

class FragmentPatches(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
    def run_cli(self,*args,code=0):
        p=subprocess.run([sys.executable,CLI,*map(str,args)],capture_output=True,timeout=40)
        self.assertEqual(p.returncode,code,(p.args,p.stdout,p.stderr))
        return p
    def packet(self,path,target,also=()):
        return json.loads(self.run_cli('ai-context',path,'--ownership','checked','--target',target,'--json',
                                 *(x for p in also for x in ('--also',p))).stdout)
    def patch(self,path,target,pair,*,packet=None,also=(),code=0,source_expect=True,context_expect=True):
        q=packet or self.packet(path,target,also)
        flags=['--ownership','checked']
        if source_expect:flags+=['--expect',q['targets'][0]['sha256']]
        if context_expect:flags+=['--expect-context',q['snapshot_sha256']]
        return self.run_cli('patch',path,target,'--replace',json.dumps(pair),*flags,*(x for p in also for x in ('--also',p)),code=code)
    def test_exact_body_and_generic_siblings(self):
        p=self.d/'main.nr'
        original=':names\n# Ω preserved\n@<i:1,d:2>:identity(v:t)t=v+t(0)\n&3=identity.i(7)==8\n&4=identity.d(2.5)==3.5\n'
        p.write_text(original);q=self.packet(p,'identity.d')
        edited=json.loads(self.patch(p,'identity.d',['t(0)','t(1)'],packet=q).stdout)
        self.assertEqual(edited['ids'],[1,2])
        self.assertEqual(p.read_bytes(),original.replace('t(0)','t(1)').encode())
        self.assertIn(b'2/2 passed',self.run_cli('test',p,'--ownership','checked').stdout)
        packed=self.d/'a.nb';self.run_cli('pack',p,'--ownership','checked','-o',packed)
        fs=nr.load(p,ownership='checked')[0]
        self.assertEqual(packed.read_bytes(),nr.pack(fs))
        self.patch(p,'identity.d',['t(1)','t(2)'],packet=q,code=2)
        self.assertEqual(p.read_bytes(),original.replace('t(0)','t(1)').encode())
    def test_required_digests_and_exact_target_guard(self):
        p=self.d/'x.nr';src=':names @1:one(v:i)i=v+1 @2:two(v:i)i=v+1';p.write_text(src)
        q=self.packet(p,'one')
        for flags in ({'context_expect':False},{'source_expect':False}):
            self.patch(p,'one',['v+1','v+2'],packet=q,code=2,**flags)
        self.patch(p,'two',['v+1','v+2'],packet=q,code=2)
        self.assertEqual(p.read_text(),src)
        self.patch(p,'two',['v+1','v+2'])
        self.assertEqual(p.read_text(),src.replace('@2:two(v:i)i=v+1','@2:two(v:i)i=v+2'))
    def test_ambiguous_header_partial_and_escape(self):
        p=self.d/'x.nr';src=':names\n@1:foo(value:i)i{val:=value+1;sum:=value+1;^val+sum;}\n@2:bar(v:i)i=v+1\n';p.write_text(src);q=self.packet(p,'foo')
        for pair in (['value+1','value+2'],['alue','x'],['value:i','z:i'],['@1:foo','@1:f'],
                     ['val+sum','val+sum;}@3()i{^0'],['val+sum','val+sum; #'],['val+sum','val+sum;^0'],
                     ['value+1;sum:=','value+1;}@3()i{'],['val',''],['+sum','+sums'],['^val','^'],
                     ['value+1','value+1'],['','x'],[1,'x'],['a'],{'old':'x','new':'y'}):
            with self.subTest(pair=pair):
                self.patch(p,'foo',pair,packet=q,code=2);self.assertEqual(p.read_text(),src)
        self.patch(p,'foo',['val:=value+1','val:=value+2'])
        self.assertEqual(p.read_text(),src.replace('val:=value+1','val:=value+2'))
    def test_token_join_swallow_and_exact_comment_text(self):
        p=self.d/'x.nr';src=':names\n# v+1\n@1(v:i)i{ # x+1 and v+1\n^v+1;}';p.write_text(src);q=self.packet(p,'1')
        for pair in (['x+1','x+2'],['+',''],['1','#'],['v','v #'],['v+1','v+2#']): 
            with self.subTest(pair=pair):
                self.patch(p,'1',pair,packet=q,code=2);self.assertEqual(p.read_text(),src)
        self.patch(p,'1',['v+1','v+2'])
        self.assertEqual(p.read_text(),src.replace('^v+1;','^v+2;'))
        from named_source import patch_fragment
        literal=':names @1()i="x+1"'
        f=nr.Parser(literal).program()[0]
        with self.assertRaises(nr.Error):
            patch_fragment(f,literal,json.dumps(['x+1','x+2']),f.named[2],nr.Parser,nr.Error)
        self.assertEqual(patch_fragment(f,literal,json.dumps(['"x+1"','"x+2"']),f.named[2],nr.Parser,nr.Error)[0],
                         literal.replace('x+1','x+2'))
    def test_whole_only_file_and_locked_dependency(self):
        p=self.d/'x.nr';p.write_text('@1(i)i=$0+1')
        self.patch(p,'1',['$0+1','$0+2'],code=2)
        p.write_text(':names @1(v:i)i=v+1')
        nb=self.d/'x.nb';self.run_cli('pack',p,'-o',nb)
        raw=nb.read_bytes();self.patch(nb,'1',['v+1','v+2'],code=2);self.assertEqual(nb.read_bytes(),raw)
        import shutil
        shutil.copytree(ROOT/'packages/std-v2',self.d/'std-v2')
        project=self.d/'p.nproj'
        project.write_text(json.dumps({'format':1,'packages':{'std':{'path':'std-v2/std.npkg','version':'0.2.0'}},
                          'modules':{'app':{'id':0,'file':'x.nr'}}}))
        self.run_cli('lock',project,'--ownership','checked')
        q=self.packet(project,'num.max.i')
        before={x:x.read_bytes() for x in self.d.rglob('*') if x.is_file()}
        self.patch(project,'num.max.i',['v','v+1'],packet=q,code=2)
        self.assertTrue(all(x.read_bytes()==raw for x,raw in before.items()))
    def test_checked_ownership_for_fragments(self):
        p=self.d/'a.nr';src=':names @1:copy(v:I)I=map j in l(v):v[j] @2(v:I)i{w:=copy(v);ans:=w[0];f(w);^ans;}'
        p.write_text(src)
        for pair,target in ((['f(w);','f(v);'],'2'),(['w[0]','d(w[0])'],'2'),(['v[j]','x7(123,j)'],'copy')):
            self.patch(p,target,pair,code=2);self.assertEqual(p.read_text(),src)
        self.patch(p,'copy',['v[j]','v[j]+1'])
        self.assertEqual(p.read_text(),src.replace(':v[j]',':v[j]+1'))
    def test_project_other_consumer_preflight_and_staleness(self):
        shared=self.d/'math.nr';shared.write_text(':names @1:read(v:I,w:I)i{^v[0]+w[0];}')
        left,right=self.d/'left.nr',self.d/'right.nr'
        left.write_text(':names\n:use math;\n@0()i{v:=I(1);w:=I(1);v[0]=2;w[0]=3;!math.sum(v,w);f(v);f(w);^0;}'.replace('\n','\n'))
        right.write_text(':names\n:use math;\n@0()i{v:=I(1);v[0]=4;!math.sum(v,v);f(v);^0;}')
        for name in ('left','right'):
            modules={name:{'id':0,'file':name+'.nr'},'math':{'id':3,'file':'math.nr','exports':{'sum':1}}}
            (self.d/(name+'.nproj')).write_text(json.dumps({'format':1,'modules':modules}))
        p=self.d/'left.nproj';q=self.d/'right.nproj';before=shared.read_bytes()
        pair=['^v[0]+w[0];','v[0]=v[0]+1;^v[0]+w[0];']
        # The same borrow type signature becomes an exclusive writer; the
        # first root passes but the second passes aliases and must reject it.
        self.patch(p,'math.sum',pair,also=[q],code=2)
        self.assertEqual(shared.read_bytes(),before)
        pkt=self.packet(p,'math.sum',[q])
        right.write_text(right.read_text()+' # stale')
        self.patch(p,'math.sum',['v[0]+w[0]','v[0]+w[0]+2'],packet=pkt,also=[q],code=2)
        self.assertEqual(shared.read_bytes(),before)
        self.patch(p,'math.sum',['v[0]+w[0]','v[0]+w[0]+2'],also=[q])
        self.assertEqual(shared.read_bytes(),before.replace(b'v[0]+w[0]',b'v[0]+w[0]+2'))
        self.assertEqual(self.run_cli('run',p,'--ownership','checked').stdout,b'7\n')
        self.assertEqual(self.run_cli('run',q,'--ownership','checked').stdout,b'10\n')

if __name__=='__main__':unittest.main()
