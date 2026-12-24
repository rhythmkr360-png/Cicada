#!/usr/bin/env python3
"""Count raster candidate boxes on original fixed-point mesh inputs."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import runpy
import struct

HERE=Path(__file__).resolve().parent
REAL=runpy.run_path(str(HERE/'bench_real.py'))


def histogram(data):
    _,w,h,nv,nt,nc=struct.unpack_from('<6q',data)
    vertices=list(struct.iter_unpack('<3q',data[48:48+24*nv]))
    offset=48+24*nv
    faces=list(struct.iter_unpack('<4q',data[offset:offset+32*nt]))
    cameras=list(struct.iter_unpack('<2q',data[offset+32*nt:]))
    assert len(faces)==nt and len(cameras)==nc

    def div(a,b):
        return a//b if a>=0 else -((-a)//b)

    def edge(a,b,p):
        return (b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])

    def inside(a,b,p):
        e=edge(a,b,p)
        return e>0 or e==0 and (b[1]<a[1] or b[1]==a[1] and b[0]>a[0])

    kinds=Counter()
    widths=defaultdict(Counter)
    for co,si in cameras:
        points=[]
        for x,y,z in vertices:
            rz=div(x*si+z*co,256)
            points.append((w*8+div(x*co-z*si,256), h*8+div(rz*3,5)-y))
        for i,j,k,_ in faces:
            a,b,c=points[i],points[j],points[k]
            kinds['triangles']+=1
            area=edge(a,b,c)
            if not area:
                kinds['degenerate']+=1
                continue
            if area<0:b,c=c,b
            x0=max(0,div(min(a[0],b[0],c[0])+7,16))
            x1=min(w-1,div(max(a[0],b[0],c[0])-8,16))
            y0=max(0,div(min(a[1],b[1],c[1])+7,16))
            y1=min(h-1,div(max(a[1],b[1],c[1])-8,16))
            if x0>x1 or y0>y1:
                kinds['empty']+=1
                continue
            cols,rows=x1-x0+1,y1-y0+1
            bucket=min(32,1<<(cols.bit_length()-1))
            widths[bucket]['triangles']+=1
            widths[bucket]['candidate_pixels']+=cols*rows
            widths[bucket]['rows']+=rows
            if cols==1 and rows==1:
                kinds['single']+=1
                p=(16*x0+8,16*y0+8)
                covered=inside(a,b,p) and inside(b,c,p) and inside(c,a,p)
                kinds['single_covered' if covered else 'single_uncovered']+=1
            else:
                kinds['multi']+=1
    assert kinds['triangles']==nt*nc==sum(kinds[k] for k in ('degenerate','empty','single','multi'))
    assert kinds['single']==kinds['single_covered']+kinds['single_uncovered']
    return {'mesh_sha256':hashlib.sha256(data).hexdigest(),'kinds':dict(kinds),
            'width_buckets':{str(n):dict(v) for n,v in sorted(widths.items())}}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('inputs',type=Path)
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    helmet,*_=REAL['helmet'](*(args.inputs/x for x in ('FlightHelmet.gltf','FlightHelmet.bin')))
    terrain=REAL['TERRAIN']['terrain'](960,600,128,20261221)
    results={k:histogram(v) for k,v in {'helmet':helmet,'terrain':terrain}.items()}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(results,indent=2)+'\n')
    print(json.dumps(results,indent=2))


if __name__=='__main__':main()
