// Matched signed integer record audit, same layout and output as telemetry.cicada.
#include <cstdint>
#include <fstream>
#include <iostream>
#include <vector>
int main(int argc, char **argv) {
    constexpr int days=256, stations=512, n=days*stations;
    if (argc<2) return 1;
    std::ifstream f(argv[1],std::ios::binary|std::ios::ate);
    if (!f || f.tellg()!=std::streamoff(n*64)) {std::cout << "-1\n";return 1;}
    f.seekg(0);
    std::vector<int64_t> v(n*8), out(n);
    if (!f.read(reinterpret_cast<char*>(v.data()),n*64)) return 1;
    int64_t total=0;
    for (int repeat=0;repeat<8;++repeat)
        for (int day=0;day<days;++day)
            for (int station=0;station<stations;++station) {
                auto p=v.data()+(day*stations+station)*8;
                auto score=(p[0]-p[1])*3+p[2]+p[3]/10+p[4]*2+p[5]*3+p[6]*5+p[7];
                if(p[5]>110)score+=100;
                if(p[7]!=0)score-=25;
                out[day*stations+station]=score;total+=score;
            }
    if(argc>2){std::ofstream o(argv[2],std::ios::binary);o.write(reinterpret_cast<char*>(out.data()),n*8);}
    std::cout << total << "\n";
}
