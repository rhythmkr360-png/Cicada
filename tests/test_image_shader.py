"""Portable GPU image ABI, index/loop proofs, and validated compute modules."""
from pathlib import Path
import json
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
from image_shader import inspect_spirv,MAX_DIM,MAX_PIXELS,MAX_SCENE

CLI=ROOT/'cicada.py'
EXAMPLE=ROOT/'examples/gpu-image/gradient.cicada'
TOOLS=all(shutil.which(x) for x in ('glslangValidator','spirv-val'))


def ins(data):
    w=struct.unpack('<'+'I'*(len(data)//4),data);i=5
    while i<len(w):
        n,op=w[i]>>16,w[i]&65535
        if not n or i+n>len(w):raise ValueError('malformed SPIR-V')
        yield i,op,w[i+1:i+n];i+=n


class ImageCompiler(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.d=Path(tmp.name)
        self.src=self.d/'pixel.cicada';self.src.write_bytes(EXAMPLE.read_bytes())
        self.out=self.d/'shader'
    def cli(self,*args,ok=True,env=None):
        r=subprocess.run([sys.executable,str(CLI),*map(str,args)],capture_output=True,text=True,timeout=60,env=env)
        self.assertEqual(r.returncode,0 if ok else 2,(r.stdout,r.stderr))
        return r
    def compile(self,entry='pixel',precision='f32',count=3,fmt='glsl',src=None,out=None,ok=True,env=None):
        return self.cli('gpu-image',src or self.src,entry,'--precision',precision,'--scene-count',count,
                        '--format',fmt,'-o',out or self.out,ok=ok,env=env)
    def source(self,body):
        self.src.write_text(':names @1:pixel(x:i,y:i,width:i,height:i,scene:D)r(dddd)'+body)

    def test_guarded_abi_counted_scene_reads_and_quantization(self):
        self.compile()
        gl=self.out.read_text()
        for line in ('layout(local_size_x=64,local_size_y=1,local_size_z=1) in;',
                     'layout(set=0,binding=0,std430) readonly buffer Scene { float scene_values[]; };',
                     'layout(set=0,binding=1,std430) writeonly buffer Pixels { uint result_cells[]; };',
                     'layout(push_constant) uniform Job { uint width; uint height; uint scene_count; uint base; } job;',
                     f'job.width>{MAX_DIM}u || job.height>{MAX_DIM}u',
                     f'total>{MAX_PIXELS}u || job.scene_count!=3u || job.base>=total',
                     'if (job.scene_count>uint(scene_values.length()) || total>uint(result_cells.length())) return;',
                     'gl_GlobalInvocationID.x>=total-job.base',
                     'uint pixel=job.base+gl_GlobalInvocationID.x;',
                     'int x=int(pixel%job.width); int y=int(pixel/job.width);',
                     'if (isnan(x) || x<=0.0) return 0u;',
                     'if (x>=1.0) return 255u;',
                     'precise float scaled=x*255.0;',
                     'precise float rounded=scaled+0.5;',
                     'return uint(floor(rounded));',
                     'result_cells[pixel]=channel(float(outv.a0))|(channel(float(outv.a1))<<8)|(channel(float(outv.a2))<<16)|(channel(float(outv.a3))<<24);',
                     'while (','float(scene_values['):
            self.assertIn(line,gl)
        self.assertIn('CicadaStageResult f1(int v0,int v1,int v2,int v3)',gl)
        self.assertNotIn('uint64_t',gl);self.assertNotIn('double ',gl)
        self.assertNotIn('texture(',gl)
        # The scene has no handle or dynamic allocation in the GPU function.
        self.assertNotIn('int v4,',gl)
        if TOOLS:self.compile(fmt='spirv')

    @unittest.skipUnless(TOOLS,'optional glslangValidator and spirv-val')
    def test_actual_spirv_f32_f64_packed_parity_and_header(self):
        packed=self.d/'input.nb';self.cli('pack',self.src,'--ownership','checked','-o',packed)
        for precision in ('f32','f64'):
            with self.subTest(precision=precision):
                self.compile(precision=precision,fmt='spirv');data=self.out.read_bytes()
                self.compile('@1',precision=precision,fmt='spirv',src=packed)
                self.assertEqual(data,self.out.read_bytes())
                _,fp64=inspect_spirv(data,precision,nr.Error)
                self.assertEqual(fp64,precision=='f64')
                ops=list(ins(data));caps={a[0] for _,op,a in ops if op==17}
                self.assertEqual(caps,{1} if precision=='f32' else {1,10})
                self.assertEqual([a[0] for _,op,a in ops if op==15],[5])
                self.assertEqual([a[2:] for _,op,a in ops if op==16 and len(a)==5 and a[1]==17],[(64,1,1)])
                self.assertTrue(any(op==246 for _,op,a in ops)) # OpLoopMerge
                self.assertTrue(any(op==71 and a[-1]==42 for _,op,a in ops)) # NoContraction
                self.compile(precision=precision,fmt='header')
                text=self.out.read_text()
                self.assertIn('#define CICADA_IMAGE_SCENE_COUNT 3u',text)
                self.assertIn(f'#define CICADA_IMAGE_REQUIRES_FLOAT64 {int(fp64)}',text)

    def test_empty_scene_fixed_literal_bounds_and_exact_dynamic_iteration(self):
        self.source('=r(dddd)(d(x)/d(width),d(y)/d(height),d(l(scene)),1.0)')
        self.compile(count=0)
        self.assertIn('job.scene_count!=0u',self.out.read_text())
        if TOOLS:self.compile(count=0,fmt='spirv')
        self.source('=r(dddd)(scene[1048575],d(l(scene)),0.0,1.0)')
        self.compile(count=MAX_SCENE)
        self.assertIn('scene_values[1048575]',self.out.read_text())
        self.source('=r(dddd)(scene[1048576],0.0,0.0,1.0)')
        previous=self.out.read_bytes()
        r=self.compile(count=MAX_SCENE,ok=False);self.assertIn('scene index',r.stderr)
        self.assertEqual(self.out.read_bytes(),previous)
        self.source('''{
 total:=0.0;sum:=0;
 for j in l(scene)/7{
  total+=scene[7*j+6];sum+=j;
 }
 total+=scene[sum];
 for j in 2{for k in 3{total+=scene[3*j+k];}}
 counter:=0;~counter<3{total+=scene[counter];counter+=1;}
 ^r(dddd)(total,d(sum),d(l(scene)),1.0);
}''')
        self.compile(count=21)
        if TOOLS:self.compile(count=21,fmt='spirv')
        self.source('''{
 index:=0;?x>0{index=2;only:=scene[index];}:{index=1;}
 ^r(dddd)(scene[index],d(index),0.0,1.0);
}''')
        self.compile(count=3)
        self.source('''{index:=0;?x>0{index=3;}:{index=1;}^r(dddd)(scene[index],0.0,0.0,1.0);}''')
        r=self.compile(count=3,ok=False);self.assertIn('scene index',r.stderr)

    def test_integer_memory_loop_and_effect_rejection_fail_closed(self):
        self.out.write_bytes(b'existing artifact')
        cases=[
          ('=r(dddd)(scene[3],0.0,0.0,1.0)','scene index'),
          ('=r(dddd)(scene[-1],0.0,0.0,1.0)','scene index'),
          ('=r(dddd)(scene[x],0.0,0.0,1.0)','scene index'),
          ('=r(dddd)(d(x*300000),0.0,0.0,1.0)','signed32 range'),
          ('=r(dddd)(d(2147483647+1),0.0,0.0,1.0)','signed32 range'),
          ('=r(dddd)(d(i(0.5)),0.0,0.0,1.0)','d-to-i casts'),
          ('=r(dddd)(d(x/0),0.0,0.0,1.0)','positive divisor'),
          ('=r(dddd)(d((-1)%2),0.0,0.0,1.0)','nonnegative dividend'),
          ('{scene[0]=1.0;^r(dddd)(0.0,0.0,0.0,1.0);}','unsupported statement element_set'),
          ('{using a:=D(1);^r(dddd)(a[0],0.0,0.0,1.0);}','scalar i/d/b'),
          ('{!x;^r(dddd)(0.0,0.0,0.0,1.0);}','unsupported statement print'),
          ('{total:=0.0;for j in 257{total+=d(j);}^r(dddd)(total,0.0,0.0,1.0);}','fixed iterations'),
          ('{total:=0.0;for j in width{total+=d(j);}^r(dddd)(total,0.0,0.0,1.0);}','compile-time singletons'),
          ('{j:=0;end:=3;~j<end{j+=1;end+=1;}^r(dddd)(d(j),0.0,0.0,1.0);}','stable bound'),
          ('{j:=0;~j<3{j+=1;j+=1;}^r(dddd)(d(j),0.0,0.0,1.0);}','one unconditional'),
          ('{j:=0;~j<3{?x>0{j+=1;}}^r(dddd)(d(j),0.0,0.0,1.0);}','one unconditional'),
          ('{j:=0;~j<3{j+=2;}^r(dddd)(d(j),0.0,0.0,1.0);}','update must be +1'),
          ('{j:=0;~j<3{j-=1;}^r(dddd)(d(j),0.0,0.0,1.0);}','update must be +1'),
        ]
        for body,reason in cases:
            with self.subTest(body=body):
                self.source(body);r=self.compile(ok=False)
                self.assertIn(reason,r.stderr);self.assertEqual(self.out.read_bytes(),b'existing artifact')
        self.src.write_text(''' :names
@2:bad(scene:D)d=scene[0]
@1:pixel(x:i,y:i,width:i,height:i,scene:D)r(dddd)=r(dddd)(bad(scene),0.0,0.0,1.0)
''')
        self.assertIn('helpers must use only scalar d/b',self.compile(ok=False).stderr)
        self.src.write_text(''' :names
@2:bad(x:i)d=d(x)
@1:pixel(x:i,y:i,width:i,height:i,scene:D)r(dddd)=r(dddd)(bad(x),0.0,0.0,1.0)
''')
        self.assertIn('helpers must use only scalar d/b',self.compile(ok=False).stderr)
        self.src.write_text(''' :names
@2:bad(x:d)d=bad(x)
@1:pixel(x:i,y:i,width:i,height:i,scene:D)r(dddd)=r(dddd)(bad(1.0),0.0,0.0,1.0)
''')
        self.assertIn('recursive',self.compile(ok=False).stderr)
        self.assertEqual(self.out.read_bytes(),b'existing artifact')

    def test_nested_expanded_work_budget(self):
        self.out.write_bytes(b'preserve')
        self.source('{total:=0.0;for j in 256{for k in 256{total+=d(j)+d(k);}}^r(dddd)(total,0.0,0.0,1.0);}')
        self.assertIn('work exceeds',self.compile(ok=False).stderr)
        self.assertEqual(self.out.read_bytes(),b'preserve')

    @unittest.skipUnless(TOOLS,'optional glslangValidator and spirv-val')
    def test_defensive_spirv_storage_and_local_size_checks(self):
        self.compile(fmt='spirv');data=self.out.read_bytes()
        words=list(struct.unpack('<'+'I'*(len(data)//4),data));ops=list(ins(data))
        def changed(idx,val,reason):
            w=words.copy();w[idx]=val
            with self.assertRaisesRegex(nr.Error,reason):inspect_spirv(struct.pack('<'+'I'*len(w),*w),'f32',nr.Error)
        local=next(p for p,op,a in ops if op==16 and len(a)==5 and a[1]==17)
        changed(local+3,32,'local size')
        bind=next(p for p,op,a in ops if op==71 and len(a)==3 and a[1]==33 and a[2]==1)
        changed(bind+3,2,'storage binding')
        stride=next(p for p,op,a in ops if op==71 and len(a)==3 and a[1]==6)
        changed(stride+3,8,'wrong read-only f32 or write-only')
        offset=next(p for p,op,a in ops if op==72 and len(a)==4 and a[2]==35 and a[3]==12)
        changed(offset+4,16,'push ABI')
        writable=next(p for p,op,a in ops if op==72 and len(a)==3 and a[2]==24)
        changed(writable+3,25,'wrong read-only f32 or write-only')
        self.assertEqual(self.out.read_bytes(),data)

    def test_cli_precision_scene_count_validator_and_overwrite(self):
        original=self.src.read_bytes();self.out.write_bytes(b'preserve')
        for count in (-1,MAX_SCENE+1):
            self.assertIn('scene count',self.compile(count=count,ok=False).stderr)
        self.cli('gpu-image',self.src,'pixel','--scene-count','3','-o',self.out,ok=False)
        self.cli('gpu-image',self.src,'pixel','--precision','f32','-o',self.out,ok=False)
        self.cli('gpu-image',self.src,'pixel','--precision','f32','--scene-count','3','--ownership','manual','-o',self.out,ok=False)
        self.assertEqual(self.out.read_bytes(),b'preserve')
        self.assertIn('overwrite',self.compile(out=self.src,ok=False).stderr)
        self.assertEqual(self.src.read_bytes(),original)
        self.compile(env={**os.environ,'PATH':''});gl=self.out.read_bytes()
        self.assertIn('glslangValidator is required',self.compile(fmt='spirv',ok=False,env={**os.environ,'PATH':''}).stderr)
        self.assertEqual(self.out.read_bytes(),gl)

    def test_linked_project_helper_and_flattened_ast(self):
        helper=self.d/'colors.cicada';helper.write_text(':names @1:twice(v:d)d=2.0*v')
        self.src.write_text(''' :names
:use colors;
@1:pixel(x:i,y:i,width:i,height:i,scene:D)r(dddd)=r(dddd)(colors.twice(scene[0]),d(x)/d(width),d(y)/d(height),1.0)
''')
        proj=self.d/'image.nproj';proj.write_text(json.dumps({'format':1,'modules':{
            'app':{'id':0,'file':self.src.name,'exports':{'pixel':1}},
            'colors':{'id':16501,'file':helper.name,'exports':{'twice':1}}}}))
        self.compile('app.pixel',count=1,src=proj);data=self.out.read_bytes()
        self.assertIn(('float f'+str((16501<<16)|1)+'(').encode(),data)
        packed=self.d/'image.nb';self.cli('pack',proj,'--ownership','checked','-o',packed)
        self.compile('@1',count=1,src=packed);self.assertEqual(self.out.read_bytes(),data)
        first=helper.read_bytes();self.assertIn('overwrite',self.compile('app.pixel',count=1,src=proj,out=helper,ok=False).stderr)
        self.assertEqual(helper.read_bytes(),first)


if __name__=='__main__':unittest.main()
