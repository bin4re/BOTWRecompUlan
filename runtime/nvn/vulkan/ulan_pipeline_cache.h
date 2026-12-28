// Linux persistence, adapted from BOTWRecompAndroid 05b491f. No Android lifecycle hooks.
#pragma once
#include <errno.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <unistd.h>
#include "device_compat.h"

#define ULAN_PCACHE_FILE "cache/vk_pipelines.bin"

// Bound both the initial upload and the snapshot. The driver owns its live cache.
static size_t ulan_pcache_limit(void) {
    const char *s = getenv("LARECOMP_PCACHE_MAX_MB");
    unsigned mb = 0;
    for (; s && *s; ++s) {
        if (*s < '0' || *s > '9') return VK_BACKEND_PIPELINE_CACHE_MAX;
        mb = 10 * mb + (unsigned)(*s - '0');
        if (mb > (VK_BACKEND_PIPELINE_CACHE_MAX >> 20)) return VK_BACKEND_PIPELINE_CACHE_MAX;
    }
    return mb ? (size_t)mb << 20 : VK_BACKEND_PIPELINE_CACHE_MAX;
}

static VkResult ulan_pcache_create(VkDevice dev, VkPipelineCache *cache, const VkPhysicalDeviceProperties *props) {
    VkPipelineCacheCreateInfo pc = {.sType = VK_STRUCTURE_TYPE_PIPELINE_CACHE_CREATE_INFO};
    void *data = NULL;
    FILE *f = fopen(ULAN_PCACHE_FILE, "rb");
    if (f) {
        long n = fseek(f, 0, SEEK_END) == 0 ? ftell(f) : -1;
        if (n >= 32 && (size_t)n <= ulan_pcache_limit() && !fseek(f, 0, SEEK_SET)) {
            data = malloc((size_t)n);
            if (data && fread(data, 1, (size_t)n, f) == (size_t)n &&
                vk_backend_cache_compatible(data, (size_t)n, props)) {
                pc.pInitialData = data;
                pc.initialDataSize = (size_t)n;
            }
        }
        fclose(f);
        if (!pc.initialDataSize) LOG("[vk-cache] ignoring unreadable, oversized or incompatible cache\n");
    }
    VkResult r = vkCreatePipelineCache(dev, &pc, NULL, cache);
    free(data);
    if (pc.initialDataSize && r != VK_SUCCESS) {
        LOG("[vk-cache] driver rejected snapshot (%d), retrying empty\n", (int)r);
        pc.pInitialData = NULL;
        pc.initialDataSize = 0;
        r = vkCreatePipelineCache(dev, &pc, NULL, cache);
    }
    return r;
}

// A failed copy, flush, close or rename must leave the previous file in place.
static bool ulan_pcache_replace(const void *data, size_t size) {
    if (mkdir("cache", 0755) && errno != EEXIST) return false;
    char tmp[] = ULAN_PCACHE_FILE ".tmp.XXXXXX";
    int fd = mkstemp(tmp);
    if (fd < 0) return false;
    FILE *f = fdopen(fd, "wb");
    bool ok = false;
    if (f) {
        ok = fwrite(data, 1, size, f) == size && fflush(f) == 0 && fsync(fd) == 0;
        if (fclose(f)) ok = false;
    } else {
        close(fd);
    }
    if (ok && rename(tmp, ULAN_PCACHE_FILE) == 0) return true;
    unlink(tmp);
    return false;
}

static size_t ulan_pcache_snapshot(VkDevice dev, VkPipelineCache cache, const VkPhysicalDeviceProperties *props) {
    const size_t limit = ulan_pcache_limit();
    // Compilation may continue while the two queries run. VK_INCOMPLETE returns
    // the bytes copied, so query the required size again instead of trusting it.
    for (unsigned attempt = 0; attempt < 3; ++attempt) {
        size_t n = 0;
        if (vkGetPipelineCacheData(dev, cache, &n, NULL) != VK_SUCCESS || n < 32) return 0;
        if (n > limit) {
            LOG("[vk-cache] save skipped: %zu bytes exceeds %zu MiB\n", n, limit >> 20);
            return 0;
        }
        size_t capacity = n + (n >> 4);
        if (capacity > limit) capacity = limit;
        void *data = malloc(capacity);
        if (!data) {
            LOG("[vk-cache] save skipped: cannot allocate %zu bytes\n", capacity);
            return 0;
        }
        n = capacity;
        VkResult r = vkGetPipelineCacheData(dev, cache, &n, data);
        bool ok = r == VK_SUCCESS && n <= capacity && vk_backend_cache_compatible(data, n, props) &&
                  ulan_pcache_replace(data, n);
        free(data);
        if (ok) return n;
        if (r != VK_INCOMPLETE || capacity == limit) break;
    }
    LOG("[vk-cache] snapshot failed, keeping previous file\n");
    return 0;
}

static void ulan_pcache_save(VkDevice dev, VkPipelineCache cache, const VkPhysicalDeviceProperties *props) {
    static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
    if (!cache) return;
    pthread_mutex_lock(&lock);
    size_t written = ulan_pcache_snapshot(dev, cache, props);
    pthread_mutex_unlock(&lock);
    if (written) LOG("[vk-cache] saved %zu bytes\n", written);
}
