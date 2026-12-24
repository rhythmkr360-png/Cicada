#include "image_vulkan.h"
#include <vulkan/vulkan.h>
#include <float.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

_Static_assert(sizeof(float)==4&&FLT_RADIX==2&&FLT_MANT_DIG==24,"IEEE binary32 required");
enum { WG=64, MAX_GROUPS=65535 };
typedef struct { VkBuffer buffer; VkDeviceMemory memory; void *mapped; int coherent; } Buffer;
struct CicImage {
    CicImageConfig cfg;
    CicImageDevice info;
    char error[CICIMAGE_ERROR_SIZE];
    int uploaded, poisoned, has_frame;
    uint32_t family, group_limit, frame_pixels;
    VkInstance instance; VkPhysicalDevice physical; VkDevice device; VkQueue queue;
    VkPhysicalDeviceMemoryProperties memory;
    VkShaderModule shader; VkDescriptorSetLayout setlayout;
    VkPipelineLayout layout; VkPipeline pipeline; VkDescriptorPool descriptors; VkDescriptorSet ds;
    VkCommandPool pool; VkCommandBuffer cmd; VkFence fence;
    Buffer scene,output;
};
static int errorf(char *e,const char *fmt,...){
    if(e){va_list a;va_start(a,fmt);vsnprintf(e,CICIMAGE_ERROR_SIZE,fmt,a);va_end(a);}
    return -1;
}
static int vkerror(char *e,VkResult r,const char *op){return r==VK_SUCCESS?0:errorf(e,"%s: VkResult %d",op,(int)r);}
#define TRY(e,call) do {if(vkerror((e),(call),#call))goto fail;}while(0)
#define MTRY(call) TRY(m->error,call)
static int config_ok(const CicImageConfig *c,char *e){
    if(!c||!c->pixel_capacity||c->pixel_capacity>CICIMAGE_MAX_PIXELS||c->scene_count>CICIMAGE_MAX_SCENE||
       c->device_index < -1||(c->allow_software!=0&&c->allow_software!=1)||
       (c->shader_int64!=0&&c->shader_int64!=1)||(c->shader_float64!=0&&c->shader_float64!=1))
        return errorf(e,"invalid image capacity, scene count or device/features");
    const uint16_t endian=1;
    if(*(const uint8_t*)&endian!=1)return errorf(e,"little-endian host required");
    return 0;
}
static const char *kind(VkPhysicalDeviceType t){
    switch(t){
    case VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU:return "discrete_gpu";
    case VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU:return "integrated_gpu";
    case VK_PHYSICAL_DEVICE_TYPE_CPU:return "cpu";
    case VK_PHYSICAL_DEVICE_TYPE_VIRTUAL_GPU:return "virtual_gpu";
    default:return "other";
    }
}
static int instance_new(VkInstance *out,char *e){
    VkApplicationInfo ai={.sType=VK_STRUCTURE_TYPE_APPLICATION_INFO,.pApplicationName="Cicada compute image",.apiVersion=VK_API_VERSION_1_1};
    VkInstanceCreateInfo ci={.sType=VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,.pApplicationInfo=&ai};
    return vkerror(e,vkCreateInstance(&ci,NULL,out),"vkCreateInstance");
}
static uint32_t scene_bytes(const CicImageConfig *c){return 4u*(c->scene_count?c->scene_count:1u);}
static int inspect(VkPhysicalDevice p,uint32_t index,const CicImageConfig *c,CicImageDevice *info,
                   uint32_t *family,uint32_t *limit,char *e){
    VkPhysicalDeviceProperties prop;VkPhysicalDeviceFeatures features;VkPhysicalDeviceMemoryProperties mem;
    vkGetPhysicalDeviceProperties(p,&prop);vkGetPhysicalDeviceFeatures(p,&features);vkGetPhysicalDeviceMemoryProperties(p,&mem);
    uint32_t n=0;vkGetPhysicalDeviceQueueFamilyProperties(p,&n,NULL);
    VkQueueFamilyProperties *qs=calloc(n?n:1,sizeof(*qs));if(!qs)return errorf(e,"out of memory enumerating queues");
    vkGetPhysicalDeviceQueueFamilyProperties(p,&n,qs);*family=UINT32_MAX;
    for(uint32_t i=0;i<n;i++)if(qs[i].queueCount&&(qs[i].queueFlags&VK_QUEUE_COMPUTE_BIT)){*family=i;break;}
    free(qs);
    int host=0;for(uint32_t i=0;i<mem.memoryTypeCount;i++)host|=!!(mem.memoryTypes[i].propertyFlags&VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT);
    int hw=prop.deviceType==VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU||prop.deviceType==VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU;
    *info=(CicImageDevice){.index=index,.vendor_id=prop.vendorID,.device_id=prop.deviceID,.api_version=prop.apiVersion,
        .type=kind(prop.deviceType),.hardware_class=hw,.shader_int64=features.shaderInt64,.shader_float64=features.shaderFloat64};
    snprintf(info->name,sizeof(info->name),"%s",prop.deviceName);
    VkPhysicalDeviceLimits *l=&prop.limits;
    *limit=l->maxComputeWorkGroupCount[0]<MAX_GROUPS?l->maxComputeWorkGroupCount[0]:MAX_GROUPS;
    info->eligible=prop.apiVersion>=VK_API_VERSION_1_1&&*family!=UINT32_MAX&&host&&*limit>0&&
        (!c->shader_int64||features.shaderInt64)&&(!c->shader_float64||features.shaderFloat64)&&
        l->maxComputeWorkGroupInvocations>=WG&&l->maxComputeWorkGroupSize[0]>=WG&&l->maxPushConstantsSize>=16&&
        l->maxStorageBufferRange>=scene_bytes(c)&&l->maxStorageBufferRange>=4u*c->pixel_capacity&&
        l->maxBoundDescriptorSets>=1&&l->maxPerStageDescriptorStorageBuffers>=2&&l->maxDescriptorSetStorageBuffers>=2;
    return 0;
}
static int devices(VkInstance instance,const CicImageConfig *c,CicImage *m,CicImageVisit visit,void *arg,char *e){
    uint32_t n=0;VkPhysicalDevice *ps=NULL;int best=-1;
    TRY(e,vkEnumeratePhysicalDevices(instance,&n,NULL));
    ps=calloc(n?n:1,sizeof(*ps));if(!ps){errorf(e,"out of memory enumerating adapters");goto fail;}
    if(n)TRY(e,vkEnumeratePhysicalDevices(instance,&n,ps));
    for(uint32_t i=0;i<n;i++){
        uint32_t f=UINT32_MAX,limit=0;CicImageDevice info={0};
        if(inspect(ps[i],i,c,&info,&f,&limit,e))goto fail;
        if(visit)visit(&info,arg);
        if(!m||!info.eligible||(!info.hardware_class&&!c->allow_software)||(c->device_index>=0&&(uint32_t)c->device_index!=i))continue;
        int score=info.hardware_class?2:(!strcmp(info.type,"virtual_gpu")?1:0);
        if(score>best){best=score;m->physical=ps[i];m->info=info;m->family=f;m->group_limit=limit;}
    }
    if(m&&c->device_index>=0&&(uint32_t)c->device_index>=n){errorf(e,"invalid Vulkan device index");goto fail;}
    if(m&&best<0){errorf(e,"no eligible %sVulkan 1.1 compute-image adapter%s",c->allow_software?"":"hardware-class ",
        c->allow_software?"":"; --allow-software explicitly admits software/virtual adapters");goto fail;}
    free(ps);return 0;
fail:free(ps);return -1;
}
int cicimage_list(const CicImageConfig *c,CicImageVisit visit,void *arg,char error[CICIMAGE_ERROR_SIZE]){
    if(error)*error=0;
    VkInstance instance=VK_NULL_HANDLE;
    if(config_ok(c,error)||instance_new(&instance,error))return -1;
    int r=devices(instance,c,NULL,visit,arg,error);vkDestroyInstance(instance,NULL);return r;
}
static int buffer_new(CicImage *m,Buffer *b,VkDeviceSize bytes){
    VkBufferCreateInfo bi={.sType=VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,.size=bytes,.usage=VK_BUFFER_USAGE_STORAGE_BUFFER_BIT,.sharingMode=VK_SHARING_MODE_EXCLUSIVE};
    MTRY(vkCreateBuffer(m->device,&bi,NULL,&b->buffer));
    VkMemoryRequirements req;vkGetBufferMemoryRequirements(m->device,b->buffer,&req);
    int best=-1,mt=-1;
    for(uint32_t i=0;i<m->memory.memoryTypeCount;i++){
        VkMemoryPropertyFlags f=m->memory.memoryTypes[i].propertyFlags;
        if(!(req.memoryTypeBits&(1u<<i))||!(f&VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT))continue;
        int score=((f&VK_MEMORY_PROPERTY_HOST_COHERENT_BIT)?4:0)+((f&VK_MEMORY_PROPERTY_HOST_CACHED_BIT)?2:0)+((f&VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT)?1:0);
        if(score>best){best=score;mt=(int)i;b->coherent=!!(f&VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);}
    }
    if(mt<0)return errorf(m->error,"device lacks host-visible memory suitable for compute buffers");
    VkMemoryAllocateInfo ai={.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,.allocationSize=req.size,.memoryTypeIndex=(uint32_t)mt};
    MTRY(vkAllocateMemory(m->device,&ai,NULL,&b->memory));
    MTRY(vkBindBufferMemory(m->device,b->buffer,b->memory,0));
    MTRY(vkMapMemory(m->device,b->memory,0,VK_WHOLE_SIZE,0,&b->mapped));
    memset(b->mapped,0,(size_t)bytes);
    return 0;
fail:return -1;
}
static int visibility(CicImage *m,Buffer *b,int upload){
    if(b->coherent)return 0;
    VkMappedMemoryRange r={.sType=VK_STRUCTURE_TYPE_MAPPED_MEMORY_RANGE,.memory=b->memory,.offset=0,.size=VK_WHOLE_SIZE};
    return vkerror(m->error,upload?vkFlushMappedMemoryRanges(m->device,1,&r):vkInvalidateMappedMemoryRanges(m->device,1,&r),
        upload?"vkFlushMappedMemoryRanges":"vkInvalidateMappedMemoryRanges");
}
static int setup(CicImage *m,const uint32_t *spv,size_t bytes){
    float pri=1;VkDeviceQueueCreateInfo q={.sType=VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,.queueFamilyIndex=m->family,.queueCount=1,.pQueuePriorities=&pri};
    VkPhysicalDeviceFeatures f={.shaderInt64=(VkBool32)m->cfg.shader_int64,.shaderFloat64=(VkBool32)m->cfg.shader_float64};
    VkDeviceCreateInfo d={.sType=VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,.queueCreateInfoCount=1,.pQueueCreateInfos=&q,.pEnabledFeatures=&f};
    MTRY(vkCreateDevice(m->physical,&d,NULL,&m->device));vkGetDeviceQueue(m->device,m->family,0,&m->queue);
    vkGetPhysicalDeviceMemoryProperties(m->physical,&m->memory);
    if(buffer_new(m,&m->scene,scene_bytes(&m->cfg))||buffer_new(m,&m->output,4u*m->cfg.pixel_capacity)||
       visibility(m,&m->scene,1)||visibility(m,&m->output,1))return -1;
    VkShaderModuleCreateInfo sh={.sType=VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,.codeSize=bytes,.pCode=spv};
    MTRY(vkCreateShaderModule(m->device,&sh,NULL,&m->shader));
    VkDescriptorSetLayoutBinding bindings[2];
    for(uint32_t i=0;i<2;i++)bindings[i]=(VkDescriptorSetLayoutBinding){.binding=i,.descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,.descriptorCount=1,.stageFlags=VK_SHADER_STAGE_COMPUTE_BIT};
    VkDescriptorSetLayoutCreateInfo sl={.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO,.bindingCount=2,.pBindings=bindings};
    MTRY(vkCreateDescriptorSetLayout(m->device,&sl,NULL,&m->setlayout));
    VkPushConstantRange pc={.stageFlags=VK_SHADER_STAGE_COMPUTE_BIT,.offset=0,.size=16};
    VkPipelineLayoutCreateInfo li={.sType=VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO,.setLayoutCount=1,.pSetLayouts=&m->setlayout,.pushConstantRangeCount=1,.pPushConstantRanges=&pc};
    MTRY(vkCreatePipelineLayout(m->device,&li,NULL,&m->layout));
    VkComputePipelineCreateInfo pi={.sType=VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO,
        .stage={.sType=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,.stage=VK_SHADER_STAGE_COMPUTE_BIT,.module=m->shader,.pName="main"},.layout=m->layout};
    MTRY(vkCreateComputePipelines(m->device,VK_NULL_HANDLE,1,&pi,NULL,&m->pipeline));
    VkDescriptorPoolSize ps={VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,2};
    VkDescriptorPoolCreateInfo dp={.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO,.maxSets=1,.poolSizeCount=1,.pPoolSizes=&ps};
    MTRY(vkCreateDescriptorPool(m->device,&dp,NULL,&m->descriptors));
    VkDescriptorSetAllocateInfo ds={.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,.descriptorPool=m->descriptors,.descriptorSetCount=1,.pSetLayouts=&m->setlayout};
    MTRY(vkAllocateDescriptorSets(m->device,&ds,&m->ds));
    VkDescriptorBufferInfo info[2]={{m->scene.buffer,0,scene_bytes(&m->cfg)},{m->output.buffer,0,4u*m->cfg.pixel_capacity}};
    VkWriteDescriptorSet wr[2];
    for(uint32_t i=0;i<2;i++)wr[i]=(VkWriteDescriptorSet){.sType=VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,.dstSet=m->ds,.dstBinding=i,
        .descriptorCount=1,.descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,.pBufferInfo=&info[i]};
    vkUpdateDescriptorSets(m->device,2,wr,0,NULL);
    VkCommandPoolCreateInfo cp={.sType=VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,.flags=VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT,.queueFamilyIndex=m->family};
    MTRY(vkCreateCommandPool(m->device,&cp,NULL,&m->pool));
    VkCommandBufferAllocateInfo ca={.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,.commandPool=m->pool,.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY,.commandBufferCount=1};
    MTRY(vkAllocateCommandBuffers(m->device,&ca,&m->cmd));
    VkFenceCreateInfo fi={.sType=VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};MTRY(vkCreateFence(m->device,&fi,NULL,&m->fence));
    return 0;
fail:return -1;
}
CicImage *cicimage_create(const CicImageConfig *c,const uint32_t *spv,size_t bytes,char error[CICIMAGE_ERROR_SIZE]){
    if(error)*error=0;
    if(config_ok(c,error))return NULL;
    if(!spv||bytes<20||bytes%4||bytes>16*1024*1024||spv[0]!=0x07230203){errorf(error,"invalid SPIR-V header/size; trusted offline validation required");return NULL;}
    CicImage *m=calloc(1,sizeof(*m));if(!m){errorf(error,"out of memory");return NULL;}
    m->cfg=*c;
    if(instance_new(&m->instance,m->error)||devices(m->instance,c,m,NULL,NULL,m->error)||setup(m,spv,bytes)){
        errorf(error,"%s",m->error);cicimage_destroy(m);return NULL;
    }
    return m;
}
const CicImageDevice *cicimage_device(const CicImage *m){return m?&m->info:NULL;}
const char *cicimage_error(const CicImage *m){return m?m->error:"null context";}
static int ready(CicImage *m){
    if(!m)return -1;
    if(m->poisoned)return errorf(m->error,"context unusable after Vulkan failure; destroy it");
    *m->error=0;return 0;
}
int cicimage_upload(CicImage *m,const float *scene,uint32_t n){
    if(ready(m))return -1;
    if(n!=m->cfg.scene_count||(n&&!scene))return errorf(m->error,"scene count must match compiled shader");
    for(uint32_t i=0;i<n;i++)if(!isfinite(scene[i]))return errorf(m->error,"scene values must be finite");
    if(n)memcpy(m->scene.mapped,scene,4u*n);
    if(visibility(m,&m->scene,1)){m->poisoned=1;return -1;}
    m->uploaded=1;return 0;
}
static void barrier(CicImage *m,VkPipelineStageFlags s,VkPipelineStageFlags d,VkAccessFlags sa,VkAccessFlags da){
    VkMemoryBarrier b={.sType=VK_STRUCTURE_TYPE_MEMORY_BARRIER,.srcAccessMask=sa,.dstAccessMask=da};
    vkCmdPipelineBarrier(m->cmd,s,d,0,1,&b,0,NULL,0,NULL);
}
int cicimage_dispatch(CicImage *m,uint32_t w,uint32_t h,uint32_t *commands){
    if(ready(m))return -1;
    if(!w||!h||w>CICIMAGE_MAX_DIMENSION||h>CICIMAGE_MAX_DIMENSION||
       (uint64_t)w*h>m->cfg.pixel_capacity)return errorf(m->error,"image dimensions exceed context capacity");
    if(!m->uploaded)return errorf(m->error,"upload the complete scene before dispatch");
    uint32_t pixels=w*h,calls=0;
    m->has_frame=0;
    MTRY(vkResetCommandBuffer(m->cmd,0));MTRY(vkResetFences(m->device,1,&m->fence));
    VkCommandBufferBeginInfo cb={.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,.flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT};
    MTRY(vkBeginCommandBuffer(m->cmd,&cb));
    barrier(m,VK_PIPELINE_STAGE_HOST_BIT|VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
        VK_ACCESS_HOST_WRITE_BIT|VK_ACCESS_SHADER_WRITE_BIT,VK_ACCESS_SHADER_READ_BIT|VK_ACCESS_SHADER_WRITE_BIT);
    vkCmdBindPipeline(m->cmd,VK_PIPELINE_BIND_POINT_COMPUTE,m->pipeline);
    vkCmdBindDescriptorSets(m->cmd,VK_PIPELINE_BIND_POINT_COMPUTE,m->layout,0,1,&m->ds,0,NULL);
    for(uint32_t base=0;base<pixels;){
        uint32_t groups=(pixels-base+WG-1)/WG;if(groups>m->group_limit)groups=m->group_limit;
        uint32_t pc[4]={w,h,m->cfg.scene_count,base};
        vkCmdPushConstants(m->cmd,m->layout,VK_SHADER_STAGE_COMPUTE_BIT,0,sizeof(pc),pc);
        vkCmdDispatch(m->cmd,groups,1,1);calls++;
        base+=groups*WG;
        if(base<pixels)barrier(m,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_ACCESS_SHADER_WRITE_BIT,VK_ACCESS_SHADER_WRITE_BIT);
    }
    barrier(m,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,VK_PIPELINE_STAGE_HOST_BIT,VK_ACCESS_SHADER_WRITE_BIT,VK_ACCESS_HOST_READ_BIT);
    MTRY(vkEndCommandBuffer(m->cmd));
    VkSubmitInfo si={.sType=VK_STRUCTURE_TYPE_SUBMIT_INFO,.commandBufferCount=1,.pCommandBuffers=&m->cmd};
    MTRY(vkQueueSubmit(m->queue,1,&si,m->fence));MTRY(vkWaitForFences(m->device,1,&m->fence,VK_TRUE,UINT64_MAX));
    m->frame_pixels=pixels;m->has_frame=1;if(commands)*commands=calls;
    return 0;
fail:m->poisoned=1;return -1;
}
int cicimage_read(CicImage *m,uint8_t *rgba,size_t bytes){
    if(ready(m))return -1;
    if(!m->has_frame)return errorf(m->error,"no successful dispatch to read");
    if(!rgba||bytes!=4u*m->frame_pixels)return errorf(m->error,"readback byte length must exactly match frame");
    if(visibility(m,&m->output,0)){m->poisoned=1;return -1;}
    memcpy(rgba,m->output.mapped,bytes);return 0;
}
static void buffer_destroy(CicImage *m,Buffer *b){
    if(b->mapped)vkUnmapMemory(m->device,b->memory);
    if(b->buffer)vkDestroyBuffer(m->device,b->buffer,NULL);
    if(b->memory)vkFreeMemory(m->device,b->memory,NULL);
}
void cicimage_destroy(CicImage *m){
    if(!m)return;
    if(m->device){
        (void)vkDeviceWaitIdle(m->device);
        if(m->fence)vkDestroyFence(m->device,m->fence,NULL);
        if(m->pool)vkDestroyCommandPool(m->device,m->pool,NULL);
        if(m->pipeline)vkDestroyPipeline(m->device,m->pipeline,NULL);
        if(m->layout)vkDestroyPipelineLayout(m->device,m->layout,NULL);
        if(m->descriptors)vkDestroyDescriptorPool(m->device,m->descriptors,NULL);
        if(m->setlayout)vkDestroyDescriptorSetLayout(m->device,m->setlayout,NULL);
        if(m->shader)vkDestroyShaderModule(m->device,m->shader,NULL);
        buffer_destroy(m,&m->scene);buffer_destroy(m,&m->output);
        vkDestroyDevice(m->device,NULL);
    }
    if(m->instance)vkDestroyInstance(m->instance,NULL);
    free(m);
}
