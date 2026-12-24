/* Generic, synchronous host for one validated, Niral-generated x23 compute kernel.
 * Compile with -DNIRAL_KERNEL_HEADER='"kernel.h"' and -lvulkan. No runtime
 * shader input, hidden CPU fallback, window system, Python or shader compiler.
 * This host consumes only the embedded fixed-ABI kernel.
 */
#define _POSIX_C_SOURCE 200809L
#include <vulkan/vulkan.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#ifndef NIRAL_KERNEL_HEADER
#error "Provide the header built with niral.py gpu-kernel --format header"
#endif
#include NIRAL_KERNEL_HEADER

enum { MAX_BYTES=64*1024*1024, MAX_SEEDS=64, WG=64 };
typedef struct { VkBuffer buf; VkDeviceMemory mem; void* map; int coherent; } Buf;
typedef struct {
    VkInstance inst; VkPhysicalDevice pd; VkPhysicalDeviceProperties prop;
    VkDevice dev; VkQueue q; uint32_t family;
    VkShaderModule shader; VkDescriptorSetLayout setlayout; VkPipelineLayout playout; VkPipeline pipeline;
    VkDescriptorPool dp; VkDescriptorSet ds; VkCommandPool cp; VkCommandBuffer cmd; VkFence fence; Buf src,dst;
} App;
static App g;
static void cleanup(void);
static void die(const char* fmt,...){
    va_list ap; va_start(ap,fmt); fputs("niral-vk: ",stderr); vfprintf(stderr,fmt,ap); va_end(ap); fputc('\n',stderr); cleanup();exit(2);
}
#define VK(x) do {VkResult vr_=(x);if(vr_!=VK_SUCCESS)die("%s failed: VkResult %d",#x,(int)vr_);}while(0)
static double now_ms(void){struct timespec t;if(clock_gettime(CLOCK_MONOTONIC,&t))die("clock_gettime: %s",strerror(errno));return t.tv_sec*1e3+t.tv_nsec/1e6;}
static void json_string(const char*s){
    putchar('"');for(const unsigned char*p=(const unsigned char*)s;*p;p++){
        if(*p=='"'||*p=='\\')printf("\\%c",*p);else if(*p<32)printf("\\u%04x",*p);else putchar(*p);
    }putchar('"');
}
static const char* kind(VkPhysicalDeviceType t){
    switch(t){case VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU:return "discrete_gpu";
    case VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU:return "integrated_gpu";case VK_PHYSICAL_DEVICE_TYPE_CPU:return "cpu";
    case VK_PHYSICAL_DEVICE_TYPE_VIRTUAL_GPU:return "virtual_gpu";default:return "other";}
}
static int physical(VkPhysicalDeviceType t){return t==VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU||t==VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU;}
static int64_t parse_i64(const char*s,const char*name){
    if(!s||!*s||(*s!='-'&&(*s<'0'||*s>'9')))die("invalid %s",name);
    char *end;errno=0;intmax_t v=strtoimax(s,&end,10);
    if(errno==ERANGE||*end||end==s||v<INT64_MIN||v>INT64_MAX)die("invalid %s",name);
    return (int64_t)v;
}
static void destroy_buf(Buf*b){
    if(b->map)vkUnmapMemory(g.dev,b->mem);
    if(b->buf)vkDestroyBuffer(g.dev,b->buf,NULL);
    if(b->mem)vkFreeMemory(g.dev,b->mem,NULL);
}
static void cleanup(void){
    if(g.dev){
        (void)vkDeviceWaitIdle(g.dev);
        if(g.fence)vkDestroyFence(g.dev,g.fence,NULL);
        if(g.cp)vkDestroyCommandPool(g.dev,g.cp,NULL);
        if(g.dp)vkDestroyDescriptorPool(g.dev,g.dp,NULL);
        destroy_buf(&g.src);destroy_buf(&g.dst);
        if(g.pipeline)vkDestroyPipeline(g.dev,g.pipeline,NULL);
        if(g.playout)vkDestroyPipelineLayout(g.dev,g.playout,NULL);
        if(g.setlayout)vkDestroyDescriptorSetLayout(g.dev,g.setlayout,NULL);
        if(g.shader)vkDestroyShaderModule(g.dev,g.shader,NULL);
        vkDestroyDevice(g.dev,NULL);g.dev=VK_NULL_HANDLE;
    }
    if(g.inst){vkDestroyInstance(g.inst,NULL);g.inst=VK_NULL_HANDLE;}
}
static uint32_t family(VkPhysicalDevice p){
    uint32_t n=0;vkGetPhysicalDeviceQueueFamilyProperties(p,&n,NULL);
    VkQueueFamilyProperties*f=calloc(n?n:1,sizeof(*f));if(!f)die("out of memory");
    vkGetPhysicalDeviceQueueFamilyProperties(p,&n,f);uint32_t answer=UINT32_MAX;
    for(uint32_t i=0;i<n;i++)if(f[i].queueCount&&(f[i].queueFlags&VK_QUEUE_COMPUTE_BIT)){answer=i;break;}
    free(f);return answer;
}
static void adapter(int list,int allow_soft,int chosen,uint32_t bytes){
    VkApplicationInfo ai={.sType=VK_STRUCTURE_TYPE_APPLICATION_INFO,.pApplicationName="Niral x23",.apiVersion=VK_API_VERSION_1_1};
    VkInstanceCreateInfo ci={.sType=VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,.pApplicationInfo=&ai};
    VK(vkCreateInstance(&ci,NULL,&g.inst));
    uint32_t n=0;VK(vkEnumeratePhysicalDevices(g.inst,&n,NULL));
    VkPhysicalDevice*p=calloc(n?n:1,sizeof(*p));if(!p)die("out of memory");
    if(n)VK(vkEnumeratePhysicalDevices(g.inst,&n,p));
    if(list)printf("[");
    int best=-1;
    for(uint32_t i=0;i<n;i++){
        VkPhysicalDeviceProperties prop;VkPhysicalDeviceFeatures f;vkGetPhysicalDeviceProperties(p[i],&prop);vkGetPhysicalDeviceFeatures(p[i],&f);
        uint32_t q=family(p[i]);int hw=physical(prop.deviceType);
        int eligible=q!=UINT32_MAX&&prop.apiVersion>=VK_API_VERSION_1_1&&f.shaderInt64&&(!NIRAL_REQUIRES_FLOAT64||f.shaderFloat64)&&
            prop.limits.maxComputeWorkGroupInvocations>=WG&&prop.limits.maxComputeWorkGroupSize[0]>=WG&&
            prop.limits.maxComputeWorkGroupCount[0]>0&&prop.limits.maxPushConstantsSize>=16&&prop.limits.maxStorageBufferRange>=bytes;
        if(list){if(i)putchar(',');printf("{\"index\":%u,\"name\":",i);json_string(prop.deviceName);
            printf(",\"type\":\"%s\",\"shader_int64\":%s,\"shader_float64\":%s,\"x23_limits\":%s}",kind(prop.deviceType),f.shaderInt64?"true":"false",f.shaderFloat64?"true":"false",eligible?"true":"false");}
        if((chosen>=0&&(uint32_t)chosen!=i)||!eligible||(!hw&&!allow_soft))continue;
        int score=hw?2:prop.deviceType==VK_PHYSICAL_DEVICE_TYPE_VIRTUAL_GPU?1:0;
        if(score>best){best=score;g.pd=p[i];g.prop=prop;g.family=q;}
    }
    free(p);if(list){puts("]");return;}
    if(chosen>=0&&(uint32_t)chosen>=n)die("invalid Vulkan device index");
    if(!g.pd)die("no eligible %sVulkan 1.1 compute adapter with shaderInt64%s and required limits%s",
                 allow_soft?"":"hardware-class ",NIRAL_REQUIRES_FLOAT64?" and shaderFloat64":"",allow_soft?"":"; --allow-software explicitly permits CPU/virtual adapters");
}
static void create_pipeline(void){
    float pri=1;VkDeviceQueueCreateInfo qi={.sType=VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,.queueFamilyIndex=g.family,.queueCount=1,.pQueuePriorities=&pri};
    VkPhysicalDeviceFeatures feat={.shaderInt64=VK_TRUE,.shaderFloat64=NIRAL_REQUIRES_FLOAT64?VK_TRUE:VK_FALSE};
    VkDeviceCreateInfo di={.sType=VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,.queueCreateInfoCount=1,.pQueueCreateInfos=&qi,.pEnabledFeatures=&feat};
    VK(vkCreateDevice(g.pd,&di,NULL,&g.dev));vkGetDeviceQueue(g.dev,g.family,0,&g.q);
    VkShaderModuleCreateInfo sm={.sType=VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,.codeSize=sizeof(niral_spirv),.pCode=niral_spirv};
    VK(vkCreateShaderModule(g.dev,&sm,NULL,&g.shader));
    VkDescriptorSetLayoutBinding bindings[2];
    for(uint32_t i=0;i<2;i++)bindings[i]=(VkDescriptorSetLayoutBinding){.binding=i,.descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,.descriptorCount=1,.stageFlags=VK_SHADER_STAGE_COMPUTE_BIT};
    VkDescriptorSetLayoutCreateInfo sl={.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO,.bindingCount=2,.pBindings=bindings};
    VK(vkCreateDescriptorSetLayout(g.dev,&sl,NULL,&g.setlayout));
    VkPushConstantRange pc={.stageFlags=VK_SHADER_STAGE_COMPUTE_BIT,.offset=0,.size=16};
    VkPipelineLayoutCreateInfo li={.sType=VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO,.setLayoutCount=1,.pSetLayouts=&g.setlayout,.pushConstantRangeCount=1,.pPushConstantRanges=&pc};
    VK(vkCreatePipelineLayout(g.dev,&li,NULL,&g.playout));
    VkComputePipelineCreateInfo pi={.sType=VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO,.stage={.sType=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,.stage=VK_SHADER_STAGE_COMPUTE_BIT,.module=g.shader,.pName="main"},.layout=g.playout};
    VK(vkCreateComputePipelines(g.dev,VK_NULL_HANDLE,1,&pi,NULL,&g.pipeline));
}
static void create_buf(Buf*b,uint32_t bytes){
    VkBufferCreateInfo bi={.sType=VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,.size=bytes,.usage=VK_BUFFER_USAGE_STORAGE_BUFFER_BIT,.sharingMode=VK_SHARING_MODE_EXCLUSIVE};
    VK(vkCreateBuffer(g.dev,&bi,NULL,&b->buf));
    VkMemoryRequirements mr;vkGetBufferMemoryRequirements(g.dev,b->buf,&mr);
    VkPhysicalDeviceMemoryProperties mp;vkGetPhysicalDeviceMemoryProperties(g.pd,&mp);
    int best=-1,mt=-1;
    for(uint32_t i=0;i<mp.memoryTypeCount;i++){
        VkMemoryPropertyFlags f=mp.memoryTypes[i].propertyFlags;
        if(!(mr.memoryTypeBits&(1u<<i))||!(f&VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT))continue;
        int score=((f&VK_MEMORY_PROPERTY_HOST_COHERENT_BIT)?2:0)+((f&VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT)?1:0);
        if(score>best){best=score;mt=(int)i;b->coherent=!!(f&VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);}
    }
    if(mt<0)die("device lacks host-visible storage memory for this prototype");
    VkMemoryAllocateInfo mi={.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,.allocationSize=mr.size,.memoryTypeIndex=(uint32_t)mt};
    VK(vkAllocateMemory(g.dev,&mi,NULL,&b->mem));VK(vkBindBufferMemory(g.dev,b->buf,b->mem,0));VK(vkMapMemory(g.dev,b->mem,0,VK_WHOLE_SIZE,0,&b->map));
}
static void visibility(Buf*b,int upload){
    if(b->coherent)return;
    VkMappedMemoryRange range={.sType=VK_STRUCTURE_TYPE_MAPPED_MEMORY_RANGE,.memory=b->mem,.offset=0,.size=VK_WHOLE_SIZE};
    if(upload){VK(vkFlushMappedMemoryRanges(g.dev,1,&range));}else{VK(vkInvalidateMappedMemoryRanges(g.dev,1,&range));}
}
static void setup_job(uint32_t bytes){
    create_buf(&g.src,bytes);create_buf(&g.dst,bytes);
    VkDescriptorPoolSize size={VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,2};
    VkDescriptorPoolCreateInfo pi={.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO,.maxSets=1,.poolSizeCount=1,.pPoolSizes=&size};
    VK(vkCreateDescriptorPool(g.dev,&pi,NULL,&g.dp));
    VkDescriptorSetAllocateInfo ai={.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,.descriptorPool=g.dp,.descriptorSetCount=1,.pSetLayouts=&g.setlayout};
    VK(vkAllocateDescriptorSets(g.dev,&ai,&g.ds));VkDescriptorBufferInfo info[2]={{g.src.buf,0,bytes},{g.dst.buf,0,bytes}};VkWriteDescriptorSet writes[2];
    for(uint32_t i=0;i<2;i++)writes[i]=(VkWriteDescriptorSet){.sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,.dstSet=g.ds,.dstBinding=i,.descriptorCount=1,.descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,.pBufferInfo=&info[i]};
    vkUpdateDescriptorSets(g.dev,2,writes,0,NULL);
    VkCommandPoolCreateInfo cp={.sType=VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,.flags=VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT,.queueFamilyIndex=g.family};
    VK(vkCreateCommandPool(g.dev,&cp,NULL,&g.cp));VkCommandBufferAllocateInfo ca={.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,.commandPool=g.cp,.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY,.commandBufferCount=1};
    VK(vkAllocateCommandBuffers(g.dev,&ca,&g.cmd));VkFenceCreateInfo fi={.sType=VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};VK(vkCreateFence(g.dev,&fi,NULL,&g.fence));
}
static void barrier(VkPipelineStageFlags a,VkPipelineStageFlags b,VkAccessFlags aa,VkAccessFlags bb){
    VkMemoryBarrier mb={.sType=VK_STRUCTURE_TYPE_MEMORY_BARRIER,.srcAccessMask=aa,.dstAccessMask=bb};
    vkCmdPipelineBarrier(g.cmd,a,b,0,1,&mb,0,NULL,0,NULL);
}
static uint32_t dispatch(uint32_t n,uint64_t seed,int first,int last){
    VK(vkResetCommandBuffer(g.cmd,0));VK(vkResetFences(g.dev,1,&g.fence));
    VkCommandBufferBeginInfo bi={.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,.flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT};
    VK(vkBeginCommandBuffer(g.cmd,&bi));
    if(first)barrier(VK_PIPELINE_STAGE_HOST_BIT,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_ACCESS_HOST_WRITE_BIT,VK_ACCESS_SHADER_READ_BIT);
    else barrier(VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_ACCESS_SHADER_WRITE_BIT,VK_ACCESS_SHADER_WRITE_BIT);
    vkCmdBindPipeline(g.cmd,VK_PIPELINE_BIND_POINT_COMPUTE,g.pipeline);vkCmdBindDescriptorSets(g.cmd,VK_PIPELINE_BIND_POINT_COMPUTE,g.playout,0,1,&g.ds,0,NULL);
    uint32_t calls=0,limit=g.prop.limits.maxComputeWorkGroupCount[0];if(limit>65535u)limit=65535u;
    for(uint32_t base=0;base<n;){
        uint32_t groups=(n-base+WG-1)/WG;if(groups>limit)groups=limit;
        uint32_t pc[4]={n,(uint32_t)seed,(uint32_t)(seed>>32),base};
        vkCmdPushConstants(g.cmd,g.playout,VK_SHADER_STAGE_COMPUTE_BIT,0,sizeof(pc),pc);
        vkCmdDispatch(g.cmd,groups,1,1);base+=groups*WG;calls++;
    }
    if(last)barrier(VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_HOST_BIT,VK_ACCESS_SHADER_WRITE_BIT,VK_ACCESS_HOST_READ_BIT);
    VK(vkEndCommandBuffer(g.cmd));VkSubmitInfo si={.sType=VK_STRUCTURE_TYPE_SUBMIT_INFO,.commandBufferCount=1,.pCommandBuffers=&g.cmd};
    VK(vkQueueSubmit(g.q,1,&si,g.fence));VK(vkWaitForFences(g.dev,1,&g.fence,VK_TRUE,UINT64_MAX));return calls;
}
typedef struct {struct stat st;unsigned char *data;size_t len;} Bytes;
static Bytes read_bytes(const char*path,uint32_t prefix,int full){
    Bytes b={0};int fd=open(path,O_RDONLY|O_NONBLOCK);if(fd<0)die("cannot open %s: %s",path,strerror(errno));
    if(fstat(fd,&b.st)||!S_ISREG(b.st.st_mode)||b.st.st_size<0||b.st.st_size>MAX_BYTES)die("buffer must be a regular file of at most 64 MiB");
    b.len=(size_t)b.st.st_size;if(b.len<prefix)die("%s buffer too short",full?"output":"input");
    FILE*f=fdopen(fd,"rb");if(!f)die("cannot read buffer stream");
    size_t need=full?b.len:prefix;b.data=malloc(need?need:1);if(!b.data)die("out of memory");
    if(fread(b.data,1,need,f)!=need||fclose(f))die("failed to read buffer");
    return b;
}
static void result_file(const char*path,const unsigned char*data,size_t n){
    int fd=open(path,O_WRONLY|O_CREAT|O_EXCL,0600);if(fd<0)die("cannot exclusively create output: %s",strerror(errno));
    /* On I/O failure never leave a partially written normal result file. */
    size_t i=0;while(i<n){ssize_t k=write(fd,data+i,n-i);if(k<0&&errno==EINTR)continue;if(k<=0){close(fd);unlink(path);die("output write failed");}i+=(size_t)k;}
    if(close(fd)){unlink(path);die("output close failed");}
}
int main(int argc,char**argv){
    /* Destroy all API objects before library/layer exit handlers run. */
    const uint16_t endian=1;
    if(*(const unsigned char*)&endian!=1)die("little-endian host is required");
    if(argc==2&&!strcmp(argv[1],"--list")){adapter(1,1,-1,4);cleanup();return 0;}
    int i=1,soft=0,chosen=-1;const char*initial=NULL;
    while(i<argc&&argv[i][0]=='-'&&argv[i][1]=='-'){
        if(!strcmp(argv[i],"--allow-software")){soft=1;i++;}
        else if(!strcmp(argv[i],"--device")&&i+1<argc){int64_t v=parse_i64(argv[i+1],"device");if(v<0||v>INT_MAX)die("invalid device");chosen=(int)v;i+=2;}
        else if(!strcmp(argv[i],"--initial")&&i+1<argc){initial=argv[i+1];i+=2;}else die("unknown or incomplete option: %s",argv[i]);
    }
    if(argc-i<4||argc-i>3+MAX_SEEDS)die("usage: runner [--allow-software] [--device N] [--initial BUFFER] INPUT NEW_OUTPUT COUNT SEED [SEED ...], or --list");
    const char*input=argv[i++],*name=argv[i++];int64_t count=parse_i64(argv[i++],"count");
    if(count<0||count>MAX_BYTES/4)die("parallel count out of range");
    uint32_t n=(uint32_t)count,bytes=4*n;size_t nr=(size_t)(argc-i);uint64_t seeds[MAX_SEEDS];double ms[MAX_SEEDS]={0};
    for(size_t k=0;k<nr;k++)seeds[k]=(uint64_t)parse_i64(argv[i+k],"seed");
    struct stat st;if(lstat(name,&st)==0||errno!=ENOENT)die("result path exists or is unavailable; never overwrite a buffer");
    Bytes src=read_bytes(input,bytes,0),dst={0};
    if(initial){dst=read_bytes(initial,bytes,1);if(src.st.st_dev==dst.st.st_dev&&src.st.st_ino==dst.st.st_ino)die("input and output template must be distinct");}
    else{dst.len=bytes;dst.data=malloc(bytes?bytes:1);if(!dst.data)die("out of memory");}
    double t0=now_ms();adapter(0,soft,chosen,bytes?bytes:4);create_pipeline();double t1=now_ms();
    if(n)setup_job(bytes);
    double t2=now_ms();
    if(n){memcpy(g.src.map,src.data,bytes);visibility(&g.src,1);}double t3=now_ms();
    uint32_t calls=0;
    if(n)for(size_t j=0;j<nr;j++){double t=now_ms();calls+=dispatch(n,seeds[j],j==0,j+1==nr);ms[j]=now_ms()-t;}
    double t4=now_ms();if(n){visibility(&g.dst,0);memcpy(dst.data,g.dst.map,bytes);}double t5=now_ms();
    result_file(name,dst.data,dst.len);
    printf("{\"kernel\":%d,\"device\":",NIRAL_KERNEL_ID);json_string(g.prop.deviceName);
    printf(",\"device_type\":\"%s\",\"hardware_class\":%s,\"shader_int64\":true,\"shader_float64_enabled\":%s,\"vendor_id\":%u,\"device_id\":%u,\"count\":%u,\"vk_dispatch_commands\":%u,",
           kind(g.prop.deviceType),physical(g.prop.deviceType)?"true":"false",NIRAL_REQUIRES_FLOAT64?"true":"false",g.prop.vendorID,g.prop.deviceID,n,calls);
    printf("\"device_pipeline_setup_ms\":%.6f,\"buffer_setup_ms\":%.6f,\"host_upload_ms\":%.6f,\"record_submit_wait_ms\":[",t1-t0,t2-t1,t3-t2);
    for(size_t j=0;j<nr;j++)printf("%s%.6f",j?",":"",ms[j]);
    printf("],\"host_readback_ms\":%.6f,\"file_write_ms\":%.6f}\n",t5-t4,now_ms()-t5);
    free(src.data);free(dst.data);cleanup();return 0;
}
