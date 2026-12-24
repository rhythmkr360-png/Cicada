:names
# Checked CPU graphics foundation; caller-owned frame buffers.
# Coordinates: camera +Z forward, +Y up; screen x right/y down.
# Projected triples: x/y pixels, z normalized [0,1].
# Color: integer 0..16777215 (0xRRGGBB); depth clears to 2.0.

@10:validSize(width,height)b=width>0&&width<=16384&&height>0&&height<=16384
@11:validFrame(colors:I,depth:D,width,height)b{
 ?!validSize(width,height):^F;
 count:=width*height;
 ^l(colors)==count&&l(depth)==count;
}
@12:validRGB(rgb)b=rgb>=0&&rgb<=16777215
@13:validPoint(px:d,py:d,pz:d)b=px>=-1000000.0&&px<=1000000.0&&py>=-1000000.0&&py<=1000000.0&&pz>=0.0&&pz<=1.0
@14:mini(a,b){?a<b:^a;^b;}
@15:maxi(a,b){?a>b:^a;^b;}
@20:validProjection(width,height,focal:d,nearClip:d,farClip:d)b=validSize(width,height)&&focal>0.0&&focal<=1000000.0&&nearClip>0.0&&farClip>nearClip&&farClip<=1000000000000.0

# Clear a complete caller-owned framebuffer. No write on invalid input.
@1:clear(colors:I,depth:D,width,height,background:i)i{
 ?!validFrame(colors,depth,width,height)||!validRGB(background):^ -1;
 for j in l(colors){colors[j]=background;depth[j]=2.0;}
 ^0;
}

# Reject invalid projection *before* writing any output. No implicit
# clipping: all input camera vertices must lie in the near/far interval.
@2:project(camera:D,screen:D,width,height,focal:d,nearClip:d,farClip:d)i{
 ?!validProjection(width,height,focal,nearClip,farClip)||l(camera)!=l(screen)||l(camera)%3!=0:^ -1;
 midX:=d(width)*0.5;midY:=d(height)*0.5;
 factor:=farClip/(farClip-nearClip);
 for p in l(camera)/3{
  j:=p*3;cz:=camera[j+2];
  ?!(cz>=nearClip&&cz<=farClip):^ -1;
  sx:=midX+focal*(camera[j]/cz);
  sy:=midY-focal*(camera[j+1]/cz);
  ?!validPoint(sx,sy,0.0):^ -1;
 }
 for p in l(camera)/3{
  j:=p*3;cz:=camera[j+2];
  screen[j]=midX+focal*(camera[j]/cz);
  screen[j+1]=midY-focal*(camera[j+1]/cz);
  z:=factor*(1.0-nearClip/cz);
  ?z<0.0:z=0.0;
  ?z>1.0||cz==farClip:z=1.0;
  ?cz==nearClip:z=0.0;
  screen[j+2]=z;
 }
 ^0;
}

# Screen geometry is quantized to nearest 1/256 pixel (ties away from zero).
# With +/-1e6 pixel validated coordinates, signed64 cross products are exact.
@16:snap(value:d)i{
 scaled:=value*256.0;
 ?scaled<0.0:^i(scaled-0.5);
 ^i(scaled+0.5);
}
@17:edge(ax,ay,bx,by,px,py)i=(bx-ax)*(py-ay)-(by-ay)*(px-ax)
@18:topLeft(ax,ay,bx,by)b=by<ay||(by==ay&&bx>ax)

# Internal rasterizer: all argument validation has already been completed.
# Normalize winding; sample pixel centres; half-open top-left edge ties.
# Strict depth test: equal depth retains the previous owner of the pixel.
@19:raster(colors:I,depth:D,width,height,ax:d,ay:d,az:d,bx:d,by:d,bz:d,cx:d,cy:d,cz:d,rgb)i{
 x0:=snap(ax);y0:=snap(ay);
 x1:=snap(bx);y1:=snap(by);
 x2:=snap(cx);y2:=snap(cy);
 area:=edge(x0,y0,x1,y1,x2,y2);
 ?area==0:^0;
 ?area<0{
  tx:=x1;ty:=y1;tz:=bz;
  x1=x2;y1=y2;bz=cz;
  x2=tx;y2=ty;cz=tz;
  area=-area;
 }
 loX:=maxi(0,mini(x0,mini(x1,x2))/256);
 hiX:=mini(width,maxi(x0,maxi(x1,x2))/256+1);
 loY:=maxi(0,mini(y0,mini(y1,y2))/256);
 hiY:=mini(height,maxi(y0,maxi(y1,y2))/256+1);
 ?loX>=hiX||loY>=hiY:^0;
 e0top:=topLeft(x1,y1,x2,y2);
 e1top:=topLeft(x2,y2,x0,y0);
 e2top:=topLeft(x0,y0,x1,y1);
 xCentre:=loX*256+128;yCentre:=loY*256+128;
 row0:=edge(x1,y1,x2,y2,xCentre,yCentre);
 row1:=edge(x2,y2,x0,y0,xCentre,yCentre);
 row2:=edge(x0,y0,x1,y1,xCentre,yCentre);
 stepX0:=(y1-y2)*256;stepY0:=(x2-x1)*256;
 stepX1:=(y2-y0)*256;stepY1:=(x0-x2)*256;
 stepX2:=(y0-y1)*256;stepY2:=(x1-x0)*256;
 denom:=d(area);written:=0;
 for y in loY,hiY{
  e0:=row0;e1:=row1;e2:=row2;
  offset:=y*width;
  for x in loX,hiX{
   ?(e0>0||(e0==0&&e0top))&&(e1>0||(e1==0&&e1top))&&(e2>0||(e2==0&&e2top)){
    z:=az;
    ?az!=bz||az!=cz{z=(d(e0)*az+d(e1)*bz+d(e2)*cz)/denom;}
    ?z<0.0:z=0.0;
    ?z>1.0:z=1.0;
    index:=offset+x;
    ?z<depth[index]{depth[index]=z;colors[index]=rgb;written+=1;}
   }
   e0+=stepX0;e1+=stepX1;e2+=stepX2;
  }
  row0+=stepY0;row1+=stepY1;row2+=stepY2;
 }
 ^written;
}

# One screen-space triangle, without allocating any temporary arrays.
@3:triangle(colors:I,depth:D,width,height,ax:d,ay:d,az:d,bx:d,by:d,bz:d,cx:d,cy:d,cz:d,rgb)i{
 ?!validFrame(colors,depth,width,height)||!validRGB(rgb):^ -1;
 ?!validPoint(ax,ay,az)||!validPoint(bx,by,bz)||!validPoint(cx,cy,cz):^ -1;
 ^raster(colors,depth,width,height,ax,ay,az,bx,by,bz,cx,cy,cz,rgb);
}
# Indexed triangle list. Preflight *all* vertices, indices and face colors
# so malformed geometry cannot leave a half-drawn framebuffer.
@4:mesh(colors:I,depth:D,width,height,vertices:D,indices:I,faceColors:I)i{
 ?!validFrame(colors,depth,width,height)||l(vertices)%3!=0||l(indices)%3!=0||l(faceColors)!=l(indices)/3:^ -1;
 count:=l(vertices)/3;
 for p in count{
  j:=p*3;
  ?!validPoint(vertices[j],vertices[j+1],vertices[j+2]):^ -1;
 }
 for j in l(indices){
  idx:=indices[j];?idx<0||idx>=count:^ -1;
 }
 for j in l(faceColors){?!validRGB(faceColors[j]):^ -1;}
 written:=0;
 for face in l(faceColors){
  offset:=face*3;
  a:=indices[offset]*3;bidx:=indices[offset+1]*3;c:=indices[offset+2]*3;
  written+=raster(colors,depth,width,height,
   vertices[a],vertices[a+1],vertices[a+2],
   vertices[bidx],vertices[bidx+1],vertices[bidx+2],
   vertices[c],vertices[c+1],vertices[c+2],faceColors[face]);
 }
 ^written;
}

# Sutherland-Hodgman clipping against one z plane. Scratch has six
# triples (a triangle clipped by two parallel planes needs at most five
# distinct vertices). Intersections always interpolate low-z to high-z,
# so a shared edge traversed backwards produces the same coordinates.
@21:inside(z:d,plane:d,keepAbove:b)b{?keepAbove:^z>=plane;^z<=plane;}
@22:clip(input:D,output:D,count,plane:d,keepAbove:b)i{
 ?count==0:^0;
 prev:=count-1;written:=0;
 for cur in count{
  a:=prev*3;bidx:=cur*3;
  pInside:=inside(input[a+2],plane,keepAbove);
  cInside:=inside(input[bidx+2],plane,keepAbove);
  ?pInside!=cInside{
   ?written>=6:^ -1;
   lo:=a;hi:=bidx;
   ?input[lo+2]>input[hi+2]{lo=bidx;hi=a;}
   zLo:=input[lo+2];zHi:=input[hi+2];
   fraction:=(plane-zLo)/(zHi-zLo);
   at:=written*3;
   output[at]=input[lo]+(input[hi]-input[lo])*fraction;
   output[at+1]=input[lo+1]+(input[hi+1]-input[lo+1])*fraction;
   output[at+2]=plane;
   written+=1;
  }
  ?cInside{
   ?written>=6:^ -1;
   at:=written*3;
   output[at]=input[bidx];output[at+1]=input[bidx+1];output[at+2]=input[bidx+2];
   written+=1;
  }
  prev=cur;
 }
 ^written;
}
# Load, clip and project one triangle into workspaceA. This function has
# no allocation and touches no framebuffer, so can be used for preflight.
@23:prepare(camera:D,indices:I,offset,workspaceA:D,workspaceB:D,width,height,focal:d,nearClip:d,farClip:d)i{
 for p in 3{
  j:=p*3;src:=indices[offset+p]*3;
  workspaceA[j]=camera[src];workspaceA[j+1]=camera[src+1];workspaceA[j+2]=camera[src+2];
 }
 count:=clip(workspaceA,workspaceB,3,nearClip,T);
 ?count<3:^count;
 count=clip(workspaceB,workspaceA,count,farClip,F);
 ?count<3:^count;
 midX:=d(width)*0.5;midY:=d(height)*0.5;
 factor:=farClip/(farClip-nearClip);
 for p in count{
  j:=p*3;cz:=workspaceA[j+2];
  sx:=midX+focal*(workspaceA[j]/cz);
  sy:=midY-focal*(workspaceA[j+1]/cz);
  ?!validPoint(sx,sy,0.0):^ -1;
  z:=factor*(1.0-nearClip/cz);
  ?z>1.0||cz==farClip:z=1.0;
  ?z<0.0||cz==nearClip:z=0.0;
  workspaceA[j]=sx;workspaceA[j+1]=sy;workspaceA[j+2]=z;
 }
 ^count;
}

# Direct camera-space indexed draw, including near and far z-plane
# clipping. Two 18-element scratch arrays are allocated once per draw call,
# not once per triangle. Do the same transform in preflight before any
# framebuffer mutations, then triangulate each clipped convex polygon as a fan.
@5:mesh_camera(colors:I,depth:D,width,height,camera:D,indices:I,faceColors:I,focal:d,nearClip:d,farClip:d)i{
 ?!validFrame(colors,depth,width,height)||!validProjection(width,height,focal,nearClip,farClip):^ -1;
 ?l(camera)%3!=0||l(indices)%3!=0||l(faceColors)!=l(indices)/3:^ -1;
 count:=l(camera)/3;
 for j in l(camera){
  value:=camera[j];?!(value>=-1000000000000.0&&value<=1000000000000.0):^ -1;
 }
 for j in l(indices){
  idx:=indices[j];?idx<0||idx>=count:^ -1;
 }
 for j in l(faceColors){?!validRGB(faceColors[j]):^ -1;}
 using workspaceA:=D(18);using workspaceB:=D(18);
 for face in l(faceColors){
  ?prepare(camera,indices,face*3,workspaceA,workspaceB,width,height,focal,nearClip,farClip)<0:^ -1;
 }
 written:=0;
 for face in l(faceColors){
  n:=prepare(camera,indices,face*3,workspaceA,workspaceB,width,height,focal,nearClip,farClip);
  for p in 1,n-1{
   a:=p*3;bidx:=(p+1)*3;
   written+=raster(colors,depth,width,height,
    workspaceA[0],workspaceA[1],workspaceA[2],
    workspaceA[a],workspaceA[a+1],workspaceA[a+2],
    workspaceA[bidx],workspaceA[bidx+1],workspaceA[bidx+2],faceColors[face]);
  }
 }
 ^written;
}
