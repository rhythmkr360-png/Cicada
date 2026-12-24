"""Scalarized value vectors: source/packed ABI, effects, and tooling."""
import json
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import niral as nr
import aggregate_types as agg

ROOT=Path(__file__).resolve().parents[1]
CLI=ROOT/'cicada.py'
HOST=sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64','amd64')
SHADERS=all(shutil.which(x) for x in ('glslangValidator','spirv-val'))


def checked(source):
    fs=nr.Parser(source).program();nr.Checker(fs).check('checked');return fs


class NamedVectors(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
        self.src=self.d/'test.cicada'

    def cli(self,*args,ok=True):
        q=subprocess.run([sys.executable,str(CLI),*map(str,args)],capture_output=True,timeout=60)
        self.assertEqual(q.returncode,0 if ok else 2,(args,q.stdout,q.stderr))
        return q

    def test_alias_compatibility_and_ordinary_packed_identity(self):
        source=':names @1:v3(x:i)i=x+1 @2:dot(x:i)i=v3(x) @3:cross(x:i)i=dot(x) @4:length(x:i)i=cross(x) @5:normalize(x:i)i=length(x)'
        numeric='@1(i)i=$0+1 @2(i)i=@1($0) @3(i)i=@2($0) @4(i)i=@3($0) @5(i)i=@4($0)'
        fs=checked(source)
        self.assertEqual(nr.pack(fs),nr.pack(checked(numeric)))
        self.assertTrue(all('vectors' not in f.shortcuts for f in fs))
        scalar=':names @1:math(a:d,b:d)d=a*b+1.0'
        self.assertEqual(nr.pack(checked(scalar)),nr.pack(checked('@1(dd)d=$0*$1+1.0')))

    def test_scalarized_params_generic_and_no_heap(self):
        fs=checked(''' :names
@1:distance(a:v3,b:v3)d=length(a-b)
@<i:21,d:22>:scaled(a:v2,k:t)d=dot(a,a)*d(k)
@3:main(x:d)d{
 p:=v3(x);q:=v3(1.0,2.0,3.0);
 q.x+=1.0;
 ^distance(p,q)+scaled.i(v2(2.0,3.0),2)+scaled.d(v2(2.0),0.5);
}
''')
        self.assertEqual(fs[0].args,'dddddd');self.assertEqual(fs[0].vector_args,('v3','v3'))
        self.assertEqual(fs[1].args,'ddi');self.assertEqual(fs[2].args,'ddd')
        self.assertFalse(agg.present(fs))
        self.assertTrue(all(n.op not in ('vector_builtin','vector_component','vector_set_component','record_new','array_new') for f in fs for n in nr.walk(f.body)))
        data=nr.pack(fs);packed=nr.parse_bytes(data)[0];nr.Checker(packed).check('checked')
        self.assertEqual(nr.pack(packed),data)
        self.assertEqual(nr.pack(checked('\n'.join(nr.fmtfn(f) for f in fs))),data)

    @unittest.skipUnless(HOST,'native Linux x86-64')
    def test_splat_effects_order_lazy_and_alias_assignment(self):
        self.src.write_text(''' :names
@1:tick(tag:i,value:d)d{!tag;^value;}
@2:pair(a:v2,b:d)d=a.x+a.y+b
@0(){
 a:=v3(tick(1,2.0));
 !a.x,a.y,a.z;
 !tick(2,4.0)+dot(v2(tick(3,1.0),tick(4,2.0)),v2(3.0,4.0));
 !pair(v2(tick(5,2.0)),tick(6,3.0));
 ?F&&dot(v2(tick(99,1.0)),v2(1.0))>0.0{!999;}
 ?T||dot(v2(tick(98,1.0)),v2(1.0))>0.0{!7;}
 a=v3(1.0,2.0,3.0);a=v3(a.y,a.z,a.x);!a.x,a.y,a.z;
 a=cross(a,v3(0.0,0.0,1.0));!a.x,a.y,a.z;
 a=v3(2.0,4.0,6.0);a=a*2.0;!a.x,a.y,a.z;
 b:=normalize(v2(0.0));!b.x!=b.x;
 k:=0;
 ~dot(v2(tick(10+k,d(k))),v2(1.0,0.0))<2.0{k+=1;}
 ^0;
}
''')
        expected=b'1\n2\n2\n2\n2\n3\n4\n15\n5\n6\n7\n7\n2\n3\n1\n3\n-2\n0\n4\n8\n12\ntrue\n10\n11\n12\n'
        packed=self.d/'test.nb';self.cli('pack',self.src,'--ownership','checked','-o',packed)
        for p in (self.src,packed):
            for flags in (('-O0',),('-O3',)):
                self.assertEqual(self.cli('run',p,'--ownership','checked',*flags).stdout,expected)
            if shutil.which('cc'):self.assertEqual(self.cli('run',p,'--ownership','checked','--backend','c','-O3').stdout,expected)

    def test_shape_type_ownership_and_abi_failures(self):
        cases=[
            ('@1()d=v3(1.0,2.0).x','requires one d splat'),
            ('@1()d=v2(1.0,2).x','type mismatch'),
            ('@1()d=v2(1.0).z','out of range'),
            ('@1()d=(v2(1.0)+v3(1.0)).x','requires v2'),
            ('@1()d=dot(v2(1.0),v3(1.0))','requires v2'),
            ('@1()d=cross(v2(1.0),v2(1.0)).x','requires two v3'),
            ('@1()d=(v3(1.0)+2.0).x','unsupported vector/scalar'),
            ('@1()d{v:=v3(1.0);v.w=2.0;^v.x;}','out of range'),
            ('@1()d{v:v2=v3(1.0);^v.x;}','requires v2'),
            ('@1(v:v2)d=v.x @2()d=@1(v3(1.0))','requires v2'),
            ('@1(v:v2)d=v.x @2()d=@1(1.0,2.0)','wrong vector signature'),
            ('@1(v:v2)v2=v','vector returns are not supported'),
            ('@1(v:v2)d=extern("libm.so.6","sqrt")','foreign ABI'),
            ('@1()d{using v:=v3(1.0);^v.x;}','do not use using'),
            ('@1()d=v3(1.0)','needs a scalar'),
        ]
        for src,message in cases:
            with self.subTest(src=src),self.assertRaisesRegex(nr.Error,message):checked(':names '+src)

    def test_source_patch_signature_grouping_and_context(self):
        original='@1:score(a:v2,b:d)d=a.x+a.y+b'
        self.src.write_text(':names\n'+original+'\n&2=score(v2(1.0),2.0)==4.0\n')
        report=json.loads(self.cli('edit-context',self.src,'score').stdout)
        self.assertEqual(report['named']['definition'],original)
        digest=report['named']['source_sha256']
        before=self.src.read_bytes()
        self.cli('patch',self.src,'score','--expect',digest,'--definition','@1:score(a:d,b:v2)d=a+b.x+b.y',ok=False)
        self.assertEqual(self.src.read_bytes(),before)
        self.cli('patch',self.src,'score','--expect',digest,'--definition','@1:score(a:v2,b:d)d=dot(a,v2(1.0))+b')
        self.assertEqual(self.src.read_text(),before.decode().replace(original,'@1:score(a:v2,b:d)d=dot(a,v2(1.0))+b'))
        if HOST:self.assertIn(b'1/1 passed',self.cli('test',self.src).stdout)

    def test_project_scalar_boundary_and_packed_link(self):
        lib=self.d/'lib.cicada';lib.write_text(':names @1:mag(v:v3)d=length(v)')
        self.src.write_text(':names\n:use lib;\n@0(){v:=v3(3.0,4.0,0.0);!lib.mag(v.x,v.y,v.z);^0;}')
        proj=self.d/'test.nproj';proj.write_text(json.dumps({'format':1,'modules':{
            'app':{'id':0,'file':self.src.name},'lib':{'id':4,'file':lib.name,'exports':{'mag':1}}}}))
        packed=self.d/'link.nb';self.cli('pack',proj,'--ownership','checked','-o',packed)
        if HOST:
            self.assertEqual(self.cli('run',proj,'--ownership','checked').stdout,b'5\n')
            self.assertEqual(self.cli('run',packed,'--ownership','checked').stdout,b'5\n')
        self.src.write_text(self.src.read_text().replace('v.x,v.y,v.z','v'))
        self.assertIn(b'needs a scalar',self.cli('check',proj,'--ownership','checked',ok=False).stderr)

    def test_gpu_image_scalarized_shader_and_packed_parity(self):
        self.src.write_text(''' :names
@1:shade(v:v3)d=dot(normalize(v),v3(0.0,1.0,0.0))
@2:pixel(x:i,y:i,width:i,height:i,scene:D)r(dddd){
 v:=v3(scene[0],scene[1],scene[2]);n:=normalize(v);
 ^r(dddd)(n.x,shade(v),n.z,1.0);
}
''')
        out=self.d/'shader';pack=self.d/'shader.nb'
        self.cli('pack',self.src,'--ownership','checked','-o',pack)
        for fp in ('f32','f64'):
            args=('--precision',fp,'--scene-count','3','--format','glsl','-o',out)
            self.cli('gpu-image',self.src,'pixel',*args);gl=out.read_bytes()
            self.assertIn(b'f1(',gl);self.assertIn(b'sqrt(',gl)
            self.cli('gpu-image',pack,'@2',*args);self.assertEqual(out.read_bytes(),gl)
            if SHADERS:
                args=('--precision',fp,'--scene-count','3','-o',out)
                self.cli('gpu-image',self.src,'pixel',*args);spv=out.read_bytes()
                self.cli('gpu-image',pack,'@2',*args);self.assertEqual(out.read_bytes(),spv)


if __name__=='__main__':unittest.main()
