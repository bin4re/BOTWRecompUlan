// Offline, trusted local snapshots only. Never open the player's cache for writing.
#define _GNU_SOURCE
#include <dirent.h>
#include <fcntl.h>
#include <string.h>
#define LOG(...) fprintf(stderr, __VA_ARGS__)
#include "ulan_pipeline_cache.h"
#include "shader_cache.h"

static void fail(const char *what) {
    fprintf(stderr, "cache merge failed: %s\n", what);
    exit(1);
}

static void check(VkResult result, const char *what) {
    if (result != VK_SUCCESS) {
        fprintf(stderr, "VkResult %d: ", (int)result);
        fail(what);
    }
}

static void *read_entry(int dir, const char *name, size_t limit, size_t *size) {
    int fd = openat(dir, name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    struct stat st;
    if (fd < 0 || fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_size <= 0 || (uint64_t)st.st_size > limit)
        fail(name);
    *size = (size_t)st.st_size;
    void *buf = malloc(*size);
    FILE *f = fdopen(fd, "rb");
    if (!buf || !f || fread(buf, 1, *size, f) != *size || fgetc(f) != EOF || ferror(f) || fclose(f)) fail(name);
    return buf;
}

static unsigned merge_modules(int src, int dst) {
    int fd = openat(src, "spirv", O_DIRECTORY | O_NOFOLLOW | O_RDONLY);
    DIR *dir = fd < 0 ? NULL : fdopendir(fd);
    if (!dir) fail("open spirv directory");
    unsigned added = 0;
    for (;;) {
        errno = 0;
        struct dirent *e = readdir(dir);
        if (!e) {
            if (errno) fail("read spirv directory");
            break;
        }
        const char *name = e->d_name;
        if (strspn(name, "0123456789abcdef") != 16 || strcmp(name + 16, ".spv")) continue;
        size_t n;
        void *data = read_entry(fd, name, 16u << 20, &n);
        if (n % 4 || !vk_shader_cache_framed(data, n / 4)) fail(name);
        int out = openat(dst, name, O_CREAT | O_EXCL | O_WRONLY, 0600);
        if (out < 0 && errno == EEXIST) {
            size_t len;
            void *old = read_entry(dst, name, 16u << 20, &len);
            if (n != len || memcmp(data, old, n)) fail("conflicting SPIR-V for the same key");
            free(old);
        } else {
            FILE *f = out < 0 ? NULL : fdopen(out, "wb");
            if (!f || fwrite(data, 1, n, f) != n || fclose(f)) fail(name);
            added++;
        }
        free(data);
    }
    closedir(dir);
    return added;
}

int main(int argc, char **argv) {
    if (argc < 4) {
        fprintf(stderr, "usage: %s NEW_DIRECTORY CACHE_A CACHE_B [CACHE_C ...]\n", argv[0]);
        return 2;
    }
    umask(077);
    int cwd = open(".", O_DIRECTORY | O_RDONLY);
    if (cwd < 0 || mkdir(argv[1], 0700) || chdir(argv[1]) || mkdir("cache", 0700) || mkdir("cache/spirv", 0700))
        fail("output must be a new private directory");
    int dst = open("cache/spirv", O_DIRECTORY | O_RDONLY);
    if (dst < 0) fail("open output");
    VkApplicationInfo app = {.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO, .apiVersion = VK_API_VERSION_1_3};
    VkInstanceCreateInfo ci = {.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, .pApplicationInfo = &app};
    VkInstance instance;
    check(vkCreateInstance(&ci, NULL, &instance), "create instance");
    uint32_t count = 1;
    VkPhysicalDevice gpu;
    check(vkEnumeratePhysicalDevices(instance, &count, &gpu), "select one GPU using VK_DRIVER_FILES");
    if (count != 1) fail("need exactly one GPU");
    VkPhysicalDeviceProperties props;
    vkGetPhysicalDeviceProperties(gpu, &props);
    float priority = 1;
    VkDeviceQueueCreateInfo qi = {.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
                                   .queueCount = 1, .pQueuePriorities = &priority};
    VkDeviceCreateInfo di = {.sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
                              .queueCreateInfoCount = 1, .pQueueCreateInfos = &qi};
    VkDevice dev;
    check(vkCreateDevice(gpu, &di, NULL, &dev), "create device");
    VkPipelineCache dest;
    check(ulan_pcache_create(dev, &dest, &props), "create empty cache");
    unsigned total = 0;
    for (int i = 2; i < argc; ++i) {
        int src = openat(cwd, argv[i], O_DIRECTORY | O_NOFOLLOW | O_RDONLY);
        if (src < 0) fail(argv[i]);
        size_t n;
        void *data = read_entry(src, "vk_pipelines.bin", ulan_pcache_limit(), &n);
        if (!vk_backend_cache_compatible(data, n, &props)) fail("incompatible pipeline cache");
        VkPipelineCacheCreateInfo pc = {.sType = VK_STRUCTURE_TYPE_PIPELINE_CACHE_CREATE_INFO,
                                         .initialDataSize = n, .pInitialData = data};
        VkPipelineCache input;
        check(vkCreatePipelineCache(dev, &pc, NULL, &input), "load input cache");
        free(data);
        check(vkMergePipelineCaches(dev, dest, 1, &input), "merge pipeline cache");
        vkDestroyPipelineCache(dev, input, NULL);
        unsigned added = merge_modules(src, dst);
        total += added;
        printf("input %d: %zu bytes, %u new modules\n", i - 1, n, added);
        close(src);
    }
    close(dst);
    close(cwd);
    size_t size = ulan_pcache_snapshot(dev, dest, &props);
    if (!size) fail("save merged snapshot");
    vkDestroyPipelineCache(dev, dest, NULL);
    vkDestroyDevice(dev, NULL);
    vkDestroyInstance(instance, NULL);
    printf("merged for %s: %zu bytes, %u modules\n", props.deviceName, size, total);
    return 0;
}
