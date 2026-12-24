#include <cstdint>
#include <cinttypes>
#include <cstdio>
#include <cstdlib>
struct Reading {std::int64_t seq; double temp,humidity; std::int64_t stamp; bool valid;};
[[gnu::noinline]] Reading* reading(std::int64_t k){
 auto* p=static_cast<Reading*>(std::calloc(1,sizeof(Reading)+1)); if(!p)std::abort();
 p->seq=k;p->temp=double(k%2048)*.125-48.;p->humidity=double(k%101)*.5;p->stamp=k*17+3;p->valid=k%7!=0;return p;
}
int main(){
 std::int64_t count=0,stamps=0,sequence=0;double temps=0.,humidity=0.;
 for(std::int64_t j=0;j<60000;j++){
  auto* p=reading(j);if(p->valid){++count;temps+=p->temp;humidity+=p->humidity;stamps+=p->stamp;sequence+=p->seq;}std::free(p);
 }
 std::printf("%" PRId64 "\n%.17g\n%.17g\n%" PRId64 "\n%" PRId64 "\n", count,temps,humidity,stamps,sequence);
}
