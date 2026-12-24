"""Vulkan graphics shader ABI/precision, source-vs-packed and fail-closed checks."""
from pathlib import Path
import os
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import niral as nr
from graphics_shader import inspect_spirv

CLI=ROOT/'cicada.py'
TOOLS=all(shutil.which(x) for x in ('glslangValidator','spirv-val'))
EXAMPLE=ROOT/'examples/gpu-graphics/scene.cicada'


def instructions(data):
    words=struct.unpack('<'+'I'*(len(data)//4),data)
    pos=5
    while pos<len(words):
        n,op=words[pos]>>16,words[pos]&65535
        if not n or pos+n>len(words):raise ValueError('malformed module')
        yield op,words[pos+1:pos+n]
        pos+=n


class GraphicsCompiler(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.d=Path(tmp.name)
        self.src=self.d/'test.cicada';self.out=self.d/'shader';self.src.write_text(EXAMPLE.read_text())
    def cli(self,*args,ok=True,env=None):
        r=subprocess.run([sys.executable,str(CLI),*map(str,args)],capture_output=True,text=True,timeout=60,env=env)
        if ok:self.assertEqual(r.returncode,0,r.stderr)
        else:self.assertEqual(r.returncode,2,(r.stdout,r.stderr))
        return r
    def compile(self,entry='vertex',stage='vertex',precision='f32',fmt='glsl',src=None,output=None,ok=True,env=None):
        return self.cli('gpu-shader',src or self.src,entry,'--stage',stage,'--precision',precision,
                        '--format',fmt,'-o',output or self.out,ok=ok,env=env)

    def test_glsl_stage_abi_and_pure_helper_lowering(self):
        self.src.write_text(''' :names
@3:shade(v:d,flag:b)d{w:=v*2.0;?flag&&w>1.0{w=s(w)+d(T);}:{w=-w;}^w;}
@1:vertex(x:d,y:d,z:d,red:d,green:d,blue:d)r(ddddddd){
 ?x>0.0{^r(ddddddd)(shade(x,T),y,z,z,red,green,blue);}
 ^r(ddddddd)(x,y,z,z,red,green,blue);
}
@2:fragment(red:d,green:d,blue:d)r(dddd)=r(dddd)(shade(red,F),green,blue,1.0)
@99()i{!17;^0;}
''')
        self.compile()
        gl=self.out.read_text()
        self.assertIn('layout(location=0) in vec3 cicada_position;',gl)
        self.assertIn('layout(location=1) in vec3 cicada_input_color;',gl)
        self.assertIn('layout(location=0) smooth out vec3 cicada_varying;',gl)
        self.assertIn('gl_Position=vec4(float(outv.a0),float(outv.a1),float(outv.a2),float(outv.a3));',gl)
        self.assertIn('cicada_varying=vec3(float(outv.a4),float(outv.a5),float(outv.a6));',gl)
        for fragment in ('float f3(', 'bool v1', 'precise float', 'sqrt(v2)', 'if (', 'return CicadaStageResult('):
            # Named local IDs depend on authored slot order; sqrt expression
            # must be present, as must the directly returned value struct.
            self.assertIn(fragment,gl,fragment)
        self.assertNotIn('f99(',gl);self.assertNotIn('f2(',gl);self.assertNotIn('double ',gl)
        old=gl.encode();self.compile('@1');self.assertEqual(self.out.read_bytes(),old)
        self.compile('fragment','fragment')
        frag=self.out.read_text()
        self.assertIn('layout(location=0) smooth in vec3 cicada_varying;',frag)
        self.assertIn('layout(location=0) out vec4 cicada_color;',frag)
        self.assertIn('cicada_color=vec4(float(outv.a0),float(outv.a1),float(outv.a2),float(outv.a3));',frag)
        self.assertNotIn('gl_Position',frag);self.assertNotIn('f1(',frag)
        self.assertNotIn('f99(',frag)
        if TOOLS:
            self.compile(fmt='spirv');self.assertTrue(self.out.read_bytes().startswith(b'\x03\x02\x23\x07'))
            self.compile('fragment','fragment',fmt='spirv')
            self.compile(precision='f64',fmt='spirv')
            self.compile('fragment','fragment','f64',fmt='spirv')

    @unittest.skipUnless(TOOLS,'optional glslangValidator and spirv-val')
    def test_spirv_source_packed_same_bytes_and_features(self):
        wire=self.d/'scene.nb';self.cli('pack',self.src,'--ownership','checked','-o',wire)
        for entry,stage,model in [(1,'vertex',0),(2,'fragment',4)]:
            for profile in ('f32','f64'):
                self.compile(str(entry),stage,profile,fmt='spirv')
                raw=self.out.read_bytes()
                self.compile('@'+str(entry),stage,profile,fmt='spirv',src=wire)
                self.assertEqual(raw,self.out.read_bytes())
                _,fp64=inspect_spirv(raw,stage,profile,nr.Error)
                ops=list(instructions(raw));caps={v[0] for op,v in ops if op==17}
                self.assertIn(1,caps);self.assertNotIn(11,caps)
                self.assertEqual(fp64,10 in caps)
                if profile=='f32':self.assertNotIn(10,caps)
                else:self.assertIn(10,caps)
                self.assertEqual([v[0] for op,v in ops if op==15],[model])
                locations=[v[2] for op,v in ops if op==71 and len(v)==3 and v[1]==30]
                self.assertEqual(sorted(locations),[0,0,1] if stage=='vertex' else [0,0])
                if stage=='vertex':
                    # NoContraction decoration 42 on generated arithmetic.
                    self.assertTrue(any(op==71 and v[-1]==42 for op,v in ops))
                self.compile(str(entry),stage,profile,fmt='header')
                txt=self.out.read_text()
                self.assertIn(f'#define CICADA_{stage.upper()}_REQUIRES_FLOAT64 {int(fp64)}',txt)
                self.assertIn(f'static const uint32_t cicada_{stage}_spirv[]',txt)
                self.assertIn('0x07230203u',txt)

    def test_explicit_precision_and_finite_f32_literals(self):
        self.src.write_text('''
@1(dddddd)r(ddddddd)=r(ddddddd)(16777217.0,1.0e-45,$2,1.0,$3,$4,$5)
''')
        self.compile('1')
        gl=self.out.read_text()
        self.assertIn('16777216.0f',gl);self.assertIn('1.401298464324817e-45f',gl)
        self.assertNotIn('16777217.0',gl)
        self.compile('1',precision='f64')
        wide=self.out.read_text();self.assertIn('16777217.0lf',wide);self.assertIn('CicadaStageResult f1(double v0',wide)
        self.assertIn('float(outv.a0)',wide)
        if TOOLS:
            # SPIR-V literal words retain the selected precision and exact
            # rounded threshold (16777217 is not representable as f32).
            for profile,word in [('f32',struct.unpack('<I',struct.pack('<f',16777216.0))),('f64',struct.unpack('<II',struct.pack('<d',16777217.0)))]:
                self.compile('1',precision=profile,fmt='spirv')
                ops=list(instructions(self.out.read_bytes()))
                self.assertTrue(any(op==43 and v[2:]==word for op,v in ops))
            self.compile('1',precision='f64')
            wide=self.out.read_text()
        # Precision selection cannot be omitted or default to narrowing.
        self.cli('gpu-shader',self.src,'1','--stage','vertex','--format','glsl','-o',self.out,ok=False)
        self.assertEqual(self.out.read_text(),wide)
        for value,hint in [('1.0e39','outside finite f32 range'),('1.0e-50','underflows f32')]:
            self.src.write_text(f'@1(dddddd)r(ddddddd)=r(ddddddd)({value},$1,$2,1.0,$3,$4,$5)')
            r=self.compile('1',ok=False);self.assertIn(hint,r.stderr)
            self.assertEqual(self.out.read_text(),wide)
            self.compile('1',precision='f64')
            wide=self.out.read_text()
        r=self.cli('gpu-shader',self.src,'1','--stage','vertex','--precision','f32','--ownership','manual','-o',self.out,ok=False)
        self.assertIn('invalid choice',r.stderr)
        self.assertEqual(self.out.read_text(),wide)

    def test_unsupported_constructs_and_bounded_compilation_fail_closed(self):
        self.out.write_bytes(b'existing artifact')
        base='@1(dddddd)r(ddddddd)'
        result='r(ddddddd)($0,$1,$2,1.0,$3,$4,$5)'
        cases=[
          ('@1(ddd)r(ddddddd)=r(ddddddd)($0,$1,$2,1.0,0.0,0.0,0.0)','signature'),
          (base+'{!$0;^'+result+';}','statement print'),
          (base+'{~$0<1.0{$0=$0+1.0;}^'+result+';}','loops'),
          (base+'{$6:=D(2);f($6);^'+result+';}','scalar d/b local'),
          (base+'{$6:='+result+';^$6;}','scalar d/b local'),
          (base+'=r(ddddddd)(d(17),$1,$2,1.0,$3,$4,$5)','only d/b casts'),
          (base+'=r(ddddddd)(d(x10()),$1,$2,1.0,$3,$4,$5)','only d/b casts'),
          (base+'=@2($0)\n@2(d)r(ddddddd)=r(ddddddd)($0,0.0,0.0,1.0,1.0,1.0,1.0)','helpers must use only scalar'),
          (base+'=r(ddddddd)(@2($0),$1,$2,1.0,$3,$4,$5) @2(d)d=@2($0)','recursive'),
        ]
        for source,reason in cases:
            with self.subTest(reason=reason):
                self.src.write_text(source);r=self.compile('1',ok=False)
                self.assertIn(reason,r.stderr);self.assertEqual(self.out.read_bytes(),b'existing artifact')
        # A tiny acyclic function chain must not allow unbounded expanded
        # instructions after driver inlining.
        self.src.write_text(base+'=r(ddddddd)(@2($0),$1,$2,1.0,$3,$4,$5)\n'+
                            '\n'.join(f'@{i}(d)d=@{i+1}($0)+@{i+1}($0)' for i in range(2,21))+'\n@21(d)d=$0')
        self.assertIn('compilation budget',self.compile('1',ok=False).stderr)
        self.assertEqual(self.out.read_bytes(),b'existing artifact')

    def test_validator_unavailable_and_input_overwrite_protection(self):
        first=self.src.read_bytes();self.out.write_bytes(b'preserve')
        r=self.compile(output=self.src,ok=False);self.assertIn('overwrite',r.stderr);self.assertEqual(self.src.read_bytes(),first)
        self.compile(env={**os.environ,'PATH':''}) # GLSL mode requires no SDK.
        gl=self.out.read_bytes()
        r=self.compile(fmt='spirv',ok=False,env={**os.environ,'PATH':''})
        self.assertIn('glslangValidator is required',r.stderr);self.assertEqual(self.out.read_bytes(),gl)
        wire=self.d/'input.nb';self.cli('pack',self.src,'-o',wire,'--ownership','checked')
        p=wire.read_bytes();r=self.compile('1',src=wire,output=wire,ok=False)
        self.assertIn('overwrite',r.stderr);self.assertEqual(wire.read_bytes(),p)
        r=self.compile('1234567',ok=False);self.assertIn('entry',r.stderr)

    def test_linked_project_and_reachable_helper_selection(self):
        # No private repo, hidden imports, or raw GLSL source.
        helper=self.d/'pure.cicada';helper.write_text(':names @1:twice(x:d)d=x*2.0')
        self.src.write_text(''' :names
:use util;
@1:vertex(x:d,y:d,z:d,r:d,g:d,b:d)r(ddddddd)=r(ddddddd)(util.twice(x),y,z,1.0,r,g,b)
''')
        proj=self.d/'scene.nproj'
        proj.write_text(json.dumps({'format':1,'modules':{'app':{'id':0,'file':self.src.name,'exports':{'vertex':1}},
                                  'util':{'id':16500,'file':helper.name,'exports':{'twice':1}}}}))
        self.compile('app.vertex',src=proj);gl=self.out.read_bytes()
        self.assertIn(('float f'+str((16500<<16)|1)+'(').encode(),gl)
        wire=self.d/'scene.nb';self.cli('pack',proj,'--ownership','checked','-o',wire)
        self.compile('1',src=wire);self.assertEqual(self.out.read_bytes(),gl)
        old=helper.read_bytes();r=self.compile('app.vertex',src=proj,output=helper,ok=False)
        self.assertIn('overwrite',r.stderr);self.assertEqual(helper.read_bytes(),old)
        if TOOLS:self.compile('app.vertex',src=proj,fmt='spirv')


if __name__=='__main__':unittest.main()
