"""Independent geometric oracles for the ordinary geometry3d package."""
from pathlib import Path
import json
import math
import platform
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
CLI=ROOT/'cicada.py'
HOST=sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64','amd64')
OWN=('--ownership','checked')
PROJECT=ROOT/'packages/geometry3d.nproj'
PACKAGE=ROOT/'packages/geometry3d'
USES=':names\n:use vec3;\n:use mat4;\n:use mesh3;\n'


def add(a,b):return tuple(x+y for x,y in zip(a,b))
def sub(a,b):return tuple(x-y for x,y in zip(a,b))
def dot(a,b):return sum(x*y for x,y in zip(a,b))
def cross(a,b):return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
def unit(a):
    n=math.hypot(*a)
    return tuple(x/n for x in a) if n else (0.,0.,0.)


def flt(v):
    # All generated integer/dyadic fixtures have finite exact decimal forms.
    return repr(float(v))


def vec(v):return 'r(ddd)('+','.join(map(flt,v))+')'


def init(name,values,typ='D'):
    fmt=flt if typ=='D' else str
    return f'using {name}:={typ}({len(values)});'+''.join(f'{name}[{j}]={fmt(x)};' for j,x in enumerate(values))


@unittest.skipUnless(HOST,'native Linux x86-64 geometry runtime')
class Geometry3dTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.d=Path(tmp.name)
        shutil.copytree(PACKAGE,self.d/'geometry3d')
        self.p=self.d/'app.nproj';self.src=self.d/'app.cicada';self.lock=self.p.with_suffix('.nlock')
        self.p.write_text(json.dumps({'format':1,'modules':{'app':{'id':0,'file':self.src.name}},
                                     'packages':{'geometry3d':{'path':'geometry3d/geometry3d.npkg','version':'0.1.0'}}}))
    def cli(self,*args,ok=True):
        r=subprocess.run([sys.executable,str(CLI),*map(str,args)],capture_output=True,timeout=90)
        if ok:self.assertEqual(r.returncode,0,r.stderr.decode())
        else:self.assertNotEqual(r.returncode,0,r.stdout.decode())
        return r
    def program(self,body):
        self.src.write_text(USES+'@0()i{\n'+body+'\n^0;}\n')
        self.cli('lock',self.p,*OWN)
    def run_src(self,path,levels=('0','3'),c=True,packed=True):
        wire=self.d/'case.nb';elf=self.d/'program'
        self.cli('pack',path,*OWN,'-o',wire)
        results=[]
        for level in levels:
            self.cli('build',path,*OWN,'-O'+level,'-o',elf)
            image=elf.read_bytes()
            output=subprocess.check_output([elf],timeout=25)
            results.append(output)
            if packed and level in ('0','3'):
                self.cli('build',wire,*OWN,'-O'+level,'-o',elf)
                self.assertEqual(elf.read_bytes(),image)
                self.assertEqual(subprocess.check_output([elf],timeout=25),output)
        if c and shutil.which('cc'):
            self.cli('build',path,*OWN,'--backend','c','-O3','-o',elf)
            results.append(subprocess.check_output([elf],timeout=25))
        return results
    def assert_numbers(self,output,expected):
        lines=output.decode().splitlines()
        self.assertEqual(len(lines),len(expected))
        for j,(got,want) in enumerate(zip(lines,expected)):
            if isinstance(want,bool):
                self.assertEqual(got,str(want).lower(),j)
            else:
                self.assertTrue(math.isclose(float(got),want,rel_tol=3e-14,abs_tol=1e-14),(j,got,want))

    def test_cube_camera_mesh_pipeline_all_levels(self):
        committed=PROJECT.with_suffix('.nlock').read_bytes()
        self.cli('check',PROJECT,*OWN)
        t=self.cli('test',PROJECT,*OWN)
        self.assertIn(b'8/8 passed',t.stdout)
        # Independent cube geometry with the authored rotation, scale, view
        # and focal projection. No compiler code or benchmark tables used.
        corners=[(2*(j%2)-1,2*(j//2%2)-1,2*(j//4)-1) for j in range(8)]
        world=[(-y,2*x,z) for x,y,z in corners]
        indices=[0,2,1,1,2,3,4,5,6,5,7,6,0,4,2,4,6,2,1,3,5,5,3,7,
                 0,1,4,1,5,4,2,6,3,3,6,7]
        expected=[8,12,8,True,-1,-2,-1,1,2,1]
        for k in range(0,len(indices),3):
            a,b,c=(world[indices[j]] for j in range(k,k+3))
            expected.extend(unit(cross(sub(b,a),sub(c,a))))
        for x,y,z in world:
            z+=5;expected.extend((x/z,y/z,10/9*(1-1/z)))
        results=self.run_src(PROJECT,levels=('0','1','2','3','s'))
        for out in results:self.assert_numbers(out,expected)
        self.assertEqual(PROJECT.with_suffix('.nlock').read_bytes(),committed)

    def test_random_vectors_and_general_matrices(self):
        rng=random.Random(412036);body=[];expected=[]
        for j in range(24):
            a,b=tuple(rng.randrange(-12,13) for _ in range(3)),tuple(rng.randrange(-12,13) for _ in range(3))
            m=[rng.randrange(-5,6) for _ in range(16)]
            n=[rng.randrange(-5,6) for _ in range(16)]
            body.append('{using a:='+vec(a)+';using b:='+vec(b)+';using plus:=vec3.add(a,b);using minus:=vec3.sub(a,b);using scaled:=vec3.scale(a,2.0);using crossed:=vec3.cross(a,b);using blend:=vec3.lerp(a,b,0.25);using u:=vec3.unit(a);')
            body.append('!plus[0],plus[1],plus[2],minus[0],minus[1],minus[2],scaled[0],scaled[1],scaled[2],vec3.dot(a,b),crossed[0],crossed[1],crossed[2],vec3.length2(a),vec3.length(a),vec3.distance(a,b),blend[0],blend[1],blend[2],u[0],u[1],u[2],u[3];')
            expected.extend((*add(a,b),*sub(a,b),*(2*x for x in a),dot(a,b),*cross(a,b),dot(a,a),math.hypot(*a),math.dist(a,b),*(x+(y-x)*0.25 for x,y in zip(a,b)),any(a),*unit(a)))
            body.append(init('m',m)+init('n',n)+'using p:=mat4.mul(m,n);using t:=mat4.transpose(m);using h:=mat4.apply(m,a,2.0);')
            body.append('for k in 16{!p[k];}!h[0],h[1],h[2],h[3],h[4];for k in 16{!t[k];}}')
            expected.extend(sum(m[r*4+k]*n[k*4+c] for k in range(4)) for r in range(4) for c in range(4))
            expected.extend((True,*(dot(m[4*r:4*r+4],(*a,2)) for r in range(4))))
            expected.extend(m[4*c+r] for r in range(4) for c in range(4))
        self.program('\n'.join(body))
        for result in self.run_src(self.p):self.assert_numbers(result,expected)

    def test_extreme_vectors_camera_and_projection_guards(self):
        self.program('''
 using tiny:=vec3.unit_xyz(1.0e-320,0.0,0.0);
 using large:=vec3.unit_xyz(1.7e308,1.7e308,0.0);
 using bad:=vec3.unit_xyz(s(-1.0),0.0,0.0);
 using zero:=vec3.unit_xyz(0.0,-0.0,0.0);
 using inf:=vec3.unit_xyz(1.0/0.0,1.0,2.0);
 len:=vec3.length_xyz(1.0e308,1.0e308,0.0);
 !tiny[0]&&tiny[1]==1.0,large[0]&&large[1]>0.7&&large[1]<0.72,!bad[0]&&bad[1]==0.0,!zero[0],!inf[0],len>1.4e308&&len<1.5e308;
 using ortho:=mat4.orthographic(-2.0,2.0,-4.0,4.0,1.0,3.0);
 using a:=r(ddd)(-2.0,-4.0,1.0);using b:=r(ddd)(2.0,4.0,3.0);
 using oa:=mat4.project(ortho,a);using ob:=mat4.project(ortho,b);
 !oa[0],oa[1],oa[2],oa[3],ob[0],ob[1],ob[2],ob[3];
 using p:=mat4.perspective(1.0,2.0,1.0,4.0);
 using near:=r(ddd)(10.0,-10.0,1.0);using far:=r(ddd)(0.0,0.0,4.0);
 using behind:=r(ddd)(1.0,1.0,-1.0);using onplane:=r(ddd)(0.0,0.0,0.0);
 using np:=mat4.project(p,near);using fp:=mat4.project(p,far);using bp:=mat4.project(p,behind);using zp:=mat4.project(p,onplane);
 !np[0],np[1],np[2],np[3],fp[0],fp[3],!bp[0],!zp[0];
 using eye:=r(ddd)(2.0,0.0,0.0);using at:=r(ddd)(0.0,0.0,0.0);using up:=r(ddd)(0.0,1.0,0.0);
 using parallel:=r(ddd)(1.0,0.0,0.0);using right:=r(ddd)(0.0,0.0,1.0);
 using view:=mat4.look_at(eye,at,up);using e:=mat4.apply(view,eye,1.0);using t:=mat4.apply(view,at,1.0);using r:=mat4.apply(view,right,1.0);
 !e[0],e[1],e[2],e[3],t[1],t[2],t[3],r[1],r[2],r[3];
 using coincident:=mat4.look_at(eye,eye,up);using pole:=mat4.look_at(eye,at,parallel);
 using badnear:=mat4.perspective(1.0,1.0,0.0,4.0);using badfar:=mat4.perspective(1.0,1.0,2.0,1.0);
 using badortho:=mat4.orthographic(1.0,1.0,-1.0,1.0,0.0,1.0);using badm:=D(15);
 using badmul:=mat4.mul(view,badm);using badapply:=mat4.apply(badm,eye,1.0);
 !l(coincident)==0,l(pole)==0,l(badnear)==0,l(badfar)==0,l(badortho)==0,l(badmul)==0,!badapply[0],!mat4.affine(badm);
''')
        expected=[True]*6+[True,-1,-1,0,True,1,1,1,True,10,-20,0,True,1,True,True,
                          True,0,0,0,0,0,2,1,0,2]+[True]*8
        for result in self.run_src(self.p):self.assert_numbers(result,expected)

    def test_mesh_random_normals_and_batch_projection(self):
        rng=random.Random(16112)
        vertices=[tuple(rng.randrange(-12,13)/4 for _ in range(3)) for _ in range(40)]
        triangles=[tuple(rng.randrange(len(vertices)) for _ in range(3)) for _ in range(55)]
        triangles.extend([(0,0,0),(1,1,2),(2,3,3)])
        data=[v for t in vertices for v in t];indices=[i for t in triangles for i in t]
        body=init('points',data)+init('indices',indices,'I')+'''
 !mesh3.valid(points,indices);using normals:=mesh3.face_normals(points,indices);
 for k in l(normals){!normals[k];}
 using box:=mesh3.bounds(points);!box[0],box[1],box[2],box[3],box[4],box[5],box[6];
 using proj:=mat4.perspective(1.0,2.0,1.0,8.0);
 using ndc:=D(l(points));using mask:=B(l(points)/3);count:=mesh3.project_into(proj,points,ndc,mask);!count;
 for j in l(points)/3{
  k:=j*3;using v:=r(ddd)(points[k],points[k+1],points[k+2]);
  using ref:=mat4.project(proj,v);
  !mask[j],ndc[k],ndc[k+1],ndc[k+2],mask[j]==ref[0]&&ndc[k]==ref[1]&&ndc[k+1]==ref[2]&&ndc[k+2]==ref[3];
 }
 using shift:=mat4.translation(1.0,-2.0,3.0);using dst:=D(l(points));!mesh3.transform_into(shift,points,dst);
 for k in l(dst){!dst[k];}
'''
        self.program(body)
        expected=[True]
        for t in triangles:
            a,b,c=(vertices[k] for k in t);expected.extend(unit(cross(sub(b,a),sub(c,a))))
        expected.extend([True,*map(min,zip(*vertices)),*map(max,zip(*vertices))])
        count=sum(z>0 for x,y,z in vertices);expected.append(count)
        for x,y,z in vertices:
            if z>0:expected.extend((True,x/z,2*y/z,8/7*(1-1/z),True))
            else:expected.extend((False,0,0,0,True))
        expected.extend((len(vertices),*(v for x,y,z in vertices for v in (x+1,y-2,z+3))))
        for result in self.run_src(self.p):self.assert_numbers(result,expected)

    def test_invalid_shapes_no_writes_and_degenerate_normals(self):
        self.program('''
 using points:=D(9);points[3]=1.0e200;points[7]=1.0e200;
 using idx:I=map j in 3:j;using big:=mesh3.face_normals(points,idx);
 points[3]=1.0e-200;points[7]=1.0e-200;using small:=mesh3.face_normals(points,idx);
 idx[2]=1;using flat:=mesh3.face_normals(points,idx);idx[2]=-1;using bad:=mesh3.face_normals(points,idx);
 !big[0]==0.0&&big[1]==0.0&&big[2]==1.0,small[2]==1.0,flat[0]==0.0&&flat[1]==0.0&&flat[2]==0.0,!mesh3.valid(points,idx),l(bad)==0;
 using badp:=D(2);using badm:=D(15);using affine:=mat4.identity();using perspective:=mat4.perspective(1.0,1.0,1.0,3.0);
 using dst:D=map k in 9:7.0;using mask:B=map k in 3:T;
 !mesh3.transform_into(badm,points,dst)==-1,mesh3.transform_into(affine,badp,dst)==-1,mesh3.transform_into(perspective,points,dst)==-1;
 !mesh3.project_into(badm,points,dst,mask)==-1,mesh3.project_into(affine,badp,dst,mask)==-1;
 untouched:=all k in l(dst):dst[k]==7.0;untouched_mask:=all k in l(mask):mask[k];!untouched,untouched_mask;
 using empty:=D(0);using empty_mask:=B(0);using empty_idx:=I(0);using empty_result:=mesh3.transform(affine,empty);
 !mesh3.valid(empty,empty_idx),l(empty_result)==0,mesh3.transform_into(affine,empty,empty_result)==0,mesh3.project_into(perspective,empty,empty_result,empty_mask)==0;
 using box:=mesh3.bounds(empty);points[1]=s(-1.0);using invalid_box:=mesh3.bounds(points);
 !(!box[0]),(!invalid_box[0]);
''')
        expected=[True]*18
        for result in self.run_src(self.p):self.assert_numbers(result,expected)

    def test_box_primitives_vertices_and_face_order(self):
        self.program('''
 using p:=mesh3.box_vertices(2.0,3.0,4.0);using ix:=mesh3.box_indices();using n:=mesh3.face_normals(p,ix);
 !mesh3.valid(p,ix);for k in l(p){!p[k];}for k in l(ix){!ix[k];}for k in l(n){!n[k];}
 using flat:=mesh3.box_vertices(0.0,1.0,1.0);using bad:=mesh3.box_vertices(-1.0,1.0,1.0);
 using nan:=mesh3.box_vertices(s(-1.0),1.0,1.0);!l(flat)==24,l(bad)==0,l(nan)==0;
''')
        vertices=[((j%2*2-1)*2,(j//2%2*2-1)*3,(j//4*2-1)*4) for j in range(8)]
        indices=[0,2,1,1,2,3,4,5,6,5,7,6,0,4,2,4,6,2,1,3,5,5,3,7,
                 0,1,4,1,5,4,2,6,3,3,6,7]
        normals=[(0,0,-1),(0,0,1),(-1,0,0),(1,0,0),(0,-1,0),(0,1,0)]
        expected=[True,*[x for v in vertices for x in v],*indices,*[x for n in normals for _ in range(2) for x in n],True,True,True]
        for result in self.run_src(self.p):self.assert_numbers(result,expected)

    def test_checked_ownership_and_lock_rejection(self):
        self.program('using p:=D(3);using m:=mat4.identity();using out:=D(3);!mesh3.transform_into(m,p,out);')
        lock=self.lock.read_bytes()
        self.src.write_text(USES+'using p:=D(3);using m:=mat4.identity();!mesh3.transform_into(m,p,p);')
        r=self.cli('check',self.p,*OWN,ok=False)
        self.assertIn(b'borrow',r.stderr.lower())
        self.assertEqual(self.lock.read_bytes(),lock)
        self.src.write_text(USES+'using p:=D(3);using m:=mat4.identity();using out:=D(3);!mesh3.transform_into(m,p,out);')
        path=self.d/'geometry3d/vec3.nr';path.write_text(path.read_text()+'\n# unreviewed change\n')
        self.cli('check',self.p,*OWN,ok=False)
        self.assertEqual(self.lock.read_bytes(),lock)


if __name__=='__main__':unittest.main()
