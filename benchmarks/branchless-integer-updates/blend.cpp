#include <cstdint>
#include <fstream>
#include <iostream>
#include <vector>
int main(int argc,char **argv){
 if(argc<2)return 1;
 std::ifstream f(argv[1],std::ios::binary|std::ios::ate);
 if(!f)return 1;
 auto size=static_cast<std::size_t>(f.tellg());f.seekg(0);
 std::vector<int64_t> v((size+7)/8),out(size/32);
 if(!f.read(reinterpret_cast<char*>(v.data()),size))return 1;
 int64_t total=0;
 for(int pass=0;pass<12;++pass)for(size_t j=0;j<out.size();++j){
  auto p=v.data()+j*4;
  int64_t bill=(p[0]*7-p[1]*3)+(p[2]*5-p[3]%97)*2;
  out[j]=bill;total+=bill;
 }
 if(argc>2){std::ofstream o(argv[2],std::ios::binary);o.write(reinterpret_cast<char*>(out.data()),out.size()*8);}
 std::cout<<total<<'\n';
}
