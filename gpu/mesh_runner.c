/* Native Linux CLI for the same reusable offscreen resource API. */
#define _POSIX_C_SOURCE 200809L
#include "mesh_vulkan.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#ifndef CICVK_SHADER_HEADER
#error "Build with validated SPIR-V shader header"
#endif
#include CICVK_SHADER_HEADER
#ifndef CICVK_MATERIAL
#define CICVK_MATERIAL 0
#endif

static const char *usage="usage: renderer [--allow-software] [--device N] [--repeat N] [--draw-range FIRST COUNT ...] [--texture INPUT.tex (material only)] INPUT.mesh NEW_OUTPUT.ppm WIDTH HEIGHT, or --list";
static CicVkMesh *mesh;
static void *vertices;
static uint32_t *indices;
static uint8_t *rgba,*rgb,*texture;
static void cleanup(void){
    cicvk_destroy(mesh);mesh=NULL;
    free(vertices);free(indices);free(rgba);free(rgb);free(texture);
}
static void die(const char *s){
    fprintf(stderr,"cicada-vk-mesh: %s\n",s);cleanup();exit(2);
}
static uint32_t number(const char *s,uint32_t max){
    if(!s||!*s)die("invalid unsigned number");
    for(const char *p=s;*p;p++)if(*p<'0'||*p>'9')die("invalid unsigned number");
    char *end;errno=0;uintmax_t n=strtoumax(s,&end,10);
    if(errno||*end||n>max)die("number out of range");
    return (uint32_t)n;
}
static double ms(void){
    struct timespec t;if(clock_gettime(CLOCK_MONOTONIC,&t))die("clock unavailable");
    return 1e3*t.tv_sec+1e-6*t.tv_nsec;
}
static void json_string(const char *s){
    putchar('"');for(const unsigned char *p=(const unsigned char*)s;*p;p++){
        if(*p=='"'||*p=='\\')printf("\\%c",*p);
        else if(*p<32)printf("\\u%04x",*p);else putchar(*p);
    }putchar('"');
}
static void device(const CicVkDevice *d){
    printf("{\"index\":%u,\"name\":",d->index);json_string(d->name);
    printf(",\"type\":\"%s\",\"hardware_class\":%s,\"eligible\":%s,\"shader_int64\":%s,\"shader_float64\":%s,\"vendor_id\":%u,\"device_id\":%u}",
       d->type,d->hardware_class?"true":"false",d->eligible?"true":"false",
       d->shader_int64?"true":"false",d->shader_float64?"true":"false",d->vendor_id,d->device_id);
}
static void list_item(const CicVkDevice *d,void *p){
    int *first=p;if(!*first)putchar(',');*first=0;device(d);
}
static void read_mesh(const char *path,uint32_t *n,uint32_t *m){
    const char *mesh_magic=CICVK_MATERIAL?"CICMAT01":"CICMESH1";
    size_t stride=CICVK_MATERIAL?sizeof(CicVkMaterialVertex):sizeof(CicVkVertex);
    int fd=open(path,O_RDONLY|O_NONBLOCK);if(fd<0)die("cannot open input mesh");
    struct stat st;uint8_t magic[8];uint32_t sizes[2];
    if(fstat(fd,&st)||!S_ISREG(st.st_mode)||st.st_size<16){close(fd);die(CICVK_MATERIAL?"input mesh must be a regular CICMAT01 file":"input mesh must be a regular CICMESH1 file");}
    FILE *f=fdopen(fd,"rb");if(!f){close(fd);die("cannot read input mesh");}
    if(fread(magic,1,8,f)!=8||memcmp(magic,mesh_magic,8)||fread(sizes,sizeof(uint32_t),2,f)!=2){fclose(f);die(CICVK_MATERIAL?"invalid CICMAT01 header":"invalid CICMESH1 header");}
    *n=sizes[0];*m=sizes[1];
    if(*n>CICVK_MAX_VERTICES||*m>CICVK_MAX_INDICES||*m%3||(*m&&!*n)||
       (uint64_t)st.st_size!=16+(uint64_t)*n*stride+(uint64_t)*m*sizeof(uint32_t)){fclose(f);die("invalid mesh counts/file length");}
    vertices=malloc((*n?*n:1)*stride);indices=malloc((*m?*m:1)*sizeof(*indices));
    if(!vertices||!indices){fclose(f);die("out of memory");}
    int bad=fread(vertices,stride,*n,f)!=*n||fread(indices,sizeof(*indices),*m,f)!=*m||
       fgetc(f)!=EOF||ferror(f);
    if(fclose(f)||bad)die("failed reading complete input mesh");
}
static void read_texture(const char *path,uint32_t *w,uint32_t *h){
    int fd=open(path,O_RDONLY|O_NONBLOCK);if(fd<0)die("cannot open texture");
    struct stat st;uint8_t magic[8];uint32_t sizes[2];
    if(fstat(fd,&st)||!S_ISREG(st.st_mode)||st.st_size<16){close(fd);die("texture must be a regular CICTEX01 file");}
    FILE *f=fdopen(fd,"rb");if(!f){close(fd);die("cannot read texture");}
    if(fread(magic,1,8,f)!=8||memcmp(magic,"CICTEX01",8)||fread(sizes,sizeof(uint32_t),2,f)!=2){
        fclose(f);die("invalid CICTEX01 header");
    }
    *w=sizes[0];*h=sizes[1];
    if(!*w||!*h||*w>CICVK_MAX_DIMENSION||*h>CICVK_MAX_DIMENSION||
        (uint64_t)st.st_size!=16+(uint64_t)(*w)*(*h)*4){fclose(f);die("invalid texture dimensions/file length");}
    size_t bytes=(size_t)(*w)*(*h)*4;
    texture=malloc(bytes);if(!texture){fclose(f);die("out of memory");}
    int bad=fread(texture,1,bytes,f)!=bytes||fgetc(f)!=EOF||ferror(f);
    if(fclose(f)||bad)die("failed reading complete texture");
}
static int write_all(int fd,const void *p,size_t n){
    const unsigned char *s=p;
    while(n){ssize_t k=write(fd,s,n);if(k<0&&errno==EINTR)continue;if(k<=0)return -1;s+=k;n-=(size_t)k;}
    return 0;
}
static void write_ppm(const char *name,uint32_t w,uint32_t h){
    uint32_t n=w*h;
    for(uint32_t i=0;i<n;i++)memcpy(rgb+3*i,rgba+4*i,3);
    char header[80];int len=snprintf(header,sizeof(header),"P6\n%u %u\n255\n",w,h);
    int fd=open(name,O_WRONLY|O_CREAT|O_EXCL,0600);
    if(fd<0)die("cannot exclusively create output; never overwrite a file");
    int bad=write_all(fd,header,(size_t)len)||write_all(fd,rgb,(size_t)n*3);
    if(close(fd)||bad){unlink(name);die("failed writing complete PPM");}
}
int main(int argc,char **argv){
    const uint16_t endian=1;
    if(*(const uint8_t*)&endian!=1)die("little-endian host required");
    CicVkMaterialConfig mc={.mesh={.width=1,.height=1,.device_index=-1,.shader_int64=CICVK_SHADER_INT64,.shader_float64=CICVK_SHADER_FLOAT64},.texture_width=1,.texture_height=1};
    CicVkConfig *c=&mc.mesh;
    char error[CICVK_ERROR_SIZE];
    if(argc==2&&!strcmp(argv[1],"--list")){
        int first=1;fputs("[",stdout);
        if(CICVK_MATERIAL?cicvk_list_material(&mc,list_item,&first,error):cicvk_list(c,list_item,&first,error))die(error);
        puts("]");return 0;
    }
    uint32_t repeat=1,nranges=0;int i=1;CicVkDrawRange ranges[CICVK_MAX_DRAW_RANGES];const char *texture_path=NULL;
    while(i<argc&&!strncmp(argv[i],"--",2)){
        if(!strcmp(argv[i],"--allow-software")){c->allow_software=1;i++;}
        else if(!strcmp(argv[i],"--device")&&i+1<argc){c->device_index=(int)number(argv[i+1],INT_MAX);i+=2;}
        else if(!strcmp(argv[i],"--repeat")&&i+1<argc){repeat=number(argv[i+1],1000);if(!repeat)die("repeat must be positive");i+=2;}
        else if(!strcmp(argv[i],"--texture")&&i+1<argc&&CICVK_MATERIAL&&!texture_path){texture_path=argv[i+1];i+=2;}
        else if(!strcmp(argv[i],"--draw-range")&&i+2<argc&&nranges<CICVK_MAX_DRAW_RANGES){
            ranges[nranges++]=(CicVkDrawRange){number(argv[i+1],CICVK_MAX_INDICES),number(argv[i+2],CICVK_MAX_INDICES)};i+=3;
        }else die(usage);
    }
    if(argc-i!=4||(CICVK_MATERIAL&&!texture_path))die(usage);
    const char *input=argv[i],*output=argv[i+1];
    c->width=number(argv[i+2],CICVK_MAX_DIMENSION);c->height=number(argv[i+3],CICVK_MAX_DIMENSION);
    if(!c->width||!c->height)die("dimensions must be positive");
    struct stat st;
    if(!lstat(output,&st)||errno!=ENOENT)die("output exists or is unavailable; never overwrite a file");
    read_mesh(input,&c->vertex_capacity,&c->index_capacity);
    if(CICVK_MATERIAL)read_texture(texture_path,&mc.texture_width,&mc.texture_height);
    if(!nranges)ranges[nranges++]=(CicVkDrawRange){0,c->index_capacity};
    uint32_t calls=0;
    for(uint32_t j=0;j<nranges;j++){
        uint32_t first=ranges[j].first_index,k=ranges[j].index_count;
        if(first%3||k%3||first>c->index_capacity||k>c->index_capacity-first)die("draw range outside uploaded triangle list");
        calls+=k!=0;
    }
    uint32_t pixels=c->width*c->height;
    rgba=malloc((size_t)pixels*4);rgb=malloc((size_t)pixels*3);
    if(!rgba||!rgb)die("out of memory");
    double t0=ms();
    mesh=CICVK_MATERIAL?
        cicvk_create_material(&mc,cicvk_vertex_spv,sizeof(cicvk_vertex_spv),cicvk_fragment_spv,sizeof(cicvk_fragment_spv),error):
        cicvk_create(c,cicvk_vertex_spv,sizeof(cicvk_vertex_spv),cicvk_fragment_spv,sizeof(cicvk_fragment_spv),error);
    if(!mesh)die(error);
    double t1=ms();
    if(CICVK_MATERIAL?cicvk_upload_material(mesh,vertices,c->vertex_capacity,indices,c->index_capacity):
        cicvk_upload(mesh,vertices,c->vertex_capacity,indices,c->index_capacity))die(cicvk_error(mesh));
    double tx=ms();
    if(CICVK_MATERIAL&&cicvk_upload_texture(mesh,texture,(size_t)mc.texture_width*mc.texture_height*4))die(cicvk_error(mesh));
    double t2=ms();
    for(uint32_t r=0;r<repeat;r++)if(cicvk_draw_ranges(mesh,0x101620ffu,ranges,nranges))die(cicvk_error(mesh));
    double t3=ms();if(cicvk_read(mesh,rgba,(size_t)pixels*4,NULL,0))die(cicvk_error(mesh));
    double t4=ms();write_ppm(output,c->width,c->height);
    printf("{\"adapter\":");device(cicvk_device(mesh));
    if(CICVK_MATERIAL)printf(",\"material\":true,\"texture_width\":%u,\"texture_height\":%u,\"texture_upload_copy_wait_ms\":%.6f",mc.texture_width,mc.texture_height,t2-tx);
    printf(",\"draw_ranges\":%u,\"indexed_draw_commands_per_frame\":%u",nranges,calls);
    printf(",\"shader_int64_enabled\":%s,\"shader_float64_enabled\":%s,\"vertices\":%u,\"indices\":%u,\"width\":%u,\"height\":%u,\"draws\":%u,"
           "\"device_pipeline_buffer_setup_ms\":%.6f,\"host_upload_ms\":%.6f,\"draw_copy_wait_total_ms\":%.6f,\"draw_copy_wait_mean_ms\":%.6f,\"host_readback_ms\":%.6f,\"file_write_ms\":%.6f}\n",
        c->shader_int64?"true":"false",c->shader_float64?"true":"false",c->vertex_capacity,c->index_capacity,c->width,c->height,repeat,
        t1-t0,tx-t1,t3-t2,(t3-t2)/repeat,t4-t3,ms()-t4);
    cleanup();return 0;
}
