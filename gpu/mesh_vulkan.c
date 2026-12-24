/* General offscreen graphics resources. No window or runtime shader compiler. */
#include "mesh_vulkan.h"
#include <vulkan/vulkan.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

_Static_assert(sizeof(float)==4 && sizeof(CicVkVertex)==24, "binary32 mesh layout");
typedef struct { VkBuffer buffer; VkDeviceMemory memory; void *mapped; int coherent; } Buffer;
typedef struct { VkImage image; VkDeviceMemory memory; VkImageView view; } Image;
struct CicVkMesh {
    CicVkConfig cfg;
    CicVkDevice info;
    char error[CICVK_ERROR_SIZE];
    int poisoned, uploaded, has_frame;
    uint32_t index_count, queue_family, pixels;
    VkInstance instance; VkPhysicalDevice physical; VkDevice device; VkQueue queue;
    VkPhysicalDeviceMemoryProperties memory;
    Buffer vertices, indices, rgba, depth;
    Image color_image, depth_image;
    VkShaderModule vs, fs;
    VkRenderPass render_pass; VkFramebuffer framebuffer;
    VkPipelineLayout layout; VkPipeline pipeline;
    VkCommandPool pool; VkCommandBuffer cmd; VkFence fence;
};

static int errorf(char *e,const char *fmt,...){
    if(e){va_list args;va_start(args,fmt);vsnprintf(e,CICVK_ERROR_SIZE,fmt,args);va_end(args);}
    return -1;
}
static int vkresult(char *e,VkResult result,const char *op){
    return result==VK_SUCCESS?0:errorf(e,"%s: VkResult %d",op,(int)result);
}
#define TRY(e, call) do { if(vkresult((e),(call),#call)) goto fail; } while(0)
#define MTRY(call) TRY(m->error, call)

static const char *kind(VkPhysicalDeviceType t){
    switch(t){
    case VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU:return "integrated_gpu";
    case VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU:return "discrete_gpu";
    case VK_PHYSICAL_DEVICE_TYPE_CPU:return "cpu";
    case VK_PHYSICAL_DEVICE_TYPE_VIRTUAL_GPU:return "virtual_gpu";
    default:return "other";
    }
}
static int config_ok(const CicVkConfig *c,char *e){
    if(!c || !c->width || !c->height || c->width>CICVK_MAX_DIMENSION ||
       c->height>CICVK_MAX_DIMENSION || c->vertex_capacity>CICVK_MAX_VERTICES ||
       c->index_capacity>CICVK_MAX_INDICES || c->device_index < -1 ||
       (c->allow_software!=0&&c->allow_software!=1) ||
       (c->shader_int64!=0&&c->shader_int64!=1) ||
       (c->shader_float64!=0&&c->shader_float64!=1))
        return errorf(e,"invalid dimensions, capacities, device, or feature selection");
    return 0;
}
static int instance_new(VkInstance *out,char *e){
    VkApplicationInfo app={.sType=VK_STRUCTURE_TYPE_APPLICATION_INFO,
        .pApplicationName="Cicada Vulkan mesh",.apiVersion=VK_API_VERSION_1_1};
    VkInstanceCreateInfo i={.sType=VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,.pApplicationInfo=&app};
    return vkresult(e,vkCreateInstance(&i,NULL,out),"vkCreateInstance");
}
static int inspect(VkPhysicalDevice p,uint32_t index,const CicVkConfig *c,CicVkDevice *info,
                   uint32_t *family,char *e){
    VkPhysicalDeviceProperties prop;VkPhysicalDeviceFeatures feat;
    VkFormatProperties color,depth;VkPhysicalDeviceMemoryProperties memory;
    vkGetPhysicalDeviceProperties(p,&prop);vkGetPhysicalDeviceFeatures(p,&feat);
    vkGetPhysicalDeviceFormatProperties(p,VK_FORMAT_R8G8B8A8_UNORM,&color);
    vkGetPhysicalDeviceFormatProperties(p,VK_FORMAT_D32_SFLOAT,&depth);
    vkGetPhysicalDeviceMemoryProperties(p,&memory);
    uint32_t n=0;vkGetPhysicalDeviceQueueFamilyProperties(p,&n,NULL);
    VkQueueFamilyProperties *qs=calloc(n?n:1,sizeof(*qs));
    if(!qs)return errorf(e,"out of memory enumerating queue families");
    vkGetPhysicalDeviceQueueFamilyProperties(p,&n,qs);
    *family=UINT32_MAX;
    for(uint32_t i=0;i<n;i++)if(qs[i].queueCount&&(qs[i].queueFlags&VK_QUEUE_GRAPHICS_BIT)){*family=i;break;}
    free(qs);
    int host=0;
    for(uint32_t i=0;i<memory.memoryTypeCount;i++)host|=!!(memory.memoryTypes[i].propertyFlags&VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT);
    int hw=(prop.deviceType==VK_PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU||prop.deviceType==VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU);
    *info=(CicVkDevice){.index=index,.vendor_id=prop.vendorID,.device_id=prop.deviceID,.api_version=prop.apiVersion,
        .type=kind(prop.deviceType),.hardware_class=hw,.shader_int64=feat.shaderInt64,.shader_float64=feat.shaderFloat64};
    snprintf(info->name,sizeof(info->name),"%s",prop.deviceName);
    VkPhysicalDeviceLimits *l=&prop.limits;
    VkImageFormatProperties ci,di;
    VkResult cr=vkGetPhysicalDeviceImageFormatProperties(p,VK_FORMAT_R8G8B8A8_UNORM,VK_IMAGE_TYPE_2D,
        VK_IMAGE_TILING_OPTIMAL,VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT|VK_IMAGE_USAGE_TRANSFER_SRC_BIT,0,&ci);
    VkResult dr=vkGetPhysicalDeviceImageFormatProperties(p,VK_FORMAT_D32_SFLOAT,VK_IMAGE_TYPE_2D,
        VK_IMAGE_TILING_OPTIMAL,VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT|VK_IMAGE_USAGE_TRANSFER_SRC_BIT,0,&di);
    VkFormatFeatureFlags cf=VK_FORMAT_FEATURE_COLOR_ATTACHMENT_BIT|VK_FORMAT_FEATURE_TRANSFER_SRC_BIT;
    VkFormatFeatureFlags df=VK_FORMAT_FEATURE_DEPTH_STENCIL_ATTACHMENT_BIT|VK_FORMAT_FEATURE_TRANSFER_SRC_BIT;
    info->eligible=prop.apiVersion>=VK_API_VERSION_1_1 && *family!=UINT32_MAX && host &&
        (!c->shader_int64||feat.shaderInt64)&&(!c->shader_float64||feat.shaderFloat64)&&
        c->width<=l->maxFramebufferWidth && c->height<=l->maxFramebufferHeight &&
        c->width<=l->maxViewportDimensions[0] && c->height<=l->maxViewportDimensions[1] &&
        c->vertex_capacity<=l->maxDrawIndexedIndexValue &&
        l->maxVertexInputBindings>=1 && l->maxVertexInputAttributes>=2 &&
        l->maxVertexInputBindingStride>=sizeof(CicVkVertex) &&
        l->maxVertexInputAttributeOffset>=offsetof(CicVkVertex,color) &&
        (color.optimalTilingFeatures&cf)==cf && (depth.optimalTilingFeatures&df)==df &&
        cr==VK_SUCCESS && dr==VK_SUCCESS && c->width<=ci.maxExtent.width && c->height<=ci.maxExtent.height &&
        c->width<=di.maxExtent.width && c->height<=di.maxExtent.height &&
        (ci.sampleCounts&VK_SAMPLE_COUNT_1_BIT) && (di.sampleCounts&VK_SAMPLE_COUNT_1_BIT);
    return 0;
}
static int devices(VkInstance instance,const CicVkConfig *c,CicVkMesh *m,CicVkVisit visit,void *arg,char *e){
    uint32_t n=0;VkPhysicalDevice *ps=NULL;int score=-1;
    TRY(e,vkEnumeratePhysicalDevices(instance,&n,NULL));
    ps=calloc(n?n:1,sizeof(*ps));if(!ps){errorf(e,"out of memory enumerating adapters");goto fail;}
    if(n)TRY(e,vkEnumeratePhysicalDevices(instance,&n,ps));
    for(uint32_t i=0;i<n;i++){
        uint32_t f;CicVkDevice info;
        if(inspect(ps[i],i,c,&info,&f,e))goto fail;
        if(visit)visit(&info,arg);
        if(!m||!info.eligible||(!info.hardware_class&&!c->allow_software)||
           (c->device_index>=0&&(uint32_t)c->device_index!=i))continue;
        int s=info.hardware_class?2:!strcmp(info.type,"virtual_gpu")?1:0;
        if(s>score){score=s;m->physical=ps[i];m->info=info;m->queue_family=f;}
    }
    if(m&&c->device_index>=0&&(uint32_t)c->device_index>=n){errorf(e,"invalid Vulkan device index");goto fail;}
    if(m&&score<0){errorf(e,"no eligible %sVulkan 1.1 graphics adapter (RGBA8+D32, required limits/features)%s",
        c->allow_software?"":"hardware-class ",c->allow_software?"":"; --allow-software explicitly admits software/virtual adapters");goto fail;}
    free(ps);return 0;
fail:free(ps);return -1;
}
int cicvk_list(const CicVkConfig *c,CicVkVisit visit,void *arg,char error[CICVK_ERROR_SIZE]){
    VkInstance instance=VK_NULL_HANDLE;
    if(error)*error=0;
    if(config_ok(c,error)||instance_new(&instance,error))return -1;
    int r=devices(instance,c,NULL,visit,arg,error);
    vkDestroyInstance(instance,NULL);return r;
}
static int memtype(CicVkMesh *m,uint32_t bits,VkMemoryPropertyFlags required,int host){
    int best=-1,result=-1;
    for(uint32_t i=0;i<m->memory.memoryTypeCount;i++){
        VkMemoryPropertyFlags f=m->memory.memoryTypes[i].propertyFlags;
        if(!(bits&(1u<<i))||(f&required)!=required)continue;
        int s=host?(((f&VK_MEMORY_PROPERTY_HOST_COHERENT_BIT)?4:0)+((f&VK_MEMORY_PROPERTY_HOST_CACHED_BIT)?2:0)+((f&VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT)?1:0)):
            ((f&VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT)?2:0);
        if(s>best){best=s;result=(int)i;}
    }
    return result;
}
static int buffer_new(CicVkMesh *m,Buffer *b,VkDeviceSize bytes,VkBufferUsageFlags usage){
    VkBufferCreateInfo ci={.sType=VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,.size=bytes,.usage=usage,.sharingMode=VK_SHARING_MODE_EXCLUSIVE};
    MTRY(vkCreateBuffer(m->device,&ci,NULL,&b->buffer));
    VkMemoryRequirements mr;vkGetBufferMemoryRequirements(m->device,b->buffer,&mr);
    int mt=memtype(m,mr.memoryTypeBits,VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT,1);
    if(mt<0)return errorf(m->error,"no host-visible memory for buffer");
    b->coherent=!!(m->memory.memoryTypes[mt].propertyFlags&VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
    VkMemoryAllocateInfo ai={.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,.allocationSize=mr.size,.memoryTypeIndex=(uint32_t)mt};
    MTRY(vkAllocateMemory(m->device,&ai,NULL,&b->memory));
    MTRY(vkBindBufferMemory(m->device,b->buffer,b->memory,0));
    MTRY(vkMapMemory(m->device,b->memory,0,VK_WHOLE_SIZE,0,&b->mapped));
    return 0;
fail:return -1;
}
static int visibility(CicVkMesh *m,Buffer *b,int upload){
    if(b->coherent)return 0;
    VkMappedMemoryRange r={.sType=VK_STRUCTURE_TYPE_MAPPED_MEMORY_RANGE,.memory=b->memory,.offset=0,.size=VK_WHOLE_SIZE};
    return vkresult(m->error,upload?vkFlushMappedMemoryRanges(m->device,1,&r):vkInvalidateMappedMemoryRanges(m->device,1,&r),
        upload?"vkFlushMappedMemoryRanges":"vkInvalidateMappedMemoryRanges");
}
static int image_new(CicVkMesh *m,Image *im,VkFormat format,VkImageUsageFlags usage,VkImageAspectFlags aspect){
    VkImageCreateInfo ci={.sType=VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,.imageType=VK_IMAGE_TYPE_2D,.format=format,
        .extent={m->cfg.width,m->cfg.height,1},.mipLevels=1,.arrayLayers=1,.samples=VK_SAMPLE_COUNT_1_BIT,
        .tiling=VK_IMAGE_TILING_OPTIMAL,.usage=usage|VK_IMAGE_USAGE_TRANSFER_SRC_BIT,.sharingMode=VK_SHARING_MODE_EXCLUSIVE,.initialLayout=VK_IMAGE_LAYOUT_UNDEFINED};
    MTRY(vkCreateImage(m->device,&ci,NULL,&im->image));
    VkMemoryRequirements mr;vkGetImageMemoryRequirements(m->device,im->image,&mr);
    int mt=memtype(m,mr.memoryTypeBits,0,0);
    if(mt<0)return errorf(m->error,"no compatible image memory");
    VkMemoryAllocateInfo ai={.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,.allocationSize=mr.size,.memoryTypeIndex=(uint32_t)mt};
    MTRY(vkAllocateMemory(m->device,&ai,NULL,&im->memory));
    MTRY(vkBindImageMemory(m->device,im->image,im->memory,0));
    VkImageViewCreateInfo vi={.sType=VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO,.image=im->image,.viewType=VK_IMAGE_VIEW_TYPE_2D,
        .format=format,.subresourceRange={.aspectMask=aspect,.levelCount=1,.layerCount=1}};
    MTRY(vkCreateImageView(m->device,&vi,NULL,&im->view));
    return 0;
fail:return -1;
}
static int shader_new(CicVkMesh *m,VkShaderModule *shader,const uint32_t *spv,size_t bytes){
    VkShaderModuleCreateInfo si={.sType=VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,.codeSize=bytes,.pCode=spv};
    return vkresult(m->error,vkCreateShaderModule(m->device,&si,NULL,shader),"vkCreateShaderModule");
}
static int pipeline_new(CicVkMesh *m,const uint32_t *vs,size_t vbytes,const uint32_t *fs,size_t fbytes){
    if(shader_new(m,&m->vs,vs,vbytes)||shader_new(m,&m->fs,fs,fbytes))return -1;
    VkAttachmentDescription at[2]={
        {.format=VK_FORMAT_R8G8B8A8_UNORM,.samples=VK_SAMPLE_COUNT_1_BIT,.loadOp=VK_ATTACHMENT_LOAD_OP_CLEAR,.storeOp=VK_ATTACHMENT_STORE_OP_STORE,
         .stencilLoadOp=VK_ATTACHMENT_LOAD_OP_DONT_CARE,.stencilStoreOp=VK_ATTACHMENT_STORE_OP_DONT_CARE,.initialLayout=VK_IMAGE_LAYOUT_UNDEFINED,.finalLayout=VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL},
        {.format=VK_FORMAT_D32_SFLOAT,.samples=VK_SAMPLE_COUNT_1_BIT,.loadOp=VK_ATTACHMENT_LOAD_OP_CLEAR,.storeOp=VK_ATTACHMENT_STORE_OP_STORE,
         .stencilLoadOp=VK_ATTACHMENT_LOAD_OP_DONT_CARE,.stencilStoreOp=VK_ATTACHMENT_STORE_OP_DONT_CARE,.initialLayout=VK_IMAGE_LAYOUT_UNDEFINED,.finalLayout=VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL}
    };
    VkAttachmentReference color={0,VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL},depth={1,VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL};
    VkSubpassDescription sub={.pipelineBindPoint=VK_PIPELINE_BIND_POINT_GRAPHICS,.colorAttachmentCount=1,.pColorAttachments=&color,.pDepthStencilAttachment=&depth};
    VkPipelineStageFlags stage=VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT|VK_PIPELINE_STAGE_EARLY_FRAGMENT_TESTS_BIT|VK_PIPELINE_STAGE_LATE_FRAGMENT_TESTS_BIT;
    VkAccessFlags writes=VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT|VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT;
    VkSubpassDependency deps[2]={
        {.srcSubpass=VK_SUBPASS_EXTERNAL,.dstSubpass=0,.srcStageMask=VK_PIPELINE_STAGE_TRANSFER_BIT,.dstStageMask=stage,
         .srcAccessMask=VK_ACCESS_TRANSFER_READ_BIT,.dstAccessMask=writes},
        {.srcSubpass=0,.dstSubpass=VK_SUBPASS_EXTERNAL,.srcStageMask=stage,.dstStageMask=VK_PIPELINE_STAGE_TRANSFER_BIT,
         .srcAccessMask=writes,.dstAccessMask=VK_ACCESS_TRANSFER_READ_BIT}
    };
    VkRenderPassCreateInfo ri={.sType=VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO,.attachmentCount=2,.pAttachments=at,.subpassCount=1,.pSubpasses=&sub,
        .dependencyCount=2,.pDependencies=deps};
    MTRY(vkCreateRenderPass(m->device,&ri,NULL,&m->render_pass));
    VkImageView views[]={m->color_image.view,m->depth_image.view};
    VkFramebufferCreateInfo fi={.sType=VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO,.renderPass=m->render_pass,.attachmentCount=2,.pAttachments=views,
        .width=m->cfg.width,.height=m->cfg.height,.layers=1};
    MTRY(vkCreateFramebuffer(m->device,&fi,NULL,&m->framebuffer));
    VkPipelineLayoutCreateInfo li={.sType=VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    MTRY(vkCreatePipelineLayout(m->device,&li,NULL,&m->layout));
    VkPipelineShaderStageCreateInfo shaders[2]={
        {.sType=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,.stage=VK_SHADER_STAGE_VERTEX_BIT,.module=m->vs,.pName="main"},
        {.sType=VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,.stage=VK_SHADER_STAGE_FRAGMENT_BIT,.module=m->fs,.pName="main"}
    };
    VkVertexInputBindingDescription binding={0,sizeof(CicVkVertex),VK_VERTEX_INPUT_RATE_VERTEX};
    VkVertexInputAttributeDescription attrs[2]={{0,0,VK_FORMAT_R32G32B32_SFLOAT,offsetof(CicVkVertex,position)},
        {1,0,VK_FORMAT_R32G32B32_SFLOAT,offsetof(CicVkVertex,color)}};
    VkPipelineVertexInputStateCreateInfo vi={.sType=VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO,
        .vertexBindingDescriptionCount=1,.pVertexBindingDescriptions=&binding,.vertexAttributeDescriptionCount=2,.pVertexAttributeDescriptions=attrs};
    VkPipelineInputAssemblyStateCreateInfo ia={.sType=VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO,.topology=VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST};
    VkViewport v={.x=0,.y=(float)m->cfg.height,.width=(float)m->cfg.width,.height=-(float)m->cfg.height,.minDepth=0,.maxDepth=1};
    VkRect2D sc={{0,0},{m->cfg.width,m->cfg.height}};
    VkPipelineViewportStateCreateInfo viewport={.sType=VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO,.viewportCount=1,.pViewports=&v,.scissorCount=1,.pScissors=&sc};
    VkPipelineRasterizationStateCreateInfo raster={.sType=VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO,
        .polygonMode=VK_POLYGON_MODE_FILL,.cullMode=VK_CULL_MODE_NONE,.frontFace=VK_FRONT_FACE_COUNTER_CLOCKWISE,.lineWidth=1.0f};
    VkPipelineMultisampleStateCreateInfo samples={.sType=VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO,.rasterizationSamples=VK_SAMPLE_COUNT_1_BIT};
    VkPipelineDepthStencilStateCreateInfo ds={.sType=VK_STRUCTURE_TYPE_PIPELINE_DEPTH_STENCIL_STATE_CREATE_INFO,.depthTestEnable=VK_TRUE,
        .depthWriteEnable=VK_TRUE,.depthCompareOp=VK_COMPARE_OP_LESS,.minDepthBounds=0,.maxDepthBounds=1};
    VkPipelineColorBlendAttachmentState attachment={.colorWriteMask=VK_COLOR_COMPONENT_R_BIT|VK_COLOR_COMPONENT_G_BIT|VK_COLOR_COMPONENT_B_BIT|VK_COLOR_COMPONENT_A_BIT};
    VkPipelineColorBlendStateCreateInfo blend={.sType=VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO,.attachmentCount=1,.pAttachments=&attachment};
    VkGraphicsPipelineCreateInfo pi={.sType=VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO,.stageCount=2,.pStages=shaders,.pVertexInputState=&vi,
        .pInputAssemblyState=&ia,.pViewportState=&viewport,.pRasterizationState=&raster,.pMultisampleState=&samples,.pDepthStencilState=&ds,
        .pColorBlendState=&blend,.layout=m->layout,.renderPass=m->render_pass,.subpass=0};
    MTRY(vkCreateGraphicsPipelines(m->device,VK_NULL_HANDLE,1,&pi,NULL,&m->pipeline));
    return 0;
fail:return -1;
}
static int setup(CicVkMesh *m,const uint32_t *vs,size_t vb,const uint32_t *fs,size_t fb){
    float priority=1;VkDeviceQueueCreateInfo q={.sType=VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,.queueFamilyIndex=m->queue_family,.queueCount=1,.pQueuePriorities=&priority};
    VkPhysicalDeviceFeatures features={.shaderInt64=(VkBool32)m->cfg.shader_int64,.shaderFloat64=(VkBool32)m->cfg.shader_float64};
    VkDeviceCreateInfo d={.sType=VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,.queueCreateInfoCount=1,.pQueueCreateInfos=&q,.pEnabledFeatures=&features};
    MTRY(vkCreateDevice(m->physical,&d,NULL,&m->device));
    vkGetDeviceQueue(m->device,m->queue_family,0,&m->queue);
    vkGetPhysicalDeviceMemoryProperties(m->physical,&m->memory);
    if(buffer_new(m,&m->vertices,(VkDeviceSize)(m->cfg.vertex_capacity?m->cfg.vertex_capacity:1)*sizeof(CicVkVertex),VK_BUFFER_USAGE_VERTEX_BUFFER_BIT)||
       buffer_new(m,&m->indices,(VkDeviceSize)(m->cfg.index_capacity?m->cfg.index_capacity:1)*sizeof(uint32_t),VK_BUFFER_USAGE_INDEX_BUFFER_BIT)||
       buffer_new(m,&m->rgba,(VkDeviceSize)m->pixels*4,VK_BUFFER_USAGE_TRANSFER_DST_BIT)||
       buffer_new(m,&m->depth,(VkDeviceSize)m->pixels*4,VK_BUFFER_USAGE_TRANSFER_DST_BIT)||
       image_new(m,&m->color_image,VK_FORMAT_R8G8B8A8_UNORM,VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT,VK_IMAGE_ASPECT_COLOR_BIT)||
       image_new(m,&m->depth_image,VK_FORMAT_D32_SFLOAT,VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT,VK_IMAGE_ASPECT_DEPTH_BIT)||
       pipeline_new(m,vs,vb,fs,fb))return -1;
    VkCommandPoolCreateInfo cp={.sType=VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,.flags=VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT,.queueFamilyIndex=m->queue_family};
    MTRY(vkCreateCommandPool(m->device,&cp,NULL,&m->pool));
    VkCommandBufferAllocateInfo ca={.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,.commandPool=m->pool,.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY,.commandBufferCount=1};
    MTRY(vkAllocateCommandBuffers(m->device,&ca,&m->cmd));
    VkFenceCreateInfo fi={.sType=VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    MTRY(vkCreateFence(m->device,&fi,NULL,&m->fence));
    return 0;
fail:return -1;
}
CicVkMesh *cicvk_create(const CicVkConfig *c,const uint32_t *vs,size_t vb,const uint32_t *fs,size_t fb,char error[CICVK_ERROR_SIZE]){
    if(error)*error=0;
    if(config_ok(c,error))return NULL;
    if(!vs||!fs||vb<20||fb<20||vb%4||fb%4||vb>16*1024*1024||fb>16*1024*1024||
       vs[0]!=0x07230203||fs[0]!=0x07230203){
        errorf(error,"invalid SPIR-V header/size (trusted offline validation required)");return NULL;
    }
    CicVkMesh *m=calloc(1,sizeof(*m));if(!m){errorf(error,"out of memory");return NULL;}
    m->cfg=*c;m->pixels=c->width*c->height;
    if(instance_new(&m->instance,m->error)||devices(m->instance,c,m,NULL,NULL,m->error)||setup(m,vs,vb,fs,fb)){
        errorf(error,"%s",m->error);cicvk_destroy(m);return NULL;
    }
    return m;
}
const CicVkDevice *cicvk_device(const CicVkMesh *m){return m?&m->info:NULL;}
const char *cicvk_error(const CicVkMesh *m){return m?m->error:"null context";}
static int ready(CicVkMesh *m){
    if(!m)return -1;
    if(m->poisoned)return errorf(m->error,"context unusable after a Vulkan failure; destroy it");
    *m->error=0;return 0;
}
int cicvk_upload(CicVkMesh *m,const CicVkVertex *v,uint32_t n,const uint32_t *i,uint32_t count){
    if(ready(m))return -1;
    if(n>m->cfg.vertex_capacity||count>m->cfg.index_capacity||count%3||
       (n&&!v)||(count&&!i)||(!n&&count))return errorf(m->error,"invalid mesh counts or input pointers");
    /* Bounded values keep the builtin example and interpolation finite. They
     * are general camera-space coordinates (including offscreen points). */
    for(uint32_t k=0;k<n;k++){
        for(int j=0;j<3;j++)if(!isfinite(v[k].position[j])||fabsf(v[k].position[j])>1e12f)
            return errorf(m->error,"invalid vertex position");
        for(int j=0;j<3;j++)if(!isfinite(v[k].color[j])||v[k].color[j]<0||v[k].color[j]>1)
            return errorf(m->error,"invalid vertex color");
    }
    for(uint32_t k=0;k<count;k++)if(i[k]>=n)return errorf(m->error,"mesh index outside vertex range");
    if(n)memcpy(m->vertices.mapped,v,(size_t)n*sizeof(*v));
    if(count)memcpy(m->indices.mapped,i,(size_t)count*sizeof(*i));
    if(visibility(m,&m->vertices,1)||visibility(m,&m->indices,1)){m->poisoned=1;return -1;}
    m->index_count=count;m->uploaded=1;return 0;
}
static void barrier(CicVkMesh *m,VkPipelineStageFlags s,VkPipelineStageFlags d,VkAccessFlags sa,VkAccessFlags da){
    VkMemoryBarrier b={.sType=VK_STRUCTURE_TYPE_MEMORY_BARRIER,.srcAccessMask=sa,.dstAccessMask=da};
    vkCmdPipelineBarrier(m->cmd,s,d,0,1,&b,0,NULL,0,NULL);
}
int cicvk_draw(CicVkMesh *m,uint32_t rgba){
    if(ready(m))return -1;
    if(!m->uploaded)return errorf(m->error,"upload a mesh before drawing");
    m->has_frame=0;
    MTRY(vkResetCommandBuffer(m->cmd,0));MTRY(vkResetFences(m->device,1,&m->fence));
    VkCommandBufferBeginInfo cb={.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,.flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT};
    MTRY(vkBeginCommandBuffer(m->cmd,&cb));
    barrier(m,VK_PIPELINE_STAGE_HOST_BIT,VK_PIPELINE_STAGE_VERTEX_INPUT_BIT,VK_ACCESS_HOST_WRITE_BIT,VK_ACCESS_VERTEX_ATTRIBUTE_READ_BIT|VK_ACCESS_INDEX_READ_BIT);
    /* Host reads of old readback buffers finish synchronously before this call. */
    VkClearValue clear[2]={0};
    for(int j=0;j<4;j++)clear[0].color.float32[j]=(float)((rgba>>(24-8*j))&255)/255.0f;
    clear[1].depthStencil.depth=1;
    VkRenderPassBeginInfo rp={.sType=VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO,.renderPass=m->render_pass,.framebuffer=m->framebuffer,
        .renderArea={{0,0},{m->cfg.width,m->cfg.height}},.clearValueCount=2,.pClearValues=clear};
    vkCmdBeginRenderPass(m->cmd,&rp,VK_SUBPASS_CONTENTS_INLINE);
    if(m->index_count){
        VkDeviceSize offset=0;vkCmdBindPipeline(m->cmd,VK_PIPELINE_BIND_POINT_GRAPHICS,m->pipeline);
        vkCmdBindVertexBuffers(m->cmd,0,1,&m->vertices.buffer,&offset);
        vkCmdBindIndexBuffer(m->cmd,m->indices.buffer,0,VK_INDEX_TYPE_UINT32);
        vkCmdDrawIndexed(m->cmd,m->index_count,1,0,0,0);
    }
    vkCmdEndRenderPass(m->cmd);
    VkBufferImageCopy c={.imageSubresource={.aspectMask=VK_IMAGE_ASPECT_COLOR_BIT,.layerCount=1},.imageExtent={m->cfg.width,m->cfg.height,1}};
    vkCmdCopyImageToBuffer(m->cmd,m->color_image.image,VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,m->rgba.buffer,1,&c);
    c.imageSubresource.aspectMask=VK_IMAGE_ASPECT_DEPTH_BIT;
    vkCmdCopyImageToBuffer(m->cmd,m->depth_image.image,VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,m->depth.buffer,1,&c);
    barrier(m,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_HOST_BIT,VK_ACCESS_TRANSFER_WRITE_BIT,VK_ACCESS_HOST_READ_BIT);
    MTRY(vkEndCommandBuffer(m->cmd));
    VkSubmitInfo si={.sType=VK_STRUCTURE_TYPE_SUBMIT_INFO,.commandBufferCount=1,.pCommandBuffers=&m->cmd};
    MTRY(vkQueueSubmit(m->queue,1,&si,m->fence));
    MTRY(vkWaitForFences(m->device,1,&m->fence,VK_TRUE,UINT64_MAX));
    m->has_frame=1;return 0;
fail:m->poisoned=1;return -1;
}
int cicvk_read(CicVkMesh *m,uint8_t *rgba,size_t rb,float *depth,size_t dc){
    if(ready(m))return -1;
    if(!m->has_frame)return errorf(m->error,"no successful frame to read");
    if((rgba?rb!=(size_t)m->pixels*4:rb!=0)||(depth?dc!=m->pixels:dc!=0))
        return errorf(m->error,"readback lengths must exactly match frame");
    if((rgba&&visibility(m,&m->rgba,0))||(depth&&visibility(m,&m->depth,0))){m->poisoned=1;return -1;}
    if(rgba)memcpy(rgba,m->rgba.mapped,rb);
    if(depth)memcpy(depth,m->depth.mapped,dc*sizeof(*depth));
    return 0;
}
static void buffer_destroy(CicVkMesh *m,Buffer *b){
    if(b->mapped)vkUnmapMemory(m->device,b->memory);
    if(b->buffer)vkDestroyBuffer(m->device,b->buffer,NULL);
    if(b->memory)vkFreeMemory(m->device,b->memory,NULL);
}
static void image_destroy(CicVkMesh *m,Image *i){
    if(i->view)vkDestroyImageView(m->device,i->view,NULL);
    if(i->image)vkDestroyImage(m->device,i->image,NULL);
    if(i->memory)vkFreeMemory(m->device,i->memory,NULL);
}
void cicvk_destroy(CicVkMesh *m){
    if(!m)return;
    if(m->device){
        (void)vkDeviceWaitIdle(m->device);
        if(m->fence)vkDestroyFence(m->device,m->fence,NULL);
        if(m->pool)vkDestroyCommandPool(m->device,m->pool,NULL);
        if(m->pipeline)vkDestroyPipeline(m->device,m->pipeline,NULL);
        if(m->layout)vkDestroyPipelineLayout(m->device,m->layout,NULL);
        if(m->framebuffer)vkDestroyFramebuffer(m->device,m->framebuffer,NULL);
        if(m->render_pass)vkDestroyRenderPass(m->device,m->render_pass,NULL);
        if(m->vs)vkDestroyShaderModule(m->device,m->vs,NULL);
        if(m->fs)vkDestroyShaderModule(m->device,m->fs,NULL);
        image_destroy(m,&m->color_image);image_destroy(m,&m->depth_image);
        buffer_destroy(m,&m->vertices);buffer_destroy(m,&m->indices);
        buffer_destroy(m,&m->rgba);buffer_destroy(m,&m->depth);
        vkDestroyDevice(m->device,NULL);
    }
    if(m->instance)vkDestroyInstance(m->instance,NULL);
    free(m);
}
