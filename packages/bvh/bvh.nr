:names
# Flat scene: [node_count, triangle_count], preorder nodes (stride 9),
# triangles (stride 13). See docs/bvh.md. Native API uses checked arrays.

# Exact nonnegative integer conversion only after bounded float check.
@10:integer(v:d,lo:i,hi:i)i{
 ?!(v>=d(lo)&&v<=d(hi)){^-1;}k:=i(v);?d(k)!=v{^-1;}^k;
}
@11:bounded(v:d)b=v>=-1000000.0&&v<=1000000.0
@12:color(v:d)b=v>=0.0&&v<=1.0
@13:shape(scene:D)b{
 ?l(scene)<2{^F;}
 n:=integer(scene[0],0,65535);m:=integer(scene[1],0,32768);
 ?n<0||m<0||l(scene)!=2+9*n+13*m{^F;}
 ?m==0{^n==0;}^n>0&&n<=2*m-1;
}
@14:node_count(n:i)i{
 ?n<=4{^1;}half:=n/2;^1+node_count(half)+node_count(n-half);
}
@15:min3(a:d,b:d,c:d)d{
 ?b<a{a=b;}?c<a{a=c;}^a;
}
@16:max3(a:d,b:d,c:d)d{
 ?b>a{a=b;}?c>a{a=c;}^a;
}
# Stable bottom-up merge sort of one range by chosen centroid axis.
# Shared scratch and order, no per-call allocations.
@17:sort_range(bounds:D,order:I,tmp:I,lo:i,hi:i,axis:i)i{
 width:=1;
 ~width<hi-lo{
  start:=lo;
  ~start<hi{
   mid:=start+width;end:=mid+width;?mid>hi{mid=hi;}?end>hi{end=hi;}
   a:=start;b:=mid;
   for w in start,end{
    ?a<mid&&(b>=end||bounds[9*order[a]+6+axis]<=bounds[9*order[b]+6+axis]){
     tmp[w]=order[a];a+=1;
    }:{
     tmp[w]=order[b];b+=1;
    }
   }
   for w in start,end{order[w]=tmp[w];}start=end;
  }
  width*=2;
 }^0;
}
# Emit one subtree into preallocated flat array; return next preorder node.
@18:emit_node(scene:D,bounds:D,order:I,tmp:I,lo:i,hi:i,node:i)i{
 k:=2+9*node;first:=9*order[lo];
 for a in 6{scene[k+a]=bounds[first+a];}
 lx:=bounds[first+6];ly:=bounds[first+7];lz:=bounds[first+8];
 hx:=lx;hy:=ly;hz:=lz;
 for j in lo,hi{
  b:=9*order[j];
  for a in 3{
   ?bounds[b+a]<scene[k+a]{scene[k+a]=bounds[b+a];}
   ?bounds[b+3+a]>scene[k+3+a]{scene[k+3+a]=bounds[b+3+a];}
  }
  x:=bounds[b+6];y:=bounds[b+7];z:=bounds[b+8];
  ?x<lx{lx=x;}?x>hx{hx=x;}?y<ly{ly=y;}?y>hy{hy=y;}?z<lz{lz=z;}?z>hz{hz=z;}
 }
 ?hi-lo<=4{
  scene[k+6]=d(node+1);scene[k+7]=d(lo);scene[k+8]=d(hi-lo);^node+1;
 }
 axis:=0;extent:=hx-lx;
 ?hy-ly>extent{axis=1;extent=hy-ly;}
 ?hz-lz>extent{axis=2;}
 sort_range(bounds,order,tmp,lo,hi,axis);
 mid:=lo+(hi-lo)/2;
 next:=emit_node(scene,bounds,order,tmp,lo,mid,node+1);
 end:=emit_node(scene,bounds,order,tmp,mid,hi,next);
 scene[k+6]=d(end);scene[k+7]=0.0;scene[k+8]=0.0;^end;
}
@1:build(positions:D,indices:I,colors:D)D{
 ?l(positions)%3!=0||l(indices)%3!=0||l(colors)!=l(indices)||l(positions)/3>196608||l(indices)/3>32768{^D(0);}
 n:=l(indices)/3;nv:=l(positions)/3;
 for p of positions{?!bounded(p){^D(0);}}
 for p of indices{?p<0||p>=nv{^D(0);}}
 for p of colors{?!color(p){^D(0);}}
 ?n==0{^D(2);}
 nodes:=node_count(n);
 out:=D(2+9*nodes+13*n);
 out[0]=d(nodes);out[1]=d(n);
 using bounds:=D(9*n);using order:=I(n);using tmp:=I(n);
 for j in n{
  order[j]=j;ka:=3*indices[3*j];kb:=3*indices[3*j+1];kc:=3*indices[3*j+2];b:=9*j;
  for a in 3{
   x:=positions[ka+a];y:=positions[kb+a];z:=positions[kc+a];
   bounds[b+a]=min3(x,y,z);bounds[b+3+a]=max3(x,y,z);bounds[b+6+a]=(x+y+z)/3.0;
  }
 }
 emit_node(out,bounds,order,tmp,0,n,0);
 base:=2+9*nodes;
 for j in n{
  orig:=order[j];k:=base+13*j;
  for v in 3{a:=3*indices[3*orig+v];for c in 3{out[k+3*v+c]=positions[a+c];}}
  for a in 3{out[k+9+a]=colors[3*orig+a];}out[k+12]=d(orig);
 }^out;
}
# Validate exact topology, parent/leaf containment, complete coverage, IDs.
# Call once on externally supplied scenes before tracing many rays. Built
# scenes already satisfy these invariants by construction.
@2:valid(scene:D)b{
 ?!shape(scene){^F;}n:=i(scene[0]);m:=i(scene[1]);?n==0{^T;}
 ?scene[8]!=d(n){^F;}
 using seen:=B(m);next_tri:=0;base:=2+9*n;
 for i0 in n{
  k:=2+9*i0;
  for a in 3{?!bounded(scene[k+a])||!bounded(scene[k+3+a])||scene[k+a]>scene[k+3+a]{^F;}}
  escape:=integer(scene[k+6],i0+1,n);count:=integer(scene[k+8],0,4);
  ?escape<0||count<0{^F;}
  ?count==0{
   ?scene[k+7]!=0.0||escape<i0+3{^F;}
   left:=k+9;right_node:=integer(scene[left+6],i0+2,escape-1);
   ?right_node<0{^F;}right:=2+9*right_node;
   ?scene[right+6]!=d(escape){^F;}
   for a in 3{
    ?!(scene[left+a]>=scene[k+a]&&scene[left+3+a]<=scene[k+3+a]&&scene[right+a]>=scene[k+a]&&scene[right+3+a]<=scene[k+3+a]){^F;}
   }
  }:{
   first:=integer(scene[k+7],0,m-count);
   ?escape!=i0+1||first!=next_tri||first<0{^F;}
   for j in first,first+count{
    t:=base+13*j;
    for v in 3{for a in 3{
     p:=scene[t+3*v+a];?!(p>=scene[k+a]&&p<=scene[k+3+a]){^F;}
    }}
    for a in 3{?!color(scene[t+9+a]){^F;}}
    orig:=integer(scene[t+12],0,m-1);?orig<0||seen[orig]{^F;}seen[orig]=T;
   }
   next_tri+=count;
  }
 }^next_tri==m;
}
# Slab intersection includes grazing boundaries, handles exactly zero
# direction components without division, and narrows the current t range.
@19:box_hit(scene:D,k:i,ox:d,oy:d,oz:d,dx:d,dy:d,dz:d,tmin:d,tmax:d)b{
 for a in 3{
  o:=ox;dir:=dx;?a==1{o=oy;dir=dy;}?a==2{o=oz;dir=dz;}
  lo:=scene[k+a];hi:=scene[k+3+a];
  ?dir==0.0{?o<lo||o>hi{^F;}}:{
   p:=(lo-o)/dir;q:=(hi-o)/dir;
   ?p>q{temp:=p;p=q;q=temp;}
   ?p>tmin{tmin=p;}?q<tmax{tmax=q;}
   ?tmax<tmin{^F;}
  }
 }^T;
}
# Result: valid, original triangle id, t, u, v, node tests, triangle tests,
# leaf-order slot. Invalid returns false / sentinel; hit ties by smallest
# original id. Within a validated scene the loop cannot visit > node_count.
@3:trace(scene:D,ox:d,oy:d,oz:d,dx:d,dy:d,dz:d,tmin:d,tmax:d)r(bidddiii){
 ?!shape(scene)||!bounded(ox)||!bounded(oy)||!bounded(oz)||!bounded(dx)||!bounded(dy)||!bounded(dz)||
  (dx==0.0&&dy==0.0&&dz==0.0)||!(tmin>=0.0&&tmax>=tmin&&tmax<=1000000000000.0){
  ^r(bidddiii)(F,-1,0.0,0.0,0.0,0,0,-1);
 }
 n:=i(scene[0]);m:=i(scene[1]);base:=2+9*n;
 node:=0;best:=tmax;bu,bv:=0.0;id:=-1;slot:=-1;visited:=0;tested:=0;
 ~node<n{
  k:=2+9*node;visited+=1;
  escape:=integer(scene[k+6],node+1,n);count:=integer(scene[k+8],0,4);
  ?escape<0||count<0{^r(bidddiii)(F,-1,0.0,0.0,0.0,visited,tested,-1);}
  for a in 3{?!bounded(scene[k+a])||!bounded(scene[k+3+a])||scene[k+a]>scene[k+3+a]{^r(bidddiii)(F,-1,0.0,0.0,0.0,visited,tested,-1);}}
  ?box_hit(scene,k,ox,oy,oz,dx,dy,dz,tmin,best){
   ?count==0{
    ?escape<node+3||scene[k+7]!=0.0{^r(bidddiii)(F,-1,0.0,0.0,0.0,visited,tested,-1);}node+=1;
   }:{
    first:=integer(scene[k+7],0,m-count);
    ?first<0||escape!=node+1{^r(bidddiii)(F,-1,0.0,0.0,0.0,visited,tested,-1);}
    for j in first,first+count{
     t:=base+13*j;tested+=1;orig:=integer(scene[t+12],0,m-1);
     ?orig<0{^r(bidddiii)(F,-1,0.0,0.0,0.0,visited,tested,-1);}
     ax:=scene[t];ay:=scene[t+1];az:=scene[t+2];
     ex:=scene[t+3]-ax;ey:=scene[t+4]-ay;ez:=scene[t+5]-az;
     fx:=scene[t+6]-ax;fy:=scene[t+7]-ay;fz:=scene[t+8]-az;
     px:=dy*fz-dz*fy;py:=dz*fx-dx*fz;pz:=dx*fy-dy*fx;
     det:=ex*px+ey*py+ez*pz;
     ?det!=0.0{
      sx:=ox-ax;sy:=oy-ay;sz:=oz-az;
      u:=(sx*px+sy*py+sz*pz)/det;
      ?u>=0.0&&u<=1.0{
       qx:=sy*ez-sz*ey;qy:=sz*ex-sx*ez;qz:=sx*ey-sy*ex;
       v:=(dx*qx+dy*qy+dz*qz)/det;
       ?v>=0.0&&u+v<=1.0{
        distance:=(fx*qx+fy*qy+fz*qz)/det;
        ?distance>=tmin&&(distance<best||(distance==best&&(id<0||orig<id))){
         best=distance;bu=u;bv=v;id=orig;slot=j;
        }
       }
      }
     }
    }
    node=escape;
   }
  }:{node=escape;}
 }^r(bidddiii)(T,id,best,bu,bv,visited,tested,slot);
}
