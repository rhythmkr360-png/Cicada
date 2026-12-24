// Reference host ONLY. Both language kernels use identical partitioning, lazy
// std::thread + semaphore team, timing boundaries, inputs and output paths.
#include <algorithm>
#include <array>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <semaphore.h>
#include <thread>
#include <vector>
extern "C" void reference_rows(const double*,const double*,double*,size_t);
constexpr size_t K=MATRIX?97:128,M=MATRIX?77:8,W=MATRIX?97*77:8776;
std::vector<double> load(const char*p){
  std::ifstream f(p,std::ios::ate|std::ios::binary);auto n=f.tellg();
  if(!f||n<0||n%8)std::exit(2);std::vector<double> v(n/8);
  f.seekg(0);if(!f.read((char*)v.data(),n))std::exit(2);return v;
}
struct Pool{
  const double*x,*w;double*y;size_t n,workers;bool live=false,stop=false;
  std::array<sem_t,8> go{},done{};std::array<std::thread,8> team{};
  static void wait(sem_t*s){while(sem_wait(s)!=0){if(errno!=EINTR)std::abort();}}
  void part(size_t i){
    // Same size split as Niral's native range pool: distribute remainder to first ranges.
    size_t q=n/workers,r=n%workers,b=q*i+std::min(i,r),e=b+q+(i<r);
    reference_rows(x+b*K,w,y+b*M,e-b);
  }
  void run(){
    if(workers<=1){part(0);return;}
    if(!live){
      for(size_t i=1;i<workers;i++){
        if(sem_init(&go[i],0,0)||sem_init(&done[i],0,0))std::abort();
        team[i]=std::thread([this,i]{while(true){wait(&go[i]);if(stop)return;part(i);sem_post(&done[i]);}});
      }live=true;
    }
    for(size_t i=1;i<workers;i++)sem_post(&go[i]);
    part(0);
    for(size_t i=1;i<workers;i++)wait(&done[i]);
  }
  ~Pool(){if(live){stop=true;for(size_t i=1;i<workers;i++)sem_post(&go[i]);for(size_t i=1;i<workers;i++){team[i].join();sem_destroy(&go[i]);sem_destroy(&done[i]);}}}
};
int main(int argc,char**argv){
  if(argc!=4)return 2;auto x=load(argv[1]),w=load(argv[2]);if(x.size()%K||w.size()!=W)return 2;
  size_t n=x.size()/K;std::vector<double> y(n*M);
  if(!n)return 2;
  Pool pool{x.data(),w.data(),y.data(),n,std::min<size_t>(8,n)};
  std::fflush(nullptr);pool.run();std::fflush(nullptr);pool.run();std::fflush(nullptr);
  for(int r=0;r<12;r++)pool.run();std::fflush(nullptr);
  std::ofstream out(argv[3],std::ios::binary);out.write((const char*)y.data(),y.size()*8);return out?0:2;
}
