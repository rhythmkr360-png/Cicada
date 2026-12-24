/* Pilot only: two markers around each ordinary Niral computation. */
#include <unistd.h>
#include <stdio.h>
#include <errno.h>
#include <stdlib.h>
static void byte(int fd,int send){
 char c=0;ssize_t n;do n=send?write(fd,&c,1):read(fd,&c,1);while(n<0&&errno==EINTR);
 if(n!=1)_exit(113);
}
int fflush(FILE *stream){
 (void)stream; static int mark;
 if((mark++&1)==0){if(mark==1)byte(1,1); byte(0,0);}
 else byte(1,1);
 return 0;
}
