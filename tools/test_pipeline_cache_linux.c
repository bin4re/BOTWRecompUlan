// Run via test_pipeline_cache_save.py only, with an empty private working directory.
#include <assert.h>
#include <dirent.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "device_compat.h"

#ifdef TEST_VULKAN
#define LOG(...) fprintf(stderr, __VA_ARGS__)
#include "ulan_pipeline_cache.h"
int main(void) {
    assert(access("cache", F_OK) != 0);
    VkInstance instance;
    VkInstanceCreateInfo ci = {.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
    assert(vkCreateInstance(&ci, NULL, &instance) == VK_SUCCESS);
    uint32_t count = 1;
    VkPhysicalDevice gpu;
    VkResult r = vkEnumeratePhysicalDevices(instance, &count, &gpu);
    assert((r == VK_SUCCESS || r == VK_INCOMPLETE) && count == 1);
    VkPhysicalDeviceProperties props;
    vkGetPhysicalDeviceProperties(gpu, &props);
    float priority = 1;
    VkDeviceQueueCreateInfo qi = {.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
                                   .queueCount = 1, .pQueuePriorities = &priority};
    VkDeviceCreateInfo di = {.sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
                              .queueCreateInfoCount = 1, .pQueueCreateInfos = &qi};
    VkDevice dev;
    assert(vkCreateDevice(gpu, &di, NULL, &dev) == VK_SUCCESS);
    VkPipelineCache cache;
    assert(ulan_pcache_create(dev, &cache, &props) == VK_SUCCESS);
    ulan_pcache_save(dev, cache, &props);
    struct stat st;
    assert(!stat(ULAN_PCACHE_FILE, &st) && st.st_size >= 32);
    vkDestroyPipelineCache(dev, cache, NULL);
    assert(ulan_pcache_create(dev, &cache, &props) == VK_SUCCESS);
    vkDestroyPipelineCache(dev, cache, NULL);
    vkDestroyDevice(dev, NULL);
    vkDestroyInstance(instance, NULL);
    printf("PASS Vulkan cache create/save/reopen: %s (%ld bytes)\n", props.deviceName, (long)st.st_size);
}
#else
static VkPhysicalDeviceProperties props = {.vendorID = 5, .deviceID = 12, .pipelineCacheUUID = {4}};
static VkPipelineCache cache = (VkPipelineCache)(uintptr_t)1;
static unsigned char valid[128] = {[0] = 32, [4] = 1, [8] = 5, [12] = 12, [16] = 4, [41] = 55};
static enum { NORMAL, OOM, GET_FAIL, TOO_BIG, PARTIAL, GROW, CORRUPT, CREATE_FAIL,
              TEMP_FAIL, OPEN_FAIL, WRITE_FAIL, FLUSH_FAIL, SYNC_FAIL, CLOSE_FAIL, RENAME_FAIL, RACE } fault;
static atomic_uint queries, copies, allocs, saves, active;
static int loaded, creates;
static void *allocate(size_t n) {
    allocs++;
    return fault == OOM ? NULL : malloc(n);
}
static int close_file(FILE *f) {
    int rc = fclose(f);
    return fault == CLOSE_FAIL ? EOF : rc;
}
static VkResult create(const VkPipelineCacheCreateInfo *pc, VkPipelineCache *out) {
    creates++;
    assert(!pc->initialDataSize == !pc->pInitialData);
    loaded = (int)pc->initialDataSize;
    if (loaded) {
        assert(loaded == 128 && !memcmp(pc->pInitialData, valid, 128));
        if (fault == CREATE_FAIL) return VK_ERROR_INITIALIZATION_FAILED;
    }
    *out = cache;
    return VK_SUCCESS;
}
static VkResult get(size_t *n, void *data) {
    if (!data) {
        queries++;
        if (fault == GET_FAIL) return VK_ERROR_DEVICE_LOST;
        if (fault == RACE) {
            assert(atomic_fetch_add(&active, 1) == 0);
            usleep(3000);
        }
        *n = fault == TOO_BIG ? VK_BACKEND_PIPELINE_CACHE_MAX + 1 : (fault == GROW && !copies ? 64 : 128);
        return VK_SUCCESS;
    }
    copies++;
    if (*n < 128 || fault == PARTIAL) { *n = 32; return VK_INCOMPLETE; }
    assert(*n == 136);
    memcpy(data, valid, 128);
    if (fault == CORRUPT) ((unsigned char *)data)[16]++;
    if (fault == RACE) active--;
    *n = 128;
    return VK_SUCCESS;
}
#define LOG(fmt, ...) do { if (strstr(fmt, "[vk-cache] saved")) saves++; } while (0)
#define vkCreatePipelineCache(dev, info, a, out) ((void)(dev), create(info, out))
#define vkGetPipelineCacheData(dev, cache, n, data) ((void)(dev), (void)(cache), get(n, data))
#define malloc allocate
#define mkstemp(path) (fault == TEMP_FAIL ? -1 : mkstemp(path))
#define fdopen(fd, mode) (fault == OPEN_FAIL ? NULL : fdopen(fd, mode))
#define fwrite(data, size, n, f) fwrite(data, size, (n) - (fault == WRITE_FAIL), f)
#define fflush(f) (fault == FLUSH_FAIL ? EOF : fflush(f))
#define fsync(fd) (fault == SYNC_FAIL ? -1 : fsync(fd))
#define fclose close_file
#define rename(a, b) (fault == RENAME_FAIL ? -1 : rename(a, b))
#include "ulan_pipeline_cache.h"
#undef fwrite
#undef fclose

static void *save(void *arg) {
    ulan_pcache_save(VK_NULL_HANDLE, cache, &props);
    return arg;
}
static void check_file(const void *expected, size_t n) {
    DIR *dir = opendir("cache");
    assert(dir);
    for (struct dirent *e; (e = readdir(dir));)
        assert(e->d_name[0] == '.' || !strcmp(e->d_name, "vk_pipelines.bin"));
    closedir(dir);
    unsigned char data[129];
    FILE *f = fopen(ULAN_PCACHE_FILE, "rb");
    assert(f && fread(data, 1, sizeof data, f) == n && !memcmp(data, expected, n));
    assert(!fclose(f));
}
static void load(int expected, int calls) {
    VkPipelineCache out;
    creates = loaded = 0;
    assert(ulan_pcache_create(VK_NULL_HANDLE, &out, &props) == VK_SUCCESS);
    assert(out == cache && loaded == expected && creates == calls);
}
int main(void) {
    assert(!mkdir("cache", 0700));
    unsetenv("LARECOMP_PCACHE_MAX_MB");
    assert(ulan_pcache_limit() == (192u << 20));
    setenv("LARECOMP_PCACHE_MAX_MB", "999999999999999", 1);
    assert(ulan_pcache_limit() == (192u << 20));
    setenv("LARECOMP_PCACHE_MAX_MB", "1", 1);
    assert(ulan_pcache_limit() == (1u << 20));
    load(0, 1);
    ulan_pcache_save(VK_NULL_HANDLE, VK_NULL_HANDLE, &props);
    assert(!queries && !allocs);
    const char old[] = "preserve previous file";
    assert(ulan_pcache_replace(old, sizeof old));
    load(0, 1);
    for (int i = OOM; i <= RENAME_FAIL; ++i) {
        if (i == GROW || i == CREATE_FAIL) continue;
        fault = i;
        queries = copies = allocs = saves = 0;
        save(NULL);
        check_file(old, sizeof old);
        assert(!saves);
        if (i == PARTIAL) assert(queries == 3 && copies == 3);
        if (i == TOO_BIG || i == GET_FAIL) assert(!allocs);
    }
    fault = GROW;
    queries = copies = 0;
    save(NULL);
    assert(saves == 1 && queries == 2 && copies == 2);
    check_file(valid, sizeof valid);
    load(128, 1);
    fault = CREATE_FAIL;
    load(0, 2);
    fault = OOM;
    load(0, 1);
    fault = NORMAL;
    props.pipelineCacheUUID[0]++;
    load(0, 1);
    props.pipelineCacheUUID[0]--;
    assert(!truncate(ULAN_PCACHE_FILE, (1 << 20) + 1));
    allocs = 0;
    load(0, 1);
    assert(!allocs);
    fault = RACE;
    saves = 0;
    pthread_t workers[8];
    for (int i = 0; i < 8; ++i) assert(!pthread_create(&workers[i], NULL, save, NULL));
    for (int i = 0; i < 8; ++i) assert(!pthread_join(workers[i], NULL));
    assert(saves == 8 && !active);
    check_file(valid, sizeof valid);
    puts("PASS Linux cache: disabled, limits, header, OOM, driver rejection, growth/retry, I/O faults, 8 writers");
}
#endif
