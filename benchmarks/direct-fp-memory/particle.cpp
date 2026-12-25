#include <cmath>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <vector>
int main(int argc,char **argv) {
 if(argc<2)return 1;
 std::ifstream f(argv[1],std::ios::binary|std::ios::ate);
 if(!f)return 1;
 auto size=static_cast<std::size_t>(f.tellg());f.seekg(0);
 std::vector<double> in((size+7)/8),out((size/48)*4);
 if(!f.read(reinterpret_cast<char*>(in.data()),size))return 1;
 int64_t total=0;
 for(int pass=0;pass<8;++pass)for(size_t j=0;j<size/48;++j){
  auto p=in.data()+j*6;
  double dx=0.25-p[0],dy=-0.5-p[1];
  double dist=std::sqrt(dx*dx+dy*dy+0.125);
  double force=p[4]/(dist*dist+0.25);
  double ax=dx/dist*force,ay=dy/dist*force;
  double dt=0.015625,den=1.0+p[5]*dt;
  double ux=(p[2]+ax*dt)/den,uy=(p[3]+ay*dt)/den;
  double nx=p[0]+ux*dt,ny=p[1]+uy*dt;
  out[j*4]=nx;out[j*4+1]=ny;out[j*4+2]=ux;out[j*4+3]=uy;
  total+=static_cast<int64_t>((nx+ny+ux+uy)*1024.0);
 }
 if(argc>2){std::ofstream o(argv[2],std::ios::binary);o.write(reinterpret_cast<char*>(out.data()),out.size()*8);}
 std::cout<<total<<'\n';
}
