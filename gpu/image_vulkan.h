/* Portable compute-image Vulkan host. Trusted offline-validated shaders only. */
#ifndef CICADA_IMAGE_VULKAN_H
#define CICADA_IMAGE_VULKAN_H
#include <stddef.h>
#include <stdint.h>
#define CICIMAGE_MAX_DIMENSION 16384u
#define CICIMAGE_MAX_PIXELS 16777216u
#define CICIMAGE_MAX_SCENE 1048576u
#define CICIMAGE_ERROR_SIZE 256
typedef struct CicImage CicImage;
typedef struct {
    uint32_t pixel_capacity, scene_count;
    int device_index, allow_software, shader_int64, shader_float64;
} CicImageConfig;
typedef struct {
    uint32_t index, vendor_id, device_id, api_version;
    char name[256];
    const char *type;
    int hardware_class, eligible, shader_int64, shader_float64;
} CicImageDevice;
typedef void (*CicImageVisit)(const CicImageDevice*,void*);
int cicimage_list(const CicImageConfig*,CicImageVisit,void*,char error[CICIMAGE_ERROR_SIZE]);
/* Shader must be offline-validated and implement the exact scene_count ABI.
 * Context is caller-owned, synchronous, single-thread/single-caller. */
CicImage *cicimage_create(const CicImageConfig*,const uint32_t *spv,size_t bytes,char error[CICIMAGE_ERROR_SIZE]);
const CicImageDevice *cicimage_device(const CicImage*);
const char *cicimage_error(const CicImage*);
/* Exactly config.scene_count finite binary32 values, validated before transfer. */
int cicimage_upload(CicImage*,const float *scene,uint32_t count);
/* Reuse resident scene, output capacity, pipeline, command pool and fence.
 * Returns 0 or -1; optionally reports dispatch command count on success. */
int cicimage_dispatch(CicImage*,uint32_t width,uint32_t height,uint32_t *commands);
/* Read last successful dispatch, exact RGBA byte length. */
int cicimage_read(CicImage*,uint8_t *rgba,size_t bytes);
void cicimage_destroy(CicImage*);
#endif
