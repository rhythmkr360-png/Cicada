:names
:use vec3;
:use mat4;
# Position arrays are xyz triples; index arrays are triangle triplets.
@1:positions_valid(p:D)b=l(p)%3==0
@2:valid(p:D,indices:I)b{
 ?!positions_valid(p)||l(indices)%3!=0{^F;}n:=l(p)/3;
 for v of indices{?v<0||v>=n{^F;}}^T;
}
# Shape and matrix checks precede all writes. No per-vertex allocations.
@3:transform_into(m:D,p:D,out:D)i{
 ?!mat4.affine(m)||!positions_valid(p)||l(out)!=l(p){^-1;}
 a:=m[0];b:=m[1];c:=m[2];d0:=m[3];e:=m[4];g:=m[5];h:=m[6];i0:=m[7];j0:=m[8];k0:=m[9];q:=m[10];r0:=m[11];
 n:=l(p)/3;
 for v in n{
  k:=v*3;x:=p[k];y:=p[k+1];z:=p[k+2];
  out[k]=a*x+b*y+c*z+d0;out[k+1]=e*x+g*y+h*z+i0;out[k+2]=j0*x+k0*y+q*z+r0;
 }^n;
}
@4:transform(m:D,p:D)D{
 ?!mat4.affine(m)||!positions_valid(p){^D(0);}
 out:=D(l(p));transform_into(m,p,out);^out;
}
# Project every vertex into caller-owned ndc and validity buffers. Invalid
# vertices get +0 xyz and false mask. Return count, or -1 on bad shape.
@5:project_into(m:D,p:D,out:D,ok:B)i{
 ?!mat4.finite(m)||!positions_valid(p)||l(out)!=l(p)||l(ok)!=l(p)/3{^-1;}
 a:=m[0];b:=m[1];c:=m[2];d0:=m[3];e:=m[4];g:=m[5];h:=m[6];i0:=m[7];j0:=m[8];k0:=m[9];q:=m[10];r0:=m[11];s0:=m[12];t:=m[13];u:=m[14];v0:=m[15];
 n:=l(p)/3;count:=0;
 for v in n{
  k:=v*3;x:=p[k];y:=p[k+1];z:=p[k+2];w:=s0*x+t*y+u*z+v0;
  px,py,pz:=0.0;good:=F;
  ?w>0.0&&w-w==0.0{
   px=(a*x+b*y+c*z+d0)/w;py=(e*x+g*y+h*z+i0)/w;pz=(j0*x+k0*y+q*z+r0)/w;
   good=vec3.finite3(px,py,pz);
  }
  ?!good{px=0.0;py=0.0;pz=0.0;}
  out[k]=px;out[k+1]=py;out[k+2]=pz;ok[v]=good;count+=i(good);
 }^count;
}
# Status, min xyz, max xyz. Empty/nonfinite/invalid input -> false + zeros.
@6:bounds(p:D)r(bdddddd){
 ?!positions_valid(p)||l(p)==0{^r(bdddddd)(F,0.0,0.0,0.0,0.0,0.0,0.0);}
 lx:=p[0];ly:=p[1];lz:=p[2];hx:=lx;hy:=ly;hz:=lz;
 for v in l(p)/3{
  k:=3*v;x:=p[k];y:=p[k+1];z:=p[k+2];
  ?!vec3.finite3(x,y,z){^r(bdddddd)(F,0.0,0.0,0.0,0.0,0.0,0.0);}
  ?x<lx{lx=x;}?y<ly{ly=y;}?z<lz{lz=z;}
  ?x>hx{hx=x;}?y>hy{hy=y;}?z>hz{hz=z;}
 }^r(bdddddd)(T,lx,ly,lz,hx,hy,hz);
}
# Unit face normals in winding order, one xyz per triangle. Degenerate or
# nonfinite edge differences produce zero; invalid indices -> empty array.
@7:face_normals(p:D,indices:I)D{
 ?!valid(p,indices){^D(0);}
 out:=D(l(indices));
 for j in l(indices)/3{
  k:=j*3;a:=3*indices[k];b:=3*indices[k+1];c:=3*indices[k+2];
  x:=p[a];y:=p[a+1];z:=p[a+2];
  ux:=p[b]-x;uy:=p[b+1]-y;uz:=p[b+2]-z;
  vx:=p[c]-x;vy:=p[c+1]-y;vz:=p[c+2]-z;
  ?vec3.finite3(ux,uy,uz)&&vec3.finite3(vx,vy,vz){
   mu:=vec3.max_abs(ux,uy,uz);mv:=vec3.max_abs(vx,vy,vz);
   ?mu>0.0&&mv>0.0{
    ux/=mu;uy/=mu;uz/=mu;vx/=mv;vy/=mv;vz/=mv;
    nx:=uy*vz-uz*vy;ny:=uz*vx-ux*vz;nz:=ux*vy-uy*vx;
    mn:=vec3.max_abs(nx,ny,nz);
    ?mn>0.0{
     nx/=mn;ny/=mn;nz/=mn;len:=s(nx*nx+ny*ny+nz*nz);
     out[k]=nx/len;out[k+1]=ny/len;out[k+2]=nz/len;
    }
   }
  }
 }^out;
}
# Centered box, vertex j encodes x/y/z sign bits 0/1/2. Zero half
# extents are valid degenerate geometry; negative/nonfinite return empty.
@8:box_vertices(hx:d,hy:d,hz:d)D{
 ?!vec3.finite3(hx,hy,hz)||hx<0.0||hy<0.0||hz<0.0{^D(0);}
 p:=D(24);
 for j in 8{k:=j*3;p[k]=(d(j%2)*2.0-1.0)*hx;p[k+1]=(d(j/2%2)*2.0-1.0)*hy;p[k+2]=(d(j/4)*2.0-1.0)*hz;}^p;
}
# Twelve outward-wound triangles, two per face, in -Z,+Z,-X,+X,-Y,+Y order.
@9:box_indices()I{
 idx:=I(36);
 idx[0]=0;idx[1]=2;idx[2]=1;idx[3]=1;idx[4]=2;idx[5]=3;
 idx[6]=4;idx[7]=5;idx[8]=6;idx[9]=5;idx[10]=7;idx[11]=6;
 idx[12]=0;idx[13]=4;idx[14]=2;idx[15]=4;idx[16]=6;idx[17]=2;
 idx[18]=1;idx[19]=3;idx[20]=5;idx[21]=5;idx[22]=3;idx[23]=7;
 idx[24]=0;idx[25]=1;idx[26]=4;idx[27]=1;idx[28]=5;idx[29]=4;
 idx[30]=2;idx[31]=6;idx[32]=3;idx[33]=3;idx[34]=6;idx[35]=7;^idx;
}
&101{
 using p:D=map j in 9:d(j%3);p[0]=0.0;p[1]=0.0;p[2]=0.0;p[3]=1.0;p[4]=0.0;p[5]=0.0;p[6]=0.0;p[7]=1.0;p[8]=0.0;
 using indices:I=map j in 3:j;using normal:=face_normals(p,indices);
 using t:=mat4.translation(2.0,3.0,4.0);using world:=transform(t,p);
 using box:=bounds(world);
 ^valid(p,indices)&&normal[0]==0.0&&normal[1]==0.0&&normal[2]==1.0&&box[0]&&box[1]==2.0&&box[2]==3.0&&box[3]==4.0&&box[4]==3.0&&box[5]==4.0&&box[6]==4.0;
}
&102{
 using p:=D(3);p[2]=2.0;using m:=mat4.perspective(1.0,1.0,1.0,2.0);
 using out:=D(3);using mask:=B(1);count:=project_into(m,p,out,mask);
 ^count==1&&mask[0]&&out[0]==0.0&&out[1]==0.0&&out[2]==1.0;
}
&103{
 using p:=box_vertices(1.0,2.0,3.0);using ix:=box_indices();using n:=face_normals(p,ix);
 using bad:=box_vertices(-1.0,1.0,1.0);using box:=bounds(p);
 ^valid(p,ix)&&l(p)==24&&l(ix)==36&&l(bad)==0&&box[0]&&box[1]==-1.0&&box[2]==-2.0&&box[3]==-3.0&&box[4]==1.0&&box[5]==2.0&&box[6]==3.0&&n[2]==-1.0&&n[8]==1.0&&n[12]==-1.0&&n[18]==1.0&&n[25]==-1.0&&n[31]==1.0;
}
