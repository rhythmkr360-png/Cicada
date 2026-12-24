"""Allocation-free, bounded named vector helper calls; ordinary packed record ABI."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import platform

import niral as nr

ROOT=Path(__file__).resolve().parents[1]
CLI=ROOT/'cicada.py'
HOST=sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64','amd64')
SHADERS=all(shutil.which(x) for x in ('glslangValidator','spirv-val'))


class VectorReturns(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.dir=Path(tmp.name);self.src=self.dir/'app.cicada'

    def cli(self,*args,ok=True):
        q=subprocess.run([sys.executable,str(CLI),*map(str,args)],capture_output=True,timeout=60)
        self.assertEqual(q.returncode,0 if ok else 2,(args,q.stdout,q.stderr))
        return q

    def checked(self,s):
        fs=nr.Parser(':names\n'+s).program();nr.Checker(fs).check('checked')
        return fs

    def assert_runs(self,source,expected,ownership='checked',both=True):
        self.src.write_text(':names\n'+source)
        pack=self.dir/'app.nb'
        self.cli('pack',self.src,'--ownership',ownership,'-o',pack)
        rebuilt=self.dir/'again.nb'
        self.cli('pack',pack,'--ownership',ownership,'-o',rebuilt)
        self.assertEqual(pack.read_bytes(),rebuilt.read_bytes())
        for p in (self.src,pack):
            for level in ('-O0','-O3') if both else ('-O3',):
                self.assertEqual(self.cli('run',p,'--ownership',ownership,level).stdout,expected)
            if shutil.which('cc'):
                self.assertEqual(self.cli('run',p,'--ownership',ownership,'--backend','c','-O3').stdout,expected)
        a=self.dir/'a';b=self.dir/'b'
        for p,dst in ((self.src,a),(pack,b)):self.cli('build',p,'--ownership',ownership,'-O3','-o',dst)
        self.assertEqual(a.read_bytes(),b.read_bytes())

    @unittest.skipUnless(HOST,'native Linux x86-64')
    def test_nested_returns_effects_types_and_no_local_allocation(self):
        source='''
@1:tick(tag:i,value:d)d{!tag;^value;}
@2:pair(a:d,p:v2,b:d)v2{
 !10;
 ?a>0.0{q:=tick(11,p.x+a);^v2(q,b);}
 { ?b<0.0{^v2(tick(12,0.0),b);} }
 a=a+1.0;p.x+=a;
 ^v2(p.x,tick(13,p.y+b));
}
@3:wrap(p:v2)v3{q:=pair(0.0,p,2.0);^v3(q.x,q.y,p.x);}
@4:repeat(p:v3,n:i)v4{for j in n{p=p+v3(1.0);}^v4(p.x,p.y,p.z,0.0);}
@5:unused(a:d)v2=v2(5.0);
@6:probe(k:i)v2=v2(tick(20+k,d(k)),0.0);
@0(){
 a:=pair(tick(1,1.0),v2(tick(2,3.0),tick(3,4.0)),tick(4,7.0));
 !a.x,a.y;
 b:=wrap(v2(2.0,3.0));!b.x,b.y,b.z;
 !pair(0.0,v2(5.0),-2.0).y;
 c:=repeat(v3(1.0,2.0,3.0),2);!c.x,c.y,c.z,c.w;
 ?F&&probe(99).x>0.0{!999;}
 ?T||probe(98).x>0.0{!14;}
 !unused(tick(15,99.0)).y;
 k:=0;~probe(k).x<2.0{k+=1;}!k;
 ^0;
}
'''
        expected=b'1\n2\n3\n4\n10\n11\n4\n7\n10\n13\n3\n5\n2\n10\n12\n-2\n3\n4\n5\n0\n14\n15\n5\n20\n21\n22\n2\n'
        self.assert_runs(source,expected)
        fs=self.checked(source);entry=next(f for f in fs if f.id==0)
        self.assertEqual(entry.vector_inline_deps,(2,3,4,5,6))
        for f in fs:
            if f.id in (2,3,4,5,6):self.assertIn(f.vector_ret,('v2','v3','v4'))
        self.assertFalse(any(x.op in ('record_new','array_new','release') for x in nr.walk(entry.body)))
        self.assertTrue(all(x.a[0] not in entry.vector_inline_deps for x in nr.walk(entry.body) if x.op=='call'))
        self.assertFalse(nr.make_index(fs)[0]['may_use_runtime'])

    @unittest.skipUnless(HOST,'native Linux x86-64')
    def test_borrowed_reads_order_bounds_and_stale_ownership(self):
        source='''
@1:change(a:D)d{a[0]=7.0;!1;^3.0;}
@2:read(a:D,p:v2,k:d)v3=v3(p.x,a[0],k+p.y)
@3:again(a:D,q:v2,k:d)v3=read(a,q,k)
@0(){
 using arr:=D(2);arr[0]=4.0;arr[1]=5.0;
 q:=again(arr,v2(arr[0],arr[1]),change(arr));!q.x,q.y,q.z;
 ^0;
}
'''
        self.assert_runs(source,b'1\n4\n7\n8\n')
        bad='''
@1:get(a:D,k:i)v2=v2(a[k]);
@0(){using arr:=D(1);q:=get(arr,1);!q.x;^0;}
'''
        self.src.write_text(':names\n'+bad)
        for level in ('-O0','-O3'):
            q=subprocess.run([sys.executable,str(CLI),'run',str(self.src),'--ownership','checked',level],capture_output=True)
            self.assertNotEqual(q.returncode,0)
            self.assertEqual(q.stdout,b'')

    def test_fail_closed_signatures_loans_returns_cycles_and_budget(self):
        cases=[
          ('@1(v:v2)v3=v','requires v3'),
          ('@1()v2=1.0','needs a vector'),
          ('@0()v2=v2(0.0)','internal helpers'),
          ('@1()v2=extern("libm.so.6","sqrt")','foreign ABI'),
          ('@1()v2=@1()','recursive vector-return'),
          ('@1()v2=v2(@2()) @2()d=@1().x','recursive vector-return'),
          ('@1()v2{~T{^v2(1.0);}^v2(0.0);}','returns inside loops'),
          ('@1(a:b)v2{?a{^v2(1.0);}}','every path'),
          ('@1()v2{using a:=D(1);^v2(a[0]);}','managed locals'),
          ('@1(a:D)v2{a[0]=1.0;^v2(a[0]);}','aggregate owners or writes'),
          ('@1(a:D)v2{a=D(1);^v2(a[0]);}','rebind aggregate'),
          ('@1(a:D)v2{f(a);^v2(a[0]);}','aggregate owners or writes'),
          ('@1(a:D)v2=v2(@2(a)) @2(a:D)d=a[0]','direct read-only'),
          ('@1(a:D)v2=v2(0.0)','must be used by a direct read'),
          ('@1(a:D,p:v2)v2=v2(a[0]+p.x) @2()d=@1(D(1),v2(s(2.0))).x','named local'),
          ('@1(a:D)v2=v2(a[0]) @2()d{using a:=I(1);^@1(a).x;}','named local of type D'),
          ('@1(a:D)v2=v2(a[0]) @2()d{a:=D(1);f(a);^@1(a).x;}','moved or released'),
          ('@1(a:d)v2=v2(0.0) @2()d=@1(1).x','type mismatch'),
          ('@1(a:i)v2=v2(0.0) @2()d=@1(9223372036854775808).x','out of i64 range'),
          ('@1(a:d)v2=v2(0.0) @2()d=@1(1e999).x','non-finite floating-point literal'),
          ('@1()v2{a:=@2();^v2(0.0);} @2()D=D(1)','aggregate owners'),
        ]
        for src,why in cases:
            with self.subTest(src=src),self.assertRaisesRegex(nr.Error,why):self.checked(src)
        chain=[f'@{j}()v2=@{j+1}()' for j in range(1,19)]+['@19()v2=v2(0.0)']
        for order in (chain,list(reversed(chain))):
            with self.assertRaisesRegex(nr.Error,'budget exceeded'):self.checked(' '.join(order))

    def test_source_context_patch_and_pack_fallback(self):
        self.src.write_text(''' :names
@1:step(p:v2)v2=p+v2(1.0)
@2:wrap(p:v2)v2=step(p)*2.0
@3:score()d=wrap(v2(1.0)).x
&4=score()==4.0
''')
        report=json.loads(self.cli('edit-context',self.src,'step','--ownership','checked').stdout)
        self.assertEqual(report['affected_tests'][0]['id'],4)
        self.assertTrue(all(c['source_inlined_vector'] for c in report['direct_callers']))
        self.assertEqual(report['named']['definition'],'@1:step(p:v2)v2=p+v2(1.0)')
        before=self.src.read_text()
        self.cli('patch',self.src,'step','--expect',report['named']['source_sha256'],
                 '--definition','@1:step(p:v2)r(dd)=r(dd)(p.x,p.y)','--ownership','checked',ok=False)
        self.assertEqual(self.src.read_text(),before)
        packet=json.loads(self.cli('ai-context',self.src,'--target','step','--mode','literal','--ownership','checked','--json').stdout)
        self.cli('patch',self.src,'step','--expect',report['named']['source_sha256'],
                 '--expect-context',packet['snapshot_sha256'],
                 '--replace','["1.0","2.0"]','--literal-only','--ownership','checked')
        self.assertEqual(self.src.read_text(),before.replace('p+v2(1.0)','p+v2(2.0)'))
        for mode in ('focused','slice','literal'):
            ctx=json.loads(self.cli('ai-context',self.src,'--target','step','--mode',mode,'--ownership','checked','--json').stdout)
            self.assertIn('&4',ctx['affected_tests'])
            if mode in ('slice','literal'):self.assertFalse(ctx['slice']['target_effects'][0]['owned_result'])
        packed=self.dir/'lib.nb';self.cli('pack',self.src,'--ownership','checked','-o',packed)
        # Explicit legacy numeric record calls, unlike internal named uses,
        # retain the ordinary checked owning record ABI in a packed file.
        lib=self.dir/'helper.cicada';lib.write_text(':names @10:make()v2=v2(7.0,8.0)')
        self.cli('pack',lib,'--ownership','checked','-o',packed)
        numeric=self.dir/'numeric.nr';numeric.write_text('@0()i{$0:r(dd)=@10();!$0[0];!$0[1];f($0);^0;}')
        self.assertIn(b'internal named vector-return helper',self.cli('check',numeric,'--lib',lib,'--ownership','checked',ok=False).stderr)
        if HOST:self.assertEqual(self.cli('run',numeric,'--lib',packed,'--ownership','checked').stdout,b'7\n8\n')

    def test_project_wrapper_and_generic_specialization(self):
        lib=self.dir/'lib.cicada'
        lib.write_text(''' :names
@<i:10,d:11>:grow(p:v2,k:t)v2=p*d(k)
@2:local()v2=grow.i(v2(1.0,2.0),3)+grow.d(v2(2.0),0.5)
@3:public()d=local().y
''')
        self.src.write_text(':names\n:use lib;\n@0(){!lib.score();^0;}')
        manifest=self.dir/'app.nproj'
        obj={'format':1,'modules':{'app':{'id':0,'file':self.src.name},'lib':{'id':4,'file':lib.name,'exports':{'score':3}}}}
        manifest.write_text(json.dumps(obj))
        self.cli('check',manifest,'--ownership','checked')
        if HOST:self.assertEqual(self.cli('run',manifest,'--ownership','checked').stdout,b'7\n')
        context=json.loads(self.cli('edit-context',manifest,'lib.local','--ownership','checked').stdout)
        self.assertTrue(context['direct_callers'])
        obj['modules']['lib']['exports']['bad']=2
        manifest.write_text(json.dumps(obj))
        self.assertIn(b'cannot be exported',self.cli('check',manifest,'--ownership','checked',ok=False).stderr)

    def test_shader_scalar_record_wrapper_source_packed_parity(self):
        self.src.write_text(''' :names
@1:color(scene:D,k:d)v3=v3(scene[0]*k,scene[1],scene[2])
@2:pixel(x:i,y:i,w:i,h:i,scene:D)r(dddd){
 c:=color(scene,d(x)/d(w));^r(dddd)(c.x,c.y,c.z,1.0);
}
''')
        pack=self.dir/'shader.nb';out=self.dir/'kernel'
        self.cli('pack',self.src,'--ownership','checked','-o',pack)
        for precision in ('f32','f64'):
            flags=('--precision',precision,'--scene-count','3','--format','glsl','-o',out)
            self.cli('gpu-image',self.src,'pixel',*flags);gl=out.read_bytes()
            self.cli('gpu-image',pack,'@2',*flags);self.assertEqual(out.read_bytes(),gl)
            if SHADERS:
                flags=('--precision',precision,'--scene-count','3','-o',out)
                self.cli('gpu-image',self.src,'pixel',*flags);spv=out.read_bytes()
                self.cli('gpu-image',pack,'@2',*flags);self.assertEqual(out.read_bytes(),spv)


if __name__=='__main__':unittest.main()
