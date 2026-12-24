"""Independent pixel oracle and real checked gfx package execution."""
from pathlib import Path
import json
from fractions import Fraction
import math
import platform
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1];CLI=ROOT/'cicada.py'
LINUX=sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64','amd64')
def invoke(*args,expected=0):
    p=subprocess.run([sys.executable,CLI,*map(str,args)],capture_output=True,timeout=60)
    if p.returncode!=expected:raise AssertionError((args,p.returncode,p.stderr.decode(),p.stdout.decode()))
    return p.stdout

def snap(x):
    # Exact 1/256-pixel rounding, ties away from zero.
    return math.floor(x*256+0.5) if x>=0 else math.ceil(x*256-0.5)
def edge(a,b,p):return (b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])
def top_left(a,b):return b[1]<a[1] or (b[1]==a[1] and b[0]>a[0])
def oracle(width,height,faces,bg):
    """Brute-force all pixel centres. Independent of raster bounds/increments."""
    pixels=[bg]*(width*height);depth=[2.0]*len(pixels);counts=[]
    for vertices,rgb in faces:
        points=[(snap(x),snap(y),z) for x,y,z in vertices]
        a,b,c=points;area=edge(a,b,c)
        if area<0:b,c=c,b;area=-area
        changed=0
        if area:
            edges=[(b,c),(c,a),(a,b)]
            for y in range(height):
                for x in range(width):
                    p=(256*x+128,256*y+128)
                    e=[edge(v,w,p) for v,w in edges]
                    if not all(weight>0 or (weight==0 and top_left(v,w))
                               for weight,(v,w) in zip(e,edges)):continue
                    if a[2]==b[2]==c[2]:z=a[2]
                    else:z=min(1,max(0,(e[0]*a[2]+e[1]*b[2]+e[2]*c[2])/area))
                    at=y*width+x
                    if z<depth[at]:pixels[at]=rgb;depth[at]=z;changed+=1
        counts.append(changed)
    return pixels,depth,counts

def camera_fan(vertices,width,height,focal,near,far):
    """Exact rational clipping and projection reference (no raster stepping)."""
    polygon=[tuple(Fraction(v) for v in xyz) for xyz in vertices]
    for plane,above in ((Fraction(near),True),(Fraction(far),False)):
        clipped=[]
        if not polygon:break
        for a,b in zip(polygon[-1:]+polygon[:-1],polygon):
            ain=a[2]>=plane if above else a[2]<=plane
            bin=b[2]>=plane if above else b[2]<=plane
            if ain!=bin:
                denom=b[2]-a[2]
                cross=[(a[i]*(b[2]-plane)+b[i]*(plane-a[2]))/denom for i in (0,1)]
                clipped.append((cross[0],cross[1],plane))
            if bin:clipped.append(b)
        polygon=clipped
    projected=[]
    for x,y,z in polygon:
        projected.append(tuple(map(float,(Fraction(width,2)+Fraction(focal)*x/z,
            Fraction(height,2)-Fraction(focal)*y/z,Fraction(far)*(z-near)/(z*(far-near))))))
    return [(projected[0],projected[i],projected[i+1]) for i in range(1,len(projected)-1)]

class Fixture(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
        shutil.copytree(ROOT/'packages/gfx',self.d/'gfx')
        self.src=self.d/'app.nr';self.project=self.d/'scene.nproj'
        self.project.write_text(json.dumps({'format':1,'modules':{'app':{'id':0,'file':'app.nr'}},
                       'packages':{'gfx':{'path':'gfx/gfx.npkg','version':'0.1.0'}}}))
    def make(self,source):
        self.src.write_text(':names\n:use gfx;\n'+source)
        invoke('lock',self.project,'--ownership','checked')
    def run_project(self,opt='3'):
        return invoke('run',self.project,'--ownership','checked','-O',opt).decode().splitlines()

    def test_committed_package_lock_is_exact(self):
        with tempfile.TemporaryDirectory() as t:
            d=Path(t)
            shutil.copytree(ROOT/'packages/gfx',d/'gfx')
            (d/'apps').mkdir()
            for f in ('gfx-demo.nproj','gfx-demo.nlock','apps/gfx-demo.nr'):
                shutil.copyfile(ROOT/'packages'/f,d/f)
            p=d/'gfx-demo.nproj';locked=p.with_suffix('.nlock').read_bytes()
            invoke('check',p,'--ownership','checked');invoke('lock',p,'--ownership','checked')
            self.assertEqual(locked,p.with_suffix('.nlock').read_bytes())

    def test_checked_exclusive_borrows(self):
        for body in (
            'using xyz:=D(3);gfx.project(xyz,xyz,2,2,2.0,1.0,5.0);^0;',
            'using colors:=I(4);using depth:=D(4);using indices:=I(3);using face:=I(1);gfx.mesh(colors,depth,2,2,depth,indices,face);^0;'):
            self.src.write_text(':names :use gfx; @0()i{'+body+'}')
            invoke('lock',self.project,'--ownership','checked',expected=2)

    @unittest.skipUnless(LINUX,'Linux x64 native execution')
    def test_shared_edges_winding_depth_and_demo(self):
        expected=oracle(8,8,[([(1,1,.5),(7,1,.5),(7,7,.5)],16711680),
                             ([(1,1,.5),(7,7,.5),(1,7,.5)],65280),
                             ([(2,2,.25),(6,2,.25),(2,6,.25)],255)],0)
        self.assertEqual(expected[2],[21,15,6])
        got=list(map(int,invoke('run',ROOT/'packages/gfx-demo.nproj','--ownership','checked').splitlines()))
        self.assertEqual(got[:3],[0,36,6]);self.assertEqual(got[3:],expected[0])
        self.make("""@0()i{
 using colors:=I(16);using depth:=D(16);
 !gfx.clear(colors,depth,4,4,0);
 !gfx.triangle(colors,depth,4,4,0.0,0.0,0.7,4.0,0.0,0.7,0.0,4.0,0.7,1);
 !gfx.triangle(colors,depth,4,4,0.0,0.0,0.7,0.0,4.0,0.7,4.0,0.0,0.7,2);
 !gfx.triangle(colors,depth,4,4,0.0,0.0,0.8,4.0,0.0,0.8,0.0,4.0,0.8,3);
 !gfx.triangle(colors,depth,4,4,0.0,0.0,0.2,0.0,4.0,0.2,4.0,0.0,0.2,4);
 !gfx.triangle(colors,depth,4,4,0.0,0.0,0.2,0.0,4.0,0.2,4.0,0.0,0.2,5);
 for j in l(colors){!colors[j];} ^0;
}""")
        vals=list(map(int,self.run_project()))
        self.assertEqual(vals[:6],[0,6,0,0,6,0])
        pix,_,_=oracle(4,4,[([(0,0,.2),(0,4,.2),(4,0,.2)],4)],0)
        self.assertEqual(vals[6:],pix)

    @unittest.skipUnless(LINUX,'Linux x64 native execution')
    def test_projection_conventions_endpoints_and_atomic_failure(self):
        self.make("""@0()i{
 using camera:=D(9);using screen:=D(9);
 camera[2]=1.0;camera[3]=1.0;camera[4]=1.0;camera[5]=2.0;
 camera[6]=-1.0;camera[7]=-1.0;camera[8]=5.0;
 !gfx.project(camera,screen,8,6,4.0,1.0,5.0);
 for j in l(screen){!screen[j];}
 camera[8]=6.0;
 !gfx.project(camera,screen,8,6,4.0,1.0,5.0);
 !gfx.project(camera,screen,8,6,0.0,1.0,5.0);
 !gfx.project(camera,screen,8,6,4.0,1.0,1.0);
 for j in l(screen){!screen[j];}
 ^0;
}""")
        got=self.run_project()
        self.assertEqual(int(got[0]),0)
        expected=[4.,3.,0.,6.,1.,.625,3.2,3.8,1.]
        self.assertEqual(list(map(float,got[1:10])),expected)
        self.assertEqual(list(map(int,got[10:13])),[-1,-1,-1])
        self.assertEqual(list(map(float,got[13:])),expected)

    @unittest.skipUnless(LINUX,'Linux x64 native execution')
    def test_invalid_geometry_cannot_partially_mutate(self):
        self.make("""@0()i{
 using colors:=I(16);using depth:=D(16);using short:=D(15);
 using vertices:=D(12);using indices:=I(6);using faceColors:=I(2);
 vertices[0]=0.0;vertices[1]=0.0;vertices[2]=0.4;
 vertices[3]=4.0;vertices[4]=0.0;vertices[5]=0.4;
 vertices[6]=0.0;vertices[7]=4.0;vertices[8]=0.4;
 vertices[9]=4.0;vertices[10]=4.0;vertices[11]=0.4;
 indices[0]=0;indices[1]=1;indices[2]=2;indices[3]=1;indices[4]=3;indices[5]=2;
 faceColors[0]=17;faceColors[1]=19;
 !gfx.clear(colors,depth,4,4,7);
 indices[5]=4;!gfx.mesh(colors,depth,4,4,vertices,indices,faceColors);
 indices[5]=2;faceColors[1]=-1;!gfx.mesh(colors,depth,4,4,vertices,indices,faceColors);
 faceColors[1]=19;vertices[11]=0.0/0.0;!gfx.mesh(colors,depth,4,4,vertices,indices,faceColors);
 vertices[11]=0.4;vertices[10]=1.0/0.0;!gfx.mesh(colors,depth,4,4,vertices,indices,faceColors);
 vertices[10]=4.0;
 !gfx.clear(colors,short,4,4,99),gfx.clear(colors,depth,0,4,99);
 !gfx.triangle(colors,depth,4,4,1000001.0,0.0,0.1,4.0,0.0,0.1,0.0,4.0,0.1,7);
 !gfx.triangle(colors,depth,4,4,0.0,0.0,1.1,4.0,0.0,0.1,0.0,4.0,0.1,7);
 for j in l(colors){!colors[j],depth[j];}
 ^0;
}""")
        got=self.run_project()
        self.assertEqual(list(map(int,got[:9])),[0]+[-1]*8)
        self.assertEqual(list(map(float,got[9:])),[7.0,2.0]*16)

    @unittest.skipUnless(LINUX,'Linux x64 native execution')
    def test_randomized_oracle_offscreen_degenerate_and_nonflat_depth(self):
        rng=random.Random(20261224);width=13;height=11;bg=131
        faces=[
            ([(-999999,-999999,.92),(999999,-999999,.92),(0,999999,.92)],12),
            ([(0.0001,0.0001,.0),(0.0005,0.0001,.1),(0.0001,0.0005,.2)],13),
            ([(-200,-200,.0),(-100,-80,.0),(-200,-50,.0)],14),
            ([(-30,3,.8),(3,-8,.1),(21,19,.4)],15),
        ]
        for j in range(31):
            # Exact binary fractional coordinates, varied interpolated depth.
            vs=[(rng.randrange(-40,100)/4,rng.randrange(-40,90)/4,rng.randrange(1,10)/16) for _ in range(3)]
            faces.append((vs,1000+j))
        literal=lambda v:repr(float(v))
        code=['@0()i{','using colors:=I(143);using depth:=D(143);',
              '!gfx.clear(colors,depth,13,11,131);']
        for verts,rgb in faces:
            args=','.join(literal(v) for xyz in verts for v in xyz)
            code.append(f'!gfx.triangle(colors,depth,13,11,{args},{rgb});')
        code.append('for j in l(colors){!colors[j],depth[j];}^0;}')
        self.make('\n'.join(code))
        pixels,z,counts=oracle(width,height,faces,bg)
        reference=None
        for opt in ('0','2','3','s'):
            output=self.run_project(opt)
            self.assertEqual(list(map(int,output[:1+len(faces)])),[0]+counts)
            got=output[1+len(faces):]
            self.assertEqual(list(map(int,got[::2])),pixels)
            for a,b in zip(map(float,got[1::2]),z):
                self.assertTrue(math.isclose(a,b,rel_tol=0,abs_tol=2e-15),(a,b))
            if reference is None:reference=output
            else:self.assertEqual(reference,output)
        wire=self.d/'scene.nb';invoke('pack',self.project,'--ownership','checked','-o',wire)
        self.assertEqual(invoke('run',wire,'--ownership','checked').decode().splitlines(),reference)

    @unittest.skipUnless(LINUX,'Linux x64 native execution')
    def test_camera_near_far_clipping_with_independent_rational_oracle(self):
        width,height,focal,near,far=16,14,5,1,5
        cases=[
            [(-2,-1,2),(2,-1,2),(0,2,2)],
            [(-2,-1,0.25),(2,-1,2),(0,2,3)],          # one behind near
            [(-2,-2,-0.5),(2,-1,0.5),(0,2,2)],       # two behind near
            [(-1,-1,0.5),(1,-1,0.5),(0,1,0.5)],      # fully behind
            [(-2,-1,6.0),(2,-1,3),(0,2,4)],          # one beyond far
            [(-2,-2,6),(2,-1,7),(0,2,3)],            # two beyond far
            [(-1,-1,6),(1,-1,6),(0,1,7)],            # fully beyond
            [(-2,-2,0.25),(2,-1,3),(0,2,7)],         # both planes, pentagon
            [(-1,-1,1),(1,-1,0.25),(0,1,5)],         # exact plane vertices
            [(-2,-1,0.25),(0,2,3),(-2,2,2)],         # shared clipped edge
        ]
        all_fans=[];ranges=[]
        expected_count=[]
        for i,case in enumerate(cases):
            fans=camera_fan(case,width,height,focal,near,far)
            start=len(all_fans);all_fans.extend((face,100+i) for face in fans)
            ranges.append((start,len(all_fans)))
        self.assertTrue(any(end-start==3 for start,end in ranges),'two-plane pentagon case')
        pixels,z,counts=oracle(width,height,all_fans,7)
        for start,end in ranges:expected_count.append(sum(counts[start:end]))
        self.assertEqual(expected_count[3],0);self.assertEqual(expected_count[6],0)
        code=['@0()i{','using colors:=I(224);using depth:=D(224);',
              'using camera:=D(9);using indices:=I(3);using faceColors:=I(1);',
              'indices[0]=0;indices[1]=1;indices[2]=2;','!gfx.clear(colors,depth,16,14,7);']
        for i,case in enumerate(cases):
            code += [f'camera[{j}]={float(v)!r};' for j,v in enumerate(v for xyz in case for v in xyz)]
            code.append(f'faceColors[0]={100+i};!gfx.mesh_camera(colors,depth,16,14,camera,indices,faceColors,5.0,1.0,5.0);')
        code.append('for j in l(colors){!colors[j],depth[j];}^0;}')
        self.make('\n'.join(code))
        reference=None
        for opt in ('0','2','3','s'):
            got=self.run_project(opt);n=len(cases)+1
            self.assertEqual(list(map(int,got[:n])),[0]+expected_count)
            self.assertEqual(list(map(int,got[n::2])),pixels)
            for a,b in zip(map(float,got[n+1::2]),z):
                self.assertTrue(math.isclose(a,b,rel_tol=0,abs_tol=3e-15),(a,b))
            if reference is None:reference=got
            else:self.assertEqual(got,reference)
        wire=self.d/'clip.nb';invoke('pack',self.project,'--ownership','checked','-o',wire)
        self.assertEqual(invoke('run',wire,'--ownership','checked').decode().splitlines(),reference)

    @unittest.skipUnless(LINUX,'Linux x64 native execution')
    def test_camera_preflight_atomic_on_late_invalid_face(self):
        self.make("""@0()i{
 using colors:=I(16);using depth:=D(16);using camera:=D(12);
 using indices:=I(6);using faces:=I(2);
 camera[0]=-1.0;camera[1]=-1.0;camera[2]=2.0;
 camera[3]=1.0;camera[4]=-1.0;camera[5]=2.0;
 camera[6]=0.0;camera[7]=1.0;camera[8]=2.0;
 camera[9]=1000000000.0;camera[10]=0.0;camera[11]=2.0;
 indices[0]=0;indices[1]=1;indices[2]=2;indices[3]=1;indices[4]=3;indices[5]=2;
 faces[0]=17;faces[1]=19;
 !gfx.clear(colors,depth,4,4,7);
 !gfx.mesh_camera(colors,depth,4,4,camera,indices,faces,4.0,1.0,5.0);
 camera[9]=1.0/0.0;!gfx.mesh_camera(colors,depth,4,4,camera,indices,faces,4.0,1.0,5.0);
 camera[9]=0.0;indices[5]=4;!gfx.mesh_camera(colors,depth,4,4,camera,indices,faces,4.0,1.0,5.0);
 indices[5]=2;faces[1]=16777216;!gfx.mesh_camera(colors,depth,4,4,camera,indices,faces,4.0,1.0,5.0);
 faces[1]=19;!gfx.mesh_camera(colors,depth,4,4,camera,indices,faces,4.0,5.0,1.0);
 for j in l(colors){!colors[j],depth[j];}
 ^0;
}""")
        got=self.run_project()
        self.assertEqual(list(map(int,got[:6])),[0]+[-1]*5)
        self.assertEqual(list(map(float,got[6:])),[7.0,2.0]*16)

    def test_no_per_triangle_allocations_in_raster_or_clipper(self):
        import niral as nr
        fs=nr.load(ROOT/'packages/gfx/raster.nr',ownership='checked')[0]
        counts={f.id:sum(x.op=='array_new' for x in nr.walk(f.body)) for f in fs}
        self.assertEqual(counts[5],2)
        self.assertEqual(sum(counts.values()),2)
        for f in fs:
            if f.id==5:
                for block in nr.walk(f.body):
                    if block.op=='while':
                        self.assertFalse(any(x.op=='array_new' for x in nr.walk(block)))

if __name__=='__main__':unittest.main()
