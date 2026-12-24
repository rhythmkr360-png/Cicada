:names
# Borrow flat r(ddd) vectors. All vector results are fresh owners.
@1:finite3(x:d,y:d,z:d)b=x-x==0.0&&y-y==0.0&&z-z==0.0
@2:max_abs(x:d,y:d,z:d)d{
 ?x<0.0{x=-x;}?y<0.0{y=-y;}?z<0.0{z=-z;}
 ?y>x{x=y;}?z>x{x=z;}^x;
}
@3:add(a:r(ddd),b:r(ddd))r(ddd)=r(ddd)(a[0]+b[0],a[1]+b[1],a[2]+b[2])
@4:sub(a:r(ddd),b:r(ddd))r(ddd)=r(ddd)(a[0]-b[0],a[1]-b[1],a[2]-b[2])
@5:scale(a:r(ddd),k:d)r(ddd)=r(ddd)(a[0]*k,a[1]*k,a[2]*k)
@6:dot(a:r(ddd),b:r(ddd))d=a[0]*b[0]+a[1]*b[1]+a[2]*b[2]
@7:cross(a:r(ddd),b:r(ddd))r(ddd)=r(ddd)(a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
@8:length2(a:r(ddd))d=dot(a,a)
# Scale by the greatest magnitude before squaring. This avoids underflow
# for small finite vectors and intermediate overflow for large finite ones.
@9:length_xyz(x:d,y:d,z:d)d{
 ?!finite3(x,y,z){^s(x*x+y*y+z*z);}
 m:=max_abs(x,y,z);?m==0.0{^0.0;}
 x/=m;y/=m;z/=m;^m*s(x*x+y*y+z*z);
}
@10:length(a:r(ddd))d=length_xyz(a[0],a[1],a[2])
# A status followed by the unit xyz; false and +0s for zero/nonfinite input.
@11:unit_xyz(x:d,y:d,z:d)r(bddd){
 ?!finite3(x,y,z){^r(bddd)(F,0.0,0.0,0.0);}
 m:=max_abs(x,y,z);?m==0.0{^r(bddd)(F,0.0,0.0,0.0);}
 x/=m;y/=m;z/=m;n:=s(x*x+y*y+z*z);
 ^r(bddd)(T,x/n,y/n,z/n);
}
@12:unit(a:r(ddd))r(bddd)=unit_xyz(a[0],a[1],a[2])
@13:distance(a:r(ddd),b:r(ddd))d=length_xyz(a[0]-b[0],a[1]-b[1],a[2]-b[2])
@14:lerp(a:r(ddd),b:r(ddd),t:d)r(ddd)=r(ddd)(a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t,a[2]+(b[2]-a[2])*t)
&101{
 using a:=r(ddd)(1.0,2.0,3.0);using b:=r(ddd)(-2.0,0.0,4.0);
 using c:=cross(a,b);using q:=add(a,b);
 ^dot(a,b)==10.0&&c[0]==8.0&&c[1]==-10.0&&c[2]==4.0&&q[0]==-1.0&&q[1]==2.0&&q[2]==7.0;
}
&102{
 using v:=r(ddd)(3.0,4.0,0.0);using u:=unit(v);
 using z:=unit_xyz(0.0,0.0,0.0);using huge:=unit_xyz(1.0e300,1.0e300,0.0);
 using tiny:=unit_xyz(1.0e-300,0.0,0.0);
 ^length(v)==5.0&&u[0]&&u[1]==0.6&&u[2]==0.8&&!z[0]&&huge[0]&&huge[1]>0.7&&huge[1]<0.72&&tiny[0]&&tiny[1]==1.0;
}
