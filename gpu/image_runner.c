#define _POSIX_C_SOURCE 200809L
#include "image_vulkan.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#ifndef CICIMAGE_SHADER_HEADER
#error "Build with generated compute-image shader header"
#endif
#include CICIMAGE_SHADER_HEADER
static const char *usage="usage: renderer [--allow-software] [--device N] [--repeat N] SCENE.f32 NEW_OUTPUT.rgba WIDTH HEIGHT, or --list";
static CicImage *context;
static float *scene;
static uint8_t *rgba;
static void cleanup(void){cicimage_destroy(context);context=NULL;free(scene);free(rgba);}
static void die(const char *s){fprintf(stderr,"cicada-vk-image: %s\n",s);cleanup();exit(2);}
static uint32_t number(const char *s,uint32_t max){
    if(!s||!*s)die("invalid unsigned number");
    for(const char *p=s;*p;p++)if(*p<'0'||*p>'9')die("invalid unsigned number");
    char *end;errno=0;uintmax_t n=strtoumax(s,&end,10);if(errno||*end||n>max)die("number out of range");
    return (uint32_t)n;
}
static double ms(void){struct timespec t;if(clock_gettime(CLOCK_MONOTONIC,&t))die("clock unavailable");return 1e3*t.tv_sec+1e-6*t.tv_nsec;}
static void json_string(const char *s){
    putchar('"');for(const unsigned char *p=(const unsigned char*)s;*p;p++){
        if(*p=='"'||*p=='\\')printf("\\%c",*p);
        else if(*p<32)printf("\\u%04x",*p);else putchar(*p);
    }putchar('"');
}
static void device(const CicImageDevice *d){
    printf("{\"index\":%u,\"name\":",d->index);json_string(d->name);
    printf(",\"type\":\"%s\",\"hardware_class\":%s,\"eligible\":%s,\"shader_int64\":%s,\"shader_float64\":%s,\"vendor_id\":%u,\"device_id\":%u}",
       d->type,d->hardware_class?"true":"false",d->eligible?"true":"false",
       d->shader_int64?"true":"false",d->shader_float64?"true":"false",d->vendor_id,d->device_id);
}
static void list_item(const CicImageDevice *d,void *p){int *first=p;if(!*first)putchar(',');*first=0;device(d);}
static void read_scene(const char *path,uint32_t count){
    int fd=open(path,O_RDONLY|O_NONBLOCK);if(fd<0)die("cannot open scene");
    struct stat st;
    if(fstat(fd,&st)||!S_ISREG(st.st_mode)||st.st_size<0||(uint64_t)st.st_size!=4u*(uint64_t)count){
        close(fd);die("scene must be a regular file with exact compiled scene byte length");
    }
    FILE *f=fdopen(fd,"rb");if(!f){close(fd);die("cannot read scene");}
    scene=malloc(4u*(count?count:1u));if(!scene){fclose(f);die("out of memory");}
    int bad=fread(scene,4,count,f)!=count||fgetc(f)!=EOF||ferror(f);
    if(fclose(f)||bad)die("failed reading complete scene");
    for(uint32_t i=0;i<count;i++)if(!isfinite(scene[i]))die("scene values must be finite");
}
static void write_rgba(const char *name,const uint8_t *p,size_t n){
    int fd=open(name,O_WRONLY|O_CREAT|O_EXCL,0600);if(fd<0)die("cannot exclusively create output; never overwrite a file");
    int bad=0;while(n){
        ssize_t k=write(fd,p,n);if(k<0&&errno==EINTR)continue;if(k<=0){bad=1;break;}
        p+=k;n-=(size_t)k;
    }
    if(close(fd)||bad){unlink(name);die("failed writing complete RGBA frame");}
}
int main(int argc,char **argv){
    const uint16_t endian=1;if(*(const uint8_t*)&endian!=1)die("little-endian host required");
    CicImageConfig c={.pixel_capacity=1,.scene_count=CICIMAGE_SCENE_COUNT,.device_index=-1,
        .shader_int64=CICIMAGE_SHADER_INT64,.shader_float64=CICIMAGE_SHADER_FLOAT64};
    char error[CICIMAGE_ERROR_SIZE];
    if(argc==2&&!strcmp(argv[1],"--list")){
        int first=1;fputs("[",stdout);if(cicimage_list(&c,list_item,&first,error))die(error);puts("]");return 0;
    }
    uint32_t repeat=1;int i=1;
    while(i<argc&&!strncmp(argv[i],"--",2)){
        if(!strcmp(argv[i],"--allow-software")){c.allow_software=1;i++;}
        else if(!strcmp(argv[i],"--device")&&i+1<argc){c.device_index=(int)number(argv[i+1],INT_MAX);i+=2;}
        else if(!strcmp(argv[i],"--repeat")&&i+1<argc){repeat=number(argv[i+1],1000);if(!repeat)die("repeat must be positive");i+=2;}
        else die(usage);
    }
    if(argc-i!=4)die(usage);
    const char *input=argv[i],*output=argv[i+1];
    uint32_t w=number(argv[i+2],CICIMAGE_MAX_DIMENSION),h=number(argv[i+3],CICIMAGE_MAX_DIMENSION);
    if(!w||!h||(uint64_t)w*h>CICIMAGE_MAX_PIXELS)die("invalid image dimensions or pixel capacity");
    c.pixel_capacity=w*h;
    struct stat st;if(!lstat(output,&st)||errno!=ENOENT)die("output exists or is unavailable; never overwrite a file");
    read_scene(input,c.scene_count);rgba=malloc(4u*c.pixel_capacity);if(!rgba)die("out of memory");
    double t0=ms();context=cicimage_create(&c,cicimage_spirv,sizeof(cicimage_spirv),error);if(!context)die(error);
    double t1=ms();if(cicimage_upload(context,scene,c.scene_count))die(cicimage_error(context));
    double t2=ms();uint32_t calls=0;
    for(uint32_t j=0;j<repeat;j++)if(cicimage_dispatch(context,w,h,&calls))die(cicimage_error(context));
    double t3=ms();if(cicimage_read(context,rgba,4u*c.pixel_capacity))die(cicimage_error(context));
    double t4=ms();write_rgba(output,rgba,4u*c.pixel_capacity);
    printf("{\"adapter\":");device(cicimage_device(context));
    printf(",\"shader_int64_enabled\":%s,\"shader_float64_enabled\":%s,\"scene_count\":%u,\"width\":%u,\"height\":%u,\"pixels\":%u,"
        "\"frames\":%u,\"vk_dispatch_commands_per_frame\":%u,\"device_pipeline_buffer_setup_ms\":%.6f,\"host_upload_ms\":%.6f,"
        "\"record_submit_wait_total_ms\":%.6f,\"record_submit_wait_mean_ms\":%.6f,\"host_readback_ms\":%.6f,\"file_write_ms\":%.6f}\n",
        c.shader_int64?"true":"false",c.shader_float64?"true":"false",c.scene_count,w,h,c.pixel_capacity,repeat,calls,t1-t0,t2-t1,t3-t2,
        (t3-t2)/repeat,t4-t3,ms()-t4);
    cleanup();return 0;
}
