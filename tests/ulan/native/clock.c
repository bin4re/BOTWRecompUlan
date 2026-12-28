// Standalone Vulkan clock check. No game, display or driver-specific ioctl needed.
// VK_DRIVER_FILES=/absolute/path/to/driver.json python3 tests/ulan/native/clock.py
// A GPU timestamp must fall between the host's queue submission and fence wait.
// The intersection of all pairwise bounds tests a constant tick rate. Host time
// here bounds the tick period, never the duration of a render or dispatch.
#define _POSIX_C_SOURCE 200809L
#include <vulkan/vulkan.h>
#include <errno.h>
#include <float.h>
#include <inttypes.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define CHECK(expr) do { VkResult result = (expr); if (result != VK_SUCCESS) { \
    fprintf(stderr, "%s: VkResult=%d\n", #expr, result); exit(1); } } while (0)

static uint64_t now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC_RAW, &t)) { perror("clock_gettime"); exit(1); }
    return (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}

static void pause_ms(unsigned ms) {
    struct timespec t = {.tv_nsec = ms * 1000000L};
    while (nanosleep(&t, &t)) if (errno != EINTR) { perror("nanosleep"); exit(1); }
}

static bool calibration_available(VkInstance instance, VkPhysicalDevice gpu) {
    uint32_t n = 0;
    CHECK(vkEnumerateDeviceExtensionProperties(gpu, NULL, &n, NULL));
    VkExtensionProperties *props = calloc(n, sizeof(*props));
    if (!props) return false;
    CHECK(vkEnumerateDeviceExtensionProperties(gpu, NULL, &n, props));
    bool found = false;
    for (uint32_t i = 0; i < n; ++i)
        if (!strcmp(props[i].extensionName, VK_EXT_CALIBRATED_TIMESTAMPS_EXTENSION_NAME)) found = true;
    free(props);
    if (!found) return false;
    PFN_vkGetPhysicalDeviceCalibrateableTimeDomainsEXT domains = (PFN_vkGetPhysicalDeviceCalibrateableTimeDomainsEXT)
        vkGetInstanceProcAddr(instance, "vkGetPhysicalDeviceCalibrateableTimeDomainsEXT");
    VkTimeDomainEXT list[16];
    n = 16;
    if (!domains || domains(gpu, &n, list) != VK_SUCCESS) return false;
    for (uint32_t i = 0; i < n; ++i) if (list[i] == VK_TIME_DOMAIN_DEVICE_EXT) return true;
    return false;
}

typedef struct { uint64_t lo, hi, ticks; } Sample;

static bool estimate(const char *source, const Sample *s, int n, uint64_t mask, double advertised) {
    double low = 0, high = DBL_MAX;
    for (int j = 1; j < n; ++j) {
        for (int i = 0; i < j; ++i) {
            uint64_t diff = (s[j].ticks - s[i].ticks) & mask;
            if (!diff || diff > mask / 2 || s[j].lo < s[i].hi) {
                printf("%s: clock stalled, reversed or ambiguous wrap at samples %d,%d\n", source, i, j);
                return false;
            }
            double a = (double)(s[j].lo - s[i].hi) / diff, b = (double)(s[j].hi - s[i].lo) / diff;
            if (a > low) low = a;
            if (b < high) high = b;
        }
    }
    if (low > high || low <= 0 || high > low * 1.01) {
        printf("%s: inconsistent or imprecise clock, bounds %.9g..%.9g ns/tick\n", source, low, high);
        return false;
    }
    double mid = (low + high) / 2;
    printf("%s: %.9f..%.9f ns/tick, estimated %.9f ns/tick (%.6f MHz), advertised=%s\n", source,
           low, high, mid, 1000 / mid, advertised <= 0 ? "missing" :
           advertised >= low && advertised <= high ? "consistent" : "outside bounds");
    if (!strcmp(source, "query")) printf("query_period_estimate_ns=%.9f\n", mid);
    return true;
}

int main(void) {
    VkApplicationInfo app = {.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO, .apiVersion = VK_API_VERSION_1_1};
    VkInstanceCreateInfo ci = {.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, .pApplicationInfo = &app};
    VkInstance instance;
    CHECK(vkCreateInstance(&ci, NULL, &instance));
    uint32_t count = 0;
    CHECK(vkEnumeratePhysicalDevices(instance, &count, NULL));
    if (count != 1) { fprintf(stderr, "Select one GPU with VK_DRIVER_FILES (found %u)\n", count); return 1; }
    VkPhysicalDevice gpu;
    CHECK(vkEnumeratePhysicalDevices(instance, &count, &gpu));
    VkPhysicalDeviceProperties props;
    vkGetPhysicalDeviceProperties(gpu, &props);
    vkGetPhysicalDeviceQueueFamilyProperties(gpu, &count, NULL);
    VkQueueFamilyProperties *families = calloc(count, sizeof(*families));
    if (!families) return 1;
    vkGetPhysicalDeviceQueueFamilyProperties(gpu, &count, families);
    uint32_t family = 0;
    while (family < count && !(families[family].queueFlags & VK_QUEUE_GRAPHICS_BIT)) ++family;
    uint32_t bits = family < count ? families[family].timestampValidBits : 0;
    free(families);
    printf("%s graphics_queue=%u valid_bits=%u timestampPeriod=%.9g\n", props.deviceName, family, bits,
           props.limits.timestampPeriod);
    if (!bits || bits > 64) { puts("SKIP graphics timestamps unavailable"); vkDestroyInstance(instance, NULL); return 0; }
    uint64_t mask = UINT64_MAX >> (64 - bits);
    float priority = 1;
    VkDeviceQueueCreateInfo qci = {.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, .queueFamilyIndex = family,
                                    .queueCount = 1, .pQueuePriorities = &priority};
    const char *ext = VK_EXT_CALIBRATED_TIMESTAMPS_EXTENSION_NAME;
    bool calibrate = calibration_available(instance, gpu);
    VkDeviceCreateInfo dci = {.sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, .queueCreateInfoCount = 1,
                              .pQueueCreateInfos = &qci, .enabledExtensionCount = calibrate, .ppEnabledExtensionNames = &ext};
    VkDevice device;
    CHECK(vkCreateDevice(gpu, &dci, NULL, &device));
    PFN_vkGetCalibratedTimestampsEXT read_clock = calibrate ? (PFN_vkGetCalibratedTimestampsEXT)
        vkGetDeviceProcAddr(device, "vkGetCalibratedTimestampsEXT") : NULL;
    VkCalibratedTimestampInfoEXT domain = {.sType = VK_STRUCTURE_TYPE_CALIBRATED_TIMESTAMP_INFO_EXT,
                                          .timeDomain = VK_TIME_DOMAIN_DEVICE_EXT};
    VkQueue queue;
    vkGetDeviceQueue(device, family, 0, &queue);
    VkCommandPoolCreateInfo pci = {.sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, .queueFamilyIndex = family};
    VkCommandPool pool;
    CHECK(vkCreateCommandPool(device, &pci, NULL, &pool));
    VkCommandBufferAllocateInfo ai = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, .commandPool = pool,
                                       .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY, .commandBufferCount = 1};
    VkCommandBuffer cb;
    CHECK(vkAllocateCommandBuffers(device, &ai, &cb));
    VkQueryPoolCreateInfo qi = {.sType = VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO, .queryType = VK_QUERY_TYPE_TIMESTAMP,
                                .queryCount = 1};
    VkQueryPool queries;
    CHECK(vkCreateQueryPool(device, &qi, NULL, &queries));
    VkFenceCreateInfo fi = {.sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    VkFence fence;
    CHECK(vkCreateFence(device, &fi, NULL, &fence));
    VkCommandBufferBeginInfo begin = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    CHECK(vkBeginCommandBuffer(cb, &begin));
    vkCmdResetQueryPool(cb, queries, 0, 1);
    vkCmdWriteTimestamp(cb, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, queries, 0);
    CHECK(vkEndCommandBuffer(cb));
    VkSubmitInfo submit = {.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO, .commandBufferCount = 1, .pCommandBuffers = &cb};
    enum { N = 15 };
    Sample stamps[N] = {0}, calibrated[N] = {0};
    for (int i = 0; i < N; ++i) {
        if (i) pause_ms(i <= 10 ? 25 : 150);
        stamps[i].lo = now();
        CHECK(vkQueueSubmit(queue, 1, &submit, fence));
        CHECK(vkWaitForFences(device, 1, &fence, VK_TRUE, 1000000000ull));
        stamps[i].hi = now();
        CHECK(vkGetQueryPoolResults(device, queries, 0, 1, sizeof(uint64_t), &stamps[i].ticks, sizeof(uint64_t), VK_QUERY_RESULT_64_BIT));
        CHECK(vkResetFences(device, 1, &fence));
        if (read_clock) {
            uint64_t deviation;
            calibrated[i].lo = now();
            if (read_clock(device, 1, &domain, &calibrated[i].ticks, &deviation) != VK_SUCCESS) read_clock = NULL;
            calibrated[i].hi = now();
        }
        printf("sample %d host_ns=%" PRIu64 "..%" PRIu64 " ticks=%" PRIu64, i,
               stamps[i].lo - stamps[0].lo, stamps[i].hi - stamps[0].lo, stamps[i].ticks);
        if (read_clock) printf(" calibrated=%" PRIu64, calibrated[i].ticks);
        putchar('\n');
    }
    if (read_clock) estimate("calibration", calibrated, N, mask, props.limits.timestampPeriod);
    else puts("calibration extension unavailable");
    bool ok = estimate("query", stamps, N, mask, props.limits.timestampPeriod);
    vkDestroyFence(device, fence, NULL);
    vkDestroyCommandPool(device, pool, NULL);
    vkDestroyQueryPool(device, queries, NULL);
    vkDestroyDevice(device, NULL);
    vkDestroyInstance(instance, NULL);
    if (!ok) puts("GPU time unavailable: do not infer a period from this run");
    return 0;
}
