#include <cstdio>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iterator>
#include <vector>
int main(int argc,char**argv) {
 if(argc!=3)return 2;
 std::ifstream file(argv[1],std::ios::binary);
 std::vector<uint8_t> b((std::istreambuf_iterator<char>(file)),{});
 if(b.size()<16)return 2;
 int64_t w,h;std::memcpy(&w,b.data(),8);std::memcpy(&h,b.data()+8,8);
 if(w<3||w>1024||h<1||h>2048||size_t(w*h+16)!=b.size())return 2;
 int64_t spans=(w-1)/2;std::vector<uint8_t> out(spans*h*32);
 std::fflush(nullptr);
 for(int64_t y=0;y<h;y++)for(int64_t k=0;k<spans;k++){
  size_t i=16+y*w+2*k;double a=b[i],d=b[i+1],c=b[i+2];
  for(int j=0;j<32;j++){double t=j/32.0,u=1.0-t,z=u*u*a+(2.0*u*t)*d+t*t*c;
   out[(y*spans+k)*32+j]=static_cast<uint8_t>(static_cast<int64_t>(z));}
 }
 asm volatile("" : : "g"(out.data()) : "memory");std::fflush(nullptr);
 std::ofstream dst(argv[2],std::ios::binary);dst.write(reinterpret_cast<const char*>(out.data()),out.size());return dst?0:2;
}
