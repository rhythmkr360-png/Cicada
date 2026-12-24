// Same inverse smoothstep and unsigned-byte file interface as shadows.nr.
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <vector>
static double smooth(double t) { return t*t*(3.0-2.0*t); }
int main(int argc,char** argv) {
    if(argc!=3)return 2;
    std::ifstream f(argv[1],std::ios::binary); if(!f)return 2;
    std::vector<std::uint8_t> input((std::istreambuf_iterator<char>(f)),{}),out(input.size());
    std::fflush(nullptr);
    for(std::size_t i=0;i<input.size();++i){
        double t=(double(input[i])+0.5)/256.0;
        out[i]=static_cast<std::uint8_t>(255.0*(1.0-smooth(t)));
    }
    std::fflush(nullptr);
    std::ofstream o(argv[2],std::ios::binary);
    o.write(reinterpret_cast<const char*>(out.data()),out.size());
    return o?0:2;
}
