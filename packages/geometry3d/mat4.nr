:names
:use vec3;
# 16 doubles, row-major, multiplying a column vector. +Z forward, +Y up.
@1:identity()D{
 m:=D(16);m[0]=1.0;m[5]=1.0;m[10]=1.0;m[15]=1.0;^m;
}
@2:finite(m:D)b{
 ?l(m)!=16{^F;}for j in 16{?m[j]-m[j]!=0.0{^F;}}^T;
}
@3:affine(m:D)b=finite(m)&&m[12]==0.0&&m[13]==0.0&&m[14]==0.0&&m[15]==1.0
@4:translation(x:d,y:d,z:d)D{
 ?!vec3.finite3(x,y,z){^D(0);}
 m:=identity();m[3]=x;m[7]=y;m[11]=z;^m;
}
@5:scale(x:d,y:d,z:d)D{
 ?!vec3.finite3(x,y,z){^D(0);}
 m:=identity();m[0]=x;m[5]=y;m[10]=z;^m;
}
# Supply cos(theta), sin(theta) as binary64; no hidden trigonometry provider.
@6:rotation_x(c:d,t:d)D{
 ?!vec3.finite3(c,t,0.0){^D(0);}
 m:=identity();m[5]=c;m[6]=-t;m[9]=t;m[10]=c;^m;
}
@7:rotation_y(c:d,t:d)D{
 ?!vec3.finite3(c,t,0.0){^D(0);}
 m:=identity();m[0]=c;m[2]=t;m[8]=-t;m[10]=c;^m;
}
@8:rotation_z(c:d,t:d)D{
 ?!vec3.finite3(c,t,0.0){^D(0);}
 m:=identity();m[0]=c;m[1]=-t;m[4]=t;m[5]=c;^m;
}
# Returns a*b, applying b first. Bad dimensions return an empty owner.
@9:mul(a:D,b:D)D{
 ?l(a)!=16||l(b)!=16{^D(0);}
 out:=D(16);
 for r in 4{
  k:=4*r;
  ax:=a[k];ay:=a[k+1];az:=a[k+2];aw:=a[k+3];
  for c in 4{out[k+c]=ax*b[c]+ay*b[c+4]+az*b[c+8]+aw*b[c+12];}
 }^out;
}
@10:transpose(a:D)D{
 ?l(a)!=16{^D(0);}
 out:=D(16);for r in 4{for c in 4{out[4*r+c]=a[4*c+r];}}^out;
}
# Shape status followed by homogeneous xyzw. w=1 point / w=0 direction.
@11:apply(m:D,v:r(ddd),w:d)r(bdddd){
 ?l(m)!=16{^r(bdddd)(F,0.0,0.0,0.0,0.0);}x:=v[0];y:=v[1];z:=v[2];
 ^r(bdddd)(T,m[0]*x+m[1]*y+m[2]*z+m[3]*w,m[4]*x+m[5]*y+m[6]*z+m[7]*w,m[8]*x+m[9]*y+m[10]*z+m[11]*w,m[12]*x+m[13]*y+m[14]*z+m[15]*w);
}
# Project a point. Positive finite clip w and finite NDC values give status
# true, even when outside a frustum. Invalid projection is status false.
@12:project(m:D,v:r(ddd))r(bddd){
 using h:=apply(m,v,1.0);
 w:=h[4];
 ?!h[0]||!(w>0.0)||w-w!=0.0{^r(bddd)(F,0.0,0.0,0.0);}
 x:=h[1]/w;y:=h[2]/w;z:=h[3]/w;
 ?!vec3.finite3(x,y,z){^r(bddd)(F,0.0,0.0,0.0);}
 ^r(bddd)(T,x,y,z);
}
# Perspective, right-handed xyz and +Z forward. Near→0, far→1.
# focal_x/y = positive focal scales (e.g. cot(fovY/2)/aspect, cot(fovY/2)).
@13:perspective(fx:d,fy:d,near:d,far:d)D{
 ?!vec3.finite3(fx,fy,near)||far-far!=0.0||!(fx>0.0)||!(fy>0.0)||!(near>0.0)||!(far>near){^D(0);}
 k:=far/(far-near);t:=-near*k;
 ?!vec3.finite3(k,t,0.0){^D(0);}
 m:=D(16);m[0]=fx;m[5]=fy;m[10]=k;m[11]=t;m[14]=1.0;^m;
}
# Orthographic view volume: x/y in [-1,1], z in [0,1].
@14:orthographic(left:d,right:d,bottom:d,top:d,near:d,far:d)D{
 ?!vec3.finite3(left,right,bottom)||!vec3.finite3(top,near,far)||!(right>left)||!(top>bottom)||!(far>near){^D(0);}
 dx:=right-left;dy:=top-bottom;dz:=far-near;
 ?!vec3.finite3(dx,dy,dz){^D(0);}
 sx:=2.0/dx;sy:=2.0/dy;sz:=1.0/dz;
 tx:=-left/dx-right/dx;ty:=-bottom/dy-top/dy;tz:=-near/dz;
 ?!vec3.finite3(sx,sy,sz)||!vec3.finite3(tx,ty,tz)||!(sx>0.0)||!(sy>0.0)||!(sz>0.0){^D(0);}
 m:=identity();m[0]=sx;m[5]=sy;m[10]=sz;m[3]=tx;m[7]=ty;m[11]=tz;^m;
}
# World->camera. Empty on nonfinite, coincident, or degenerate up/forward.
@15:look_at(eye:r(ddd),target:r(ddd),up:r(ddd))D{
 ?!vec3.finite3(eye[0],eye[1],eye[2])||!vec3.finite3(target[0],target[1],target[2]){^D(0);}
 using forward:=vec3.unit_xyz(target[0]-eye[0],target[1]-eye[1],target[2]-eye[2]);
 using up_unit:=vec3.unit(up);
 ?!forward[0]||!up_unit[0]{^D(0);}
 fx:=forward[1];fy:=forward[2];fz:=forward[3];
 ux:=up_unit[1];uy:=up_unit[2];uz:=up_unit[3];
 using right:=vec3.unit_xyz(uy*fz-uz*fy,uz*fx-ux*fz,ux*fy-uy*fx);
 ?!right[0]{^D(0);}
 rx:=right[1];ry:=right[2];rz:=right[3];
 ax:=fy*rz-fz*ry;ay:=fz*rx-fx*rz;az:=fx*ry-fy*rx;
 ex:=eye[0];ey:=eye[1];ez:=eye[2];
 tx:=-(rx*ex+ry*ey+rz*ez);ty:=-(ax*ex+ay*ey+az*ez);tz:=-(fx*ex+fy*ey+fz*ez);
 ?!vec3.finite3(tx,ty,tz){^D(0);}
 m:=identity();m[0]=rx;m[1]=ry;m[2]=rz;m[3]=tx;m[4]=ax;m[5]=ay;m[6]=az;m[7]=ty;m[8]=fx;m[9]=fy;m[10]=fz;m[11]=tz;^m;
}
&101{
 using t:=translation(2.0,3.0,4.0);using r:=rotation_z(0.0,1.0);using m:=mul(t,r);
 using v:=r(ddd)(1.0,0.0,0.0);using p:=apply(m,v,1.0);using d:=apply(m,v,0.0);
 ^affine(m)&&p[0]&&p[1]==2.0&&p[2]==4.0&&p[3]==4.0&&p[4]==1.0&&d[1]==0.0&&d[2]==1.0&&d[3]==0.0;
}
&102{
 using p:=perspective(1.0,1.0,1.0,2.0);using q:=r(ddd)(1.0,0.0,2.0);
 using h:=project(p,q);using v:=r(ddd)(0.0,0.0,1.0);using near:=project(p,v);
 using n:=r(ddd)(0.0,0.0,-1.0);using bad:=project(p,n);
 using invalid:=perspective(1.0,1.0,2.0,1.0);
 ^h[0]&&h[1]==0.5&&h[3]==1.0&&near[0]&&near[3]==0.0&&!bad[0]&&l(invalid)==0;
}
&103{
 using eye:=r(ddd)(0.0,0.0,-3.0);using target:=r(ddd)(0.0,0.0,0.0);using up:=r(ddd)(0.0,1.0,0.0);
 using view:=look_at(eye,target,up);using p:=apply(view,target,1.0);
 ^affine(view)&&p[0]&&p[1]==0.0&&p[2]==0.0&&p[3]==3.0;
}
