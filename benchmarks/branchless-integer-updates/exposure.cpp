#include <cstdint>
#include <fstream>
#include <iostream>
#include <vector>
int main(int argc,char **argv){
 if(argc<2)return 1;
 std::ifstream f(argv[1],std::ios::binary|std::ios::ate);
 if(!f)return 1;
 auto size=static_cast<std::size_t>(f.tellg());f.seekg(0);
 std::vector<uint8_t> v(size),out(size/3);
 if(!f.read(reinterpret_cast<char*>(v.data()),size))return 1;
 int64_t total=0;
 for(int pass=0;pass<12;++pass)for(size_t j=0;j<out.size();++j){
  auto p=v.data()+j*3;
  int score=0;
  for(int k=0;k<3;++k){score+=(p[k]>=128)+4*(p[k]>=240)+2*(p[k]<16);}
  out[j]=score;total+=score;
 }
 if(argc>2){std::ofstream o(argv[2],std::ios::binary);o.write(reinterpret_cast<char*>(out.data()),out.size());}
 std::cout<<total<<'\n';
}
