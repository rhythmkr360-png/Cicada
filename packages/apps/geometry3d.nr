:names
:use vec3;
:use mat4;
:use mesh3;
# A unit cube from the reusable geometry package.
@0()i{
 using local:=mesh3.box_vertices(1.0,1.0,1.0);using indices:=mesh3.box_indices();
 ?!mesh3.valid(local,indices){^2;}
 using rotate:=mat4.rotation_z(0.0,1.0);using scale:=mat4.scale(2.0,1.0,1.0);
 using model:=mat4.mul(rotate,scale);using world:=mesh3.transform(model,local);
 using bounds:=mesh3.bounds(world);using normals:=mesh3.face_normals(world,indices);
 using eye:=r(ddd)(0.0,0.0,-5.0);using target:=r(ddd)(0.0,0.0,0.0);using up:=r(ddd)(0.0,1.0,0.0);
 using view:=mat4.look_at(eye,target,up);using projection:=mat4.perspective(1.0,1.0,1.0,10.0);
 using camera:=mesh3.transform(view,world);
 using ndc:=D(l(camera));using good:=B(l(camera)/3);visible:=mesh3.project_into(projection,camera,ndc,good);
 !l(world)/3,l(indices)/3,visible;
 !bounds[0],bounds[1],bounds[2],bounds[3],bounds[4],bounds[5],bounds[6];
 for j in l(normals){!normals[j];}
 for j in l(ndc){!ndc[j];}
 ^0;
}
