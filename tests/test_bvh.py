"""Independent geometry/flat-layout oracle for the native BVH package."""
import json
from fractions import Fraction
import math
from pathlib import Path
import platform
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
CLI=ROOT/"cicada.py"
HOST=sys.platform.startswith("linux") and platform.machine().lower() in ("x86_64","amd64")
PKG=ROOT/"packages/bvh"
OWN=("--ownership","checked")
USES=":names\n:use bvh;\n"
def flat(x):return [a for v in x for a in v]
def fmt(v):return repr(float(v))
def init(name,vals,typ="D"):
    fn=fmt if typ=="D" else str
    return f"using {name}:={typ}({len(vals)});"+ "".join(f"{name}[{i}]={fn(x)};" for i,x in enumerate(vals))
def sub(a,b):return tuple(x-y for x,y in zip(a,b))
def dot(a,b):return sum(x*y for x,y in zip(a,b))
def cross(a,b):return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
def brute(vertices,ix,ray):
    """Independent plane intersection then Gram-matrix barycentrics (not Möller-Trumbore)."""
    o,d,tmin,tmax=ray;o=tuple(map(Fraction,o));d=tuple(map(Fraction,d));tmin,tmax=map(Fraction,(tmin,tmax));best=tmax;who=-1;bu=bv=Fraction(0)
    for j,(ia,ib,ic) in enumerate(ix):
        a,b,c=tuple(map(Fraction,vertices[ia])),tuple(map(Fraction,vertices[ib])),tuple(map(Fraction,vertices[ic]))
        e,f=sub(b,a),sub(c,a);n=cross(e,f);den=dot(n,d)
        if den==0:continue
        t=dot(n,sub(a,o))/den
        if t<tmin or t>best:continue
        p=tuple(o[k]+t*d[k]-a[k] for k in range(3))
        ee,ff,ef=dot(e,e),dot(f,f),dot(e,f);pe,pf=dot(p,e),dot(p,f)
        det=ee*ff-ef*ef
        if det==0:continue
        u=(pe*ff-pf*ef)/det;v=(pf*ee-pe*ef)/det
        if min(u,v)<0 or u+v>1:continue
        if t<best or (t==best and (who<0 or j<who)):best=t;who=j;bu=u;bv=v
    return who,float(best),float(bu),float(bv)

def parse_flat(data,vertices,ix,colors):
    """Independent recursive preorder audit: exact bounds, sorted IDs, partition."""
    n,m=map(int,data[:2]);assert m==len(ix) and len(data)==2+9*n+13*m
    if m==0:assert n==0;return
    ids=[];base=2+9*n;next_prim=0
    def visit(index):
        nonlocal next_prim
        j=2+9*index;lows=data[j:j+3];highs=data[j+3:j+6]
        escape,first,count=map(int,data[j+6:j+9])
        assert 0<=index<n and index<escape<=n
        if count:
            assert escape==index+1 and 1<=count<=4 and first==next_prim
            pts=[]
            for k in range(first,first+count):
                tri=data[base+13*k:base+13*(k+1)];orig=int(tri[12])
                assert 0<=orig<m and orig not in ids
                expect=flat([vertices[a] for a in ix[orig]])
                assert tri[:9]==expect and tri[9:12]==list(colors[orig])
                ids.append(orig);pts.extend(vertices[a] for a in ix[orig])
            next_prim+=count;end=index+1
        else:
            assert first==0
            left_end,a=visit(index+1);end,b=visit(left_end);pts=a+b
        assert end==escape and lows==list(map(min,zip(*pts))) and highs==list(map(max,zip(*pts)))
        return end,pts
    assert visit(0)[0]==n and next_prim==m and sorted(ids)==list(range(m))

@unittest.skipUnless(HOST,"native x86-64 Linux BVH runtime")
class BVH(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.d=Path(t.name)
        shutil.copytree(PKG,self.d/"bvh")
        self.src=self.d/"app.cicada";self.project=self.d/"app.nproj"
        self.project.write_text(json.dumps({"format":1,"modules":{"app":{"id":0,"file":"app.cicada"}},
            "packages":{"bvh":{"path":"bvh/bvh.npkg","version":"0.1.0"}}}))
    def cli(self,*args,ok=True):
        q=subprocess.run([sys.executable,str(CLI),*map(str,args)],capture_output=True,timeout=90)
        if ok:self.assertEqual(q.returncode,0,q.stderr.decode())
        else:self.assertNotEqual(q.returncode,0)
        return q.stdout
    def program(self,body):
        self.src.write_text(USES+"@0()i{\n"+body+"\n^0;}\n");self.cli("lock",self.project,*OWN)
    def outputs(self,levels=("0","3"),c=True,packed=True):
        exe=self.d/"app";pack=self.d/"app.nb";self.cli("pack",self.project,*OWN,"-o",pack)
        got=[]
        for level in levels:
            self.cli("build",self.project,*OWN,"-O"+level,"-o",exe);raw=exe.read_bytes()
            lines=subprocess.check_output([exe],timeout=45).decode().splitlines();got.append(lines)
            if packed:
                self.cli("build",pack,*OWN,"-O"+level,"-o",exe)
                self.assertEqual(exe.read_bytes(),raw)
                self.assertEqual(subprocess.check_output([exe],timeout=45).decode().splitlines(),lines)
        if c and shutil.which("cc"):
            self.cli("build",self.project,*OWN,"--backend","c","-O3","-o",exe)
            got.append(subprocess.check_output([exe],timeout=45).decode().splitlines())
        return got
    def test_committed_demo_lock(self):
        p=ROOT/"packages/bvh-demo.nproj";lock=p.with_suffix(".nlock").read_bytes()
        self.cli("check",p,*OWN)
        self.assertEqual(self.cli("run",p,*OWN).decode().splitlines(),["true","true","0","2","0.25","0.25","1","1","0"])
        self.assertEqual(p.with_suffix(".nlock").read_bytes(),lock)
    def test_balanced_flat_topology_and_random_ray_oracle(self):
        rng=random.Random(12723)
        p=[tuple(rng.randrange(-12,13)/4 for _ in range(3)) for _ in range(90)]
        ix=[tuple(rng.sample(range(len(p)),3)) for _ in range(68)]
        ix.extend([(0,0,0),ix[0],(ix[0][0],ix[0][2],ix[0][1])])
        colors=[tuple(rng.randrange(5)/4 for _ in range(3)) for _ in ix]
        # Random rays plus rays through known triangle centroids; include
        # non-axis-aligned, zero components, missed and clipped intervals.
        rays=[(tuple(rng.randrange(-20,21)/4 for _ in range(3)),tuple(rng.randrange(-8,9)/4 for _ in range(3)),.125,20.) for _ in range(100)]
        rays=[r for r in rays if any(r[1])]
        for tri in ix[:60]:
            # Dyadic offset target within triangle plane; avoids shared edges.
            a,b,c=(p[i] for i in tri);target=tuple(a[i]*.5+b[i]*.25+c[i]*.25 for i in range(3))
            d=(.5,-.25,1.);o=tuple(target[i]-3*d[i] for i in range(3))
            rays.append((o,d,.01,12.))
        body=init("p",flat(p))+init("ix",flat(ix),"I")+init("colors",flat(colors))
        body+="using tree:=bvh.build(p,ix,colors);using same:=bvh.build(p,ix,colors);equal:=all j in l(tree):tree[j]==same[j];!bvh.valid(tree),l(tree),equal;for j in l(tree){!tree[j];}"
        for o,d,a,b in rays:
            args=",".join(map(fmt,(*o,*d,a,b)))
            body+="{using r:=bvh.trace(tree,"+args+");!r[0],r[1],r[2],r[3],r[4],r[5],r[6],r[7];}"
        self.program(body)
        result=self.outputs(levels=("0","1","2","3","s"))
        self.assertTrue(all(out==result[0] for out in result))
        out=result[0];self.assertEqual(out[0],"true");n=int(out[1]);self.assertEqual(out[2],"true")
        data=list(map(float,out[3:3+n]));parse_flat(data,p,ix,colors)
        rdata=out[3+n:];self.assertEqual(len(rdata),8*len(rays))
        base=2+9*int(data[0]);tested=0
        for j,ray in enumerate(rays):
            valid,got,t,u,v,nodes,tests,slot=rdata[8*j:8*j+8]
            self.assertEqual(valid,"true");who,tt,uu,vv=brute(p,ix,ray)
            # Exactly coincident opposite-winding triangles can compute
            # near-identical t with different operation order. Require the
            # same intersection and a valid matching original in that case.
            gid=int(got);self.assertTrue(math.isclose(float(t),tt,abs_tol=2e-12,rel_tol=2e-12),(ray,got,who,t,tt))
            if gid!=who:
                self.assertIn(gid,(0,len(ix)-2,len(ix)-1));self.assertIn(who,(0,len(ix)-2,len(ix)-1))
                self.assertTrue(math.isclose(float(u)+float(v),uu+vv,abs_tol=2e-12))
            else:
                self.assertAlmostEqual(float(u),uu,places=11);self.assertAlmostEqual(float(v),vv,places=11)
            self.assertLessEqual(int(nodes),int(data[0]));self.assertLessEqual(int(tests),len(ix));tested+=int(tests)
            if gid>=0:self.assertEqual(int(data[base+13*int(slot)+12]),gid)
            else:self.assertEqual(int(slot),-1)
        self.assertLess(tested,len(ix)*len(rays)//2)
    def test_large_mesh_pruning_and_degenerate_centroids(self):
        side=64;n=side*side
        self.program("""using p:=D(9*4096);using ix:I=map j in 3*4096:j;using c:D=map j in 3*4096:0.5;
 for j in 4096{
  x:=d(2*(j%64));y:=d(2*(j/64));z:=1.0+d(j%11)/8.0;k:=9*j;
  p[k]=x;p[k+1]=y;p[k+2]=z;p[k+3]=x+0.75;p[k+4]=y;p[k+5]=z;
  p[k+6]=x;p[k+7]=y+0.75;p[k+8]=z;
 }
 using tree:=bvh.build(p,ix,c);!bvh.valid(tree),tree[0],tree[1];
 total:=0;nodes:=0;
 for r in 256{
  j:=(r*73+19)%4096;x:=d(2*(j%64))+0.125;y:=d(2*(j/64))+0.125;
  using h:=bvh.trace(tree,x,y,-2.0,0.0,0.0,1.0,0.0,20.0);
  !h[0],h[1],h[2],h[3],h[4];total+=h[6];nodes+=h[5];
 }
 !total,nodes;
 using miss:=bvh.trace(tree,-10.0,-10.0,-2.0,0.0,0.0,1.0,0.0,20.0);
 !miss[0],miss[1],miss[5],miss[6];
 # 17 identical centroid triangles must still balance and choose original ID 0.
 using q:=D(9);q[3]=1.0;q[7]=1.0;
 using i2:I=map j in 51:j%3;using c2:D=map j in 51:1.0;
 using same:=bvh.build(q,i2,c2);using h:=bvh.trace(same,0.25,0.25,-1.0,0.0,0.0,1.0,0.0,1.0);
 !bvh.valid(same),same[0],h[1],h[2],h[6];
""")
        r=self.outputs(levels=("0","3"),c=True,packed=True)
        self.assertTrue(all(x==r[0] for x in r))
        out=r[0];self.assertEqual(out[:3],["true","2047","4096"])
        for k in range(256):
            j=(k*73+19)%n;valid,g,t,u,v=out[3+5*k:8+5*k]
            self.assertEqual((valid,int(g)),("true",j));self.assertEqual(float(t),3+j%11/8)
            self.assertAlmostEqual(float(u),1/6);self.assertAlmostEqual(float(v),1/6)
        tests,nodes=map(int,out[1283:1285]);self.assertLessEqual(tests,4*256);self.assertLess(nodes,32*256)
        self.assertEqual(out[1285:],["true","-1","1","0","true","9","0","1","17"])
        print(f"BVH: {tests:,} primitive tests vs {n*256:,} brute force, {nodes:,} visited nodes")
    def test_invalid_inputs_topology_and_trace_guards(self):
        self.program("""
 using p:=D(9);p[3]=1.0;p[7]=1.0;using ix:I=map j in 3:j;using colors:D=map j in 3:0.5;
 using pbad:=D(8);using bad:=bvh.build(pbad,ix,colors);!l(bad)==0;
 p[0]=s(-1.0);using bad2:=bvh.build(p,ix,colors);!l(bad2)==0;p[0]=0.0;
 ix[2]=3;using bad3:=bvh.build(p,ix,colors);!l(bad3)==0;ix[2]=2;
 colors[2]=2.0;using bad4:=bvh.build(p,ix,colors);!l(bad4)==0;colors[2]=0.5;
 using empty_p:=D(0);using empty_i:=I(0);using empty_c:=D(0);using empty:=bvh.build(empty_p,empty_i,empty_c);!l(empty)==2,bvh.valid(empty);
 using e:=bvh.trace(empty,0.0,0.0,0.0,1.0,0.0,0.0,0.0,100.0);!e[0],e[1]==-1,e[6]==0;
 using tree:=bvh.build(p,ix,colors);!bvh.valid(tree);
 tree[8]=0.0;!(!bvh.valid(tree));using h:=bvh.trace(tree,0.25,0.25,-1.0,0.0,0.0,1.0,0.0,10.0);!(!h[0]);tree[8]=1.0;
 tree[10]=5.0;!(!bvh.valid(tree));tree[10]=1.0;
 tree[23]=2.0;!(!bvh.valid(tree));tree[23]=0.0;
 tree[2]=0.9;!(!bvh.valid(tree));tree[2]=0.0;
 tree[1]=1.5;!(!bvh.valid(tree));tree[1]=1.0;
 using r0:=bvh.trace(tree,0.25,0.25,-1.0,0.0,0.0,0.0,0.0,10.0);
 using r1:=bvh.trace(tree,0.25,0.25,-1.0,0.0,0.0,1.0,5.0,1.0);
 using r2:=bvh.trace(tree,s(-1.0),0.25,-1.0,0.0,0.0,1.0,0.0,10.0);
 !(!r0[0]),(!r1[0]),(!r2[0]);
 using tmin:=bvh.trace(tree,0.25,0.25,-1.0,0.0,0.0,1.0,1.01,10.0);!tmin[0],tmin[1]==-1;
 using edge:=bvh.trace(tree,0.0,0.0,-1.0,0.0,0.0,1.0,1.0,1.0);!edge[0],edge[1]==0,edge[2]==1.0;
""")
        for out in self.outputs():self.assertTrue(all(x=="true" for x in out),out)
