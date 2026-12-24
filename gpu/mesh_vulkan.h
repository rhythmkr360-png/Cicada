/* CICADA Vulkan offscreen graphics foundation, synchronous C11 interface.
 * Each context belongs to one caller/thread. Caller retains all input memory.
 * Shader modules are trusted, offline-validated code with the ABI in docs.
 */
#ifndef CICADA_MESH_VULKAN_H
#define CICADA_MESH_VULKAN_H
#include <stddef.h>
#include <stdint.h>
#define CICVK_MAX_DIMENSION 4096u
#define CICVK_MAX_VERTICES 1048576u
#define CICVK_MAX_INDICES 3145728u
#define CICVK_ERROR_SIZE 256
typedef struct CicVkMesh CicVkMesh;
typedef struct {
    float position[3], color[3];
} CicVkVertex;
typedef struct {
    uint32_t width, height, vertex_capacity, index_capacity;
    int device_index; /* -1: choose automatically */
    int allow_software; /* explicitly admit non-integrated/discrete devices */
    int shader_int64, shader_float64; /* enable required optional device features */
} CicVkConfig;
typedef struct {
    uint32_t index, vendor_id, device_id, api_version;
    char name[256];
    const char *type;
    int hardware_class, eligible, shader_int64, shader_float64;
} CicVkDevice;
typedef void (*CicVkVisit)(const CicVkDevice *, void *);
/* Enumerate using the same limits/features/config as creation. Caller callback
 * gets a temporary record; keep a copy if needed. Returns 0 or -1 with error. */
int cicvk_list(const CicVkConfig *, CicVkVisit, void *, char error[CICVK_ERROR_SIZE]);
/* Return an owning context, or NULL on failure (nothing to release). */
CicVkMesh *cicvk_create(const CicVkConfig *, const uint32_t *vertex_spv, size_t vertex_bytes,
                       const uint32_t *fragment_spv, size_t fragment_bytes,
                       char error[CICVK_ERROR_SIZE]);
const CicVkDevice *cicvk_device(const CicVkMesh *);
const char *cicvk_error(const CicVkMesh *);
/* All vertices and indices are validated before changing uploaded mesh.
 * n=0/m=0 is a legal empty draw. Indices are a triangle list. */
int cicvk_upload(CicVkMesh *, const CicVkVertex *, uint32_t n, const uint32_t *, uint32_t m);
/* Clear RGBA8 and depth=1, render indexed triangles, synchronously transfer
 * both images into persistent host-visible readback buffers. No per-frame allocation. */
int cicvk_draw(CicVkMesh *, uint32_t rgba); /* 0xRRGGBBAA */
/* Returns the last successful draw; all pointers caller-owned, exact lengths
 * supplied by caller. Either output can be NULL with zero length. */
int cicvk_read(CicVkMesh *, uint8_t *rgba, size_t rgba_bytes, float *depth, size_t depth_count);
void cicvk_destroy(CicVkMesh *);
#endif
