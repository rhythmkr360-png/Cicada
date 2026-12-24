"""Material ABI, explicit base-level texture sample, profile and precision safety."""
from pathlib import Path
import math
import os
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
EXAMPLE=ROOT/'examples/gpu-graphics/material.cicada'
FLAT=ROOT/'examples/gpu-graphics/scene.cicada'
TOOLS=all(shutil.which(x) for x in ('glslangValidator','spirv-val'))


def inst(data):
    words=struct.unpack('<'+'I'*(len(data)//4),data);pos=5
    while pos<len(words):
        n,op=words[pos]>>16,words[pos]&65535
        if not n or pos+n>len(words):raise ValueError('malformed module')
        yield pos,op,words[pos+1:pos+n];pos+=n


class MaterialCompiler(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.d=Path(tmp.name)
        self.src=self.d/'material.cicada';self.src.write_bytes(EXAMPLE.read_bytes())
        self.out=self.d/'shader'
    def cli(self,*args,ok=True,env=None):
        r=subprocess.run([sys.executable,str(CLI),*map(str,args)],capture_output=True,text=True,timeout=60,env=env)
        if ok:self.assertEqual(r.returncode,0,r.stderr)
        else:self.assertEqual(r.returncode,2,(r.stdout,r.stderr))
        return r
    def compile(self,entry='vertex',stage='vertex',precision='f32',profile='material',fmt='glsl',src=None,out=None,ok=True,env=None):
        flags=['--profile',profile] if profile else []
        return self.cli('gpu-shader',src or self.src,entry,'--stage',stage,'--precision',precision,*flags,
                        '--format',fmt,'-o',out or self.out,ok=ok,env=env)

    def test_explicit_material_glsl_inputs_varyings_and_sample_order(self):
        self.compile()
        vertex=self.out.read_text()
        for line in ('layout(location=0) in vec3 cicada_position;', 'layout(location=1) in vec3 cicada_input_color;',
                     'layout(location=2) in vec2 cicada_input_uv;', 'layout(location=3) in vec3 cicada_input_normal;',
                     'layout(location=0) smooth out vec3 cicada_varying;', 'layout(location=1) smooth out vec2 cicada_uv;',
                     'layout(location=2) smooth out vec3 cicada_normal;',
                     'gl_Position=vec4(float(outv.a0),float(outv.a1),float(outv.a2),float(outv.a3));',
                     'cicada_varying=vec3(float(outv.a4),float(outv.a5),float(outv.a6));',
                     'cicada_uv=vec2(float(outv.a7),float(outv.a8));',
                     'cicada_normal=vec3(float(outv.a9),float(outv.a10),float(outv.a11));'):
            self.assertIn(line,vertex)
        self.assertNotIn('sampler2D',vertex);self.assertNotIn('textureLod',vertex);self.assertNotIn(' f2(',vertex)
        expected=['cicada_position.x','cicada_position.y','cicada_position.z',
                  'cicada_input_color.r','cicada_input_color.g','cicada_input_color.b',
                  'cicada_input_uv.x','cicada_input_uv.y',
                  'cicada_input_normal.x','cicada_input_normal.y','cicada_input_normal.z']
        self.assertIn('outv=f1('+','.join('float('+x+')' for x in expected)+');',vertex)
        for precision,typ in [('f32','float'),('f64','double')]:
            self.compile('fragment','fragment',precision)
            frag=self.out.read_text()
            for line in ('layout(location=0) smooth in vec3 cicada_varying;',
                         'layout(location=1) smooth in vec2 cicada_uv;',
                         'layout(location=2) smooth in vec3 cicada_normal;',
                         'layout(set=0,binding=0) uniform sampler2D cicada_texture;',
                         'vec4 cicada_texel=textureLod(cicada_texture,cicada_uv,0.0);'):
                self.assertIn(line,frag)
            self.assertEqual(frag.count('textureLod('),1)
            expected=['cicada_varying.'+x for x in 'rgb']+['cicada_uv.'+x for x in 'xy']+['cicada_normal.'+x for x in 'xyz']+['cicada_texel.'+x for x in 'rgba']
            self.assertIn('outv=f2('+','.join(f'{typ}({x})' for x in expected)+');',frag)
            self.assertIn('sqrt(',frag) # lighting is the authored Cicada body
            self.assertNotIn('gl_Position',frag);self.assertNotIn(' f1(',frag)

    @unittest.skipUnless(TOOLS,'optional glslangValidator and spirv-val')
    def test_material_spirv_both_profiles_source_packed_and_combined_sampler(self):
        packed=self.d/'material.nb';self.cli('pack',self.src,'--ownership','checked','-o',packed)
        for entry,stage,model in [(1,'vertex',0),(2,'fragment',4)]:
            for precision in ('f32','f64'):
                with self.subTest(stage=stage,precision=precision):
                    self.compile(str(entry),stage,precision,fmt='spirv')
                    data=self.out.read_bytes()
                    self.compile('@'+str(entry),stage,precision,fmt='spirv',src=packed)
                    self.assertEqual(data,self.out.read_bytes())
                    _,fp64=inspect_spirv(data,stage,precision,nr.Error,profile='material')
                    ops=list(inst(data));caps={a[0] for _,op,a in ops if op==17}
                    self.assertEqual(caps,{1} if precision=='f32' else {1,10})
                    self.assertEqual(fp64,precision=='f64')
                    self.assertEqual([a[0] for _,op,a in ops if op==15],[model])
                    samples=[a for _,op,a in ops if op==88]
                    self.assertEqual(len(samples),int(stage=='fragment'))
                    locs=sorted(a[2] for _,op,a in ops if op==71 and len(a)==3 and a[1]==30)
                    self.assertEqual(locs,[0,0,1,1,2,2,3] if stage=='vertex' else [0,0,1,2])
                    descriptors=[a for _,op,a in ops if op==71 and len(a)==3 and a[1] in (33,34)]
                    self.assertEqual(len(descriptors),2*int(stage=='fragment'))
                    if stage=='fragment':
                        self.assertTrue(all(a[2]==0 for a in descriptors))
                        self.assertEqual(descriptors[0][0],descriptors[1][0])
                        self.assertEqual(samples[0][4],2) # explicit Lod mask
                        self.assertTrue(any(op==43 and a[1]==samples[0][5] and a[2:]==(0,) for _,op,a in ops))
                    self.compile(str(entry),stage,precision,fmt='header')
                    self.assertIn(f'#define CICADA_{stage.upper()}_MATERIAL_PROFILE 1',self.out.read_text())
                    self.assertIn(f'#define CICADA_{stage.upper()}_REQUIRES_FLOAT64 {int(fp64)}',self.out.read_text())

    def test_flat_is_default_and_wrong_profile_rejected_before_output(self):
        for entry,stage in [(1,'vertex'),(2,'fragment')]:
            for fmt in ('glsl','spirv','header') if TOOLS else ('glsl',):
                self.compile(str(entry),stage,profile=None,fmt=fmt,src=FLAT)
                data=self.out.read_bytes()
                self.compile(str(entry),stage,profile='flat',fmt=fmt,src=FLAT)
                self.assertEqual(data,self.out.read_bytes())
                if fmt=='header':self.assertNotIn(b'MATERIAL_PROFILE',data)
                if fmt=='spirv':
                    with self.assertRaisesRegex(nr.Error,'wrong material location'):
                        inspect_spirv(data,stage,'f32',nr.Error,profile='material')
            self.out.write_bytes(b'preserve')
            r=self.compile(str(entry),stage,profile='material',src=FLAT,ok=False)
            self.assertIn('signature',r.stderr);self.assertEqual(self.out.read_bytes(),b'preserve')
            r=self.compile(str(entry),stage,profile='flat',ok=False)
            self.assertIn('signature',r.stderr);self.assertEqual(self.out.read_bytes(),b'preserve')
        self.cli('gpu-shader',self.src,'vertex','--stage','vertex','--precision','f32','--profile','unknown','-o',self.out,ok=False)
        self.assertEqual(self.out.read_bytes(),b'preserve')

    @unittest.skipUnless(TOOLS,'optional glslangValidator and spirv-val')
    def test_profile_interface_binding_and_lod_defensive_validation(self):
        self.compile('fragment','fragment',fmt='spirv');original=self.out.read_bytes()
        with self.assertRaisesRegex(nr.Error,'wrong flat location'):
            inspect_spirv(original,'fragment','f32',nr.Error)
        ops=list(inst(original));words=list(struct.unpack('<'+'I'*(len(original)//4),original))
        def changed(idx,value,reason):
            w=words.copy();w[idx]=value
            with self.assertRaisesRegex(nr.Error,reason):
                inspect_spirv(struct.pack('<'+'I'*len(w),*w),'fragment','f32',nr.Error,profile='material')
        bind=next(pos for pos,op,a in ops if op==71 and len(a)==3 and a[1]==33)
        changed(bind+3,1,'binding 0')
        uv=next(pos for pos,op,a in ops if op==71 and len(a)==3 and a[1]==30 and a[2]==1)
        changed(uv+3,4,'wrong material location')
        sample_pos,sample=next((pos,a) for pos,op,a in ops if op==88)
        changed(sample_pos+5,4,'LOD zero') # implicit gradient mask instead of explicit Lod
        lod_pos=next(pos for pos,op,a in ops if op==43 and a[1]==sample[5])
        changed(lod_pos+3,struct.unpack('<I',struct.pack('<f',1.0))[0],'LOD zero')
        changed(sample_pos,((words[sample_pos]>>16)<<16)|87,'unexpected image operation')
        self.assertEqual(self.out.read_bytes(),original)

    def test_material_malformed_source_and_no_validator_keep_artifact(self):
        self.out.write_bytes(b'keep existing')
        sig='@1(dddddddddddd)r(dddd)'
        for body,reason in [
            ('{!$0;^r(dddd)($0,$1,$2,1.0);}','statement print'),
            ('{$12:=r(dddd)($0,$1,$2,1.0);^$12;}','scalar d/b local'),
            ('{$12:=D(1);f($12);^r(dddd)($0,$1,$2,1.0);}','scalar d/b local'),
            ('{~$0<1.0{$0=$0+0.1;}^r(dddd)($0,$1,$2,1.0);}','loops'),
            ('=r(dddd)(@2($0),$1,$2,1.0) @2(d)d=@2($0)','recursive'),
        ]:
            self.src.write_text(sig+body)
            result=self.compile('1','fragment',ok=False)
            self.assertIn(reason,result.stderr);self.assertEqual(self.out.read_bytes(),b'keep existing')
        self.src.write_bytes(EXAMPLE.read_bytes())
        self.compile('fragment','fragment',env={**os.environ,'PATH':''})
        gl=self.out.read_bytes()
        r=self.compile('fragment','fragment',fmt='spirv',ok=False,env={**os.environ,'PATH':''})
        self.assertIn('glslangValidator is required',r.stderr);self.assertEqual(self.out.read_bytes(),gl)

    @unittest.skipUnless(sys.platform.startswith('linux') and __import__('platform').machine().lower() in ('amd64','x86_64'),'Linux x64 source math check')
    def test_authored_lighting_math_independent_oracle(self):
        # Exercise the exact authored material fragment directly as normal
        # native Cicada binary64 with explicit sampled color inputs. This
        # checks the example's reusable tint/lighting, not a GPU precision claim.
        normals=[(0.,0.,-1.),(0.,1.,0.),(0.,0.,1.),(0.,3.,-4.),(0.,0.,0.),(2.,1.,-4.)]
        colors=[(.8,.5,.3,.25,.5,.75,1.),(.1,.3,.5,.5,.25,.8,.9)]
        body=['@0()i{'];expected=[]
        for n in normals:
            q=math.hypot(*n);strength=.2+.8*max(0.,min(1.,-n[2]/q if q else 0.))
            for c in colors:
                rgb=c[:3];tex=c[3:]
                vals=(*rgb,.25,.75,*n,*tex)
                body.append('{using out:=fragment('+','.join(repr(float(v)) for v in vals)+');!out[0],out[1],out[2],out[3];}')
                expected.extend((rgb[0]*tex[0]*strength,rgb[1]*tex[1]*strength,rgb[2]*tex[2]*strength,tex[3]))
        body.append('^0;}')
        self.src.write_text(EXAMPLE.read_text()+'\n'+'\n'.join(body))
        for level in ('0','3'):
            q=self.cli('run',self.src,'--ownership','checked','-O'+level)
            actual=[float(v) for v in q.stdout.splitlines()]
            self.assertEqual(len(actual),len(expected))
            for a,b in zip(actual,expected):self.assertTrue(math.isclose(a,b,abs_tol=1e-15,rel_tol=1e-14),(a,b))


if __name__=='__main__':unittest.main()
