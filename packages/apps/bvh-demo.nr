:names
:use bvh;
@0()i{
 using p:=D(9);p[3]=1.0;p[7]=1.0;
 using ix:I=map j in 3:j;
 using c:D=map j in 3:1.0;
 using tree:=bvh.build(p,ix,c);
 using hit:=bvh.trace(tree,0.25,0.25,-2.0,0.0,0.0,1.0,0.0,100.0);
 !bvh.valid(tree),hit[0],hit[1],hit[2],hit[3],hit[4],hit[5],hit[6],hit[7];^0;
}
