// Packed RGB chroma map. Same eight passes and output as chroma.cicada.
#include <algorithm>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <vector>
int main(int argc, char **argv) {
    if (argc<2) return 1;
    std::ifstream f(argv[1],std::ios::binary|std::ios::ate);
    if (!f) return 1;
    auto size=static_cast<std::size_t>(f.tellg());
    if (size%3){std::cout << "-1\n";return 1;}
    f.seekg(0);
    std::vector<std::uint8_t> rgb(size),out(size/3);
    if (!f.read(reinterpret_cast<char*>(rgb.data()),size)) return 1;
    std::int64_t total=0;
    for (int repeat=0;repeat<8;++repeat) for(std::size_t i=0;i<out.size();++i){
        auto p=rgb.data()+i*3;
        auto c=std::max({p[0],p[1],p[2]})-std::min({p[0],p[1],p[2]});
        out[i]=static_cast<std::uint8_t>(c);total+=c;
    }
    if (argc>2){std::ofstream o(argv[2],std::ios::binary);o.write(reinterpret_cast<char*>(out.data()),out.size());}
    std::cout << total << '\n';
}
