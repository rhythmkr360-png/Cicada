:names
:use gfx;
# Draw two indexed triangles forming one square and a nearer triangle.
@0()i{
 using colors:=I(64);using depth:=D(64);
 using vertices:=D(12);using ids:=I(6);using faces:=I(2);
 vertices[0]=1.0;vertices[1]=1.0;vertices[2]=0.5;
 vertices[3]=7.0;vertices[4]=1.0;vertices[5]=0.5;
 vertices[6]=7.0;vertices[7]=7.0;vertices[8]=0.5;
 vertices[9]=1.0;vertices[10]=7.0;vertices[11]=0.5;
 ids[0]=0;ids[1]=1;ids[2]=2;ids[3]=0;ids[4]=2;ids[5]=3;
 faces[0]=16711680;faces[1]=65280;
 !gfx.clear(colors,depth,8,8,0),gfx.mesh(colors,depth,8,8,vertices,ids,faces);
 !gfx.triangle(colors,depth,8,8,2.0,2.0,0.25,6.0,2.0,0.25,2.0,6.0,0.25,255);
 for j in l(colors){!colors[j];}
 ^0;
}
