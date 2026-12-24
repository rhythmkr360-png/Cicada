#include <array>
#include <cstdio>
int main(){
 std::array<double,4> p{.12,-.37,.81,-.55},v{.07,.91,-.5,.32},goal{-.88,.19,.43,.22};
 for(int j=0;j<400000;++j){
  for(int k=0;k<4;k++)v[k]=v[k]*.9997+(goal[k]-p[k])*.00037;
  for(int k=0;k<4;k++)p[k]=p[k]+v[k]*.0125;
 }
 for(double x:p)std::printf("%.17g\n",x);
 for(double x:v)std::printf("%.17g\n",x);
}
