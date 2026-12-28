#include "nvn/vulkan/textures.c"
#include <assert.h>
#include <stdio.h>
#define TRY(x)                                                                                               \
    do {                                                                                                     \
        VkResult r_ = (x);                                                                                   \
        if (r_ != VK_SUCCESS) {                                                                              \
            fprintf(stderr, "%s failed %d\n", #x, r_);                                                       \
            exit(1);                                                                                         \
        }                                                                                                    \
    } while (0)
static VkDevice dev;
static VkPhysicalDevice gpu;
static VkQueue queue;
static VkCommandPool pool;
static void check(VkFormat base, VkFormat view, int nvn, unsigned w, unsigned h, unsigned lv, unsigned ew,
                  unsigned eh) {
    TexBackend b = {.format = base, .width = w, .height = h};
    AttachmentViewInfo a = attachment_info(&b, view, lv, nvn_format_info(nvn));
    assert(a.width == ew && a.height == eh && a.format == view);
}
static void exercise(VkFormat base, VkFormat view, unsigned nvn, unsigned lv) {
    TexBackend b = {.format = base, .width = 262, .height = 40};
    AttachmentViewInfo a = attachment_info(&b, view, lv, nvn_format_info(nvn));
    // Never submit a potentially oversized area if the extent calculation regresses.
    unsigned w = (262u >> lv), h = (40u >> lv);
    assert(a.width == (w + 3) / 4 && a.height == (h + 3) / 4 && a.format == view);
    VkImageCreateInfo ci = {.sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,
                            .flags = VK_IMAGE_CREATE_MUTABLE_FORMAT_BIT |
                                     VK_IMAGE_CREATE_BLOCK_TEXEL_VIEW_COMPATIBLE_BIT |
                                     VK_IMAGE_CREATE_EXTENDED_USAGE_BIT,
                            .imageType = VK_IMAGE_TYPE_2D,
                            .format = base,
                            .extent = {262, 40, 1},
                            .mipLevels = 4,
                            .arrayLayers = 1,
                            .samples = 1,
                            .tiling = VK_IMAGE_TILING_OPTIMAL,
                            .usage = VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT |
                                     VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT};
    VkImageFormatProperties props;
    TRY(vkGetPhysicalDeviceImageFormatProperties(gpu, base, ci.imageType, ci.tiling, ci.usage, ci.flags,
                                                 &props));
    TRY(vkCreateImage(dev, &ci, NULL, &b.image));
    VkMemoryRequirements mr;
    vkGetImageMemoryRequirements(dev, b.image, &mr);
    VkMemoryAllocateInfo mi = {.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
                               .allocationSize = mr.size,
                               .memoryTypeIndex = __builtin_ctz(mr.memoryTypeBits)};
    VkDeviceMemory m;
    TRY(vkAllocateMemory(dev, &mi, NULL, &m));
    TRY(vkBindImageMemory(dev, b.image, m, 0));
    VkImageViewUsageCreateInfo sampled = {.sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_USAGE_CREATE_INFO,
                                          .usage = VK_IMAGE_USAGE_SAMPLED_BIT};
    VkImageViewCreateInfo vi = {.sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO,
                                .pNext = &sampled,
                                .image = b.image,
                                .viewType = VK_IMAGE_VIEW_TYPE_2D,
                                .format = base,
                                .subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 4, 0, 1}};
    VkImageView sv, v;
    TRY(vkCreateImageView(dev, &vi, NULL, &sv));
    vi.pNext = NULL;
    vi.format = view;
    vi.subresourceRange.baseMipLevel = lv;
    vi.subresourceRange.levelCount = 1;
    TRY(vkCreateImageView(dev, &vi, NULL, &v));
    VkAttachmentDescription ad = {.format = view,
                                  .samples = 1,
                                  .loadOp = VK_ATTACHMENT_LOAD_OP_CLEAR,
                                  .storeOp = VK_ATTACHMENT_STORE_OP_STORE,
                                  .initialLayout = VK_IMAGE_LAYOUT_UNDEFINED,
                                  .finalLayout = VK_IMAGE_LAYOUT_GENERAL};
    VkAttachmentReference ar = {0, VK_IMAGE_LAYOUT_GENERAL};
    VkSubpassDescription sd = {.colorAttachmentCount = 1, .pColorAttachments = &ar};
    VkRenderPassCreateInfo ri = {.sType = VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO,
                                 .attachmentCount = 1,
                                 .pAttachments = &ad,
                                 .subpassCount = 1,
                                 .pSubpasses = &sd};
    VkRenderPass rp;
    TRY(vkCreateRenderPass(dev, &ri, NULL, &rp));
    VkFramebufferCreateInfo fi = {.sType = VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO,
                                  .renderPass = rp,
                                  .attachmentCount = 1,
                                  .pAttachments = &v,
                                  .width = a.width,
                                  .height = a.height,
                                  .layers = 1};
    VkFramebuffer fb;
    TRY(vkCreateFramebuffer(dev, &fi, NULL, &fb));
    VkCommandBufferAllocateInfo ai = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
                                      .commandPool = pool,
                                      .commandBufferCount = 1};
    VkCommandBuffer cb;
    TRY(vkAllocateCommandBuffers(dev, &ai, &cb));
    VkCommandBufferBeginInfo bi = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    TRY(vkBeginCommandBuffer(cb, &bi));
    VkClearValue cv = {0};
    VkRenderPassBeginInfo rb = {.sType = VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO,
                                .renderPass = rp,
                                .framebuffer = fb,
                                .renderArea = {{0, 0}, {a.width, a.height}},
                                .clearValueCount = 1,
                                .pClearValues = &cv};
    vkCmdBeginRenderPass(cb, &rb, VK_SUBPASS_CONTENTS_INLINE);
    vkCmdEndRenderPass(cb);
    TRY(vkEndCommandBuffer(cb));
    VkSubmitInfo si = {
        .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO, .commandBufferCount = 1, .pCommandBuffers = &cb};
    TRY(vkQueueSubmit(queue, 1, &si, VK_NULL_HANDLE));
    TRY(vkQueueWaitIdle(queue));
    printf("OK base=%d view=%d mip=%u area=%ux%u\n", base, view, lv, a.width, a.height);
    vkFreeCommandBuffers(dev, pool, 1, &cb);
    vkDestroyFramebuffer(dev, fb, NULL);
    vkDestroyRenderPass(dev, rp, NULL);
    vkDestroyImageView(dev, v, NULL);
    vkDestroyImageView(dev, sv, NULL);
    vkDestroyImage(dev, b.image, NULL);
    vkFreeMemory(dev, m, NULL);
}
int main(void) {
    check(VK_FORMAT_BC1_RGBA_UNORM_BLOCK, VK_FORMAT_R16G16B16A16_UINT, 0x41, 262, 40, 0, 66, 10);
    check(VK_FORMAT_BC1_RGBA_UNORM_BLOCK, VK_FORMAT_R16G16B16A16_UINT, 0x41, 262, 40, 1, 33, 5);
    check(VK_FORMAT_BC1_RGBA_UNORM_BLOCK, VK_FORMAT_R16G16B16A16_UINT, 0x41, 9, 7, 1, 1, 1);
    check(VK_FORMAT_BC1_RGBA_UNORM_BLOCK, VK_FORMAT_R16G16B16A16_UINT, 0x41, 262, 40, 8, 1, 1);
    check(VK_FORMAT_ASTC_5x4_UNORM_BLOCK, VK_FORMAT_R32G32B32A32_UINT, 0x7a, 262, 41, 0, 53, 11);
    check(VK_FORMAT_R8G8B8A8_UNORM, VK_FORMAT_R8G8B8A8_UNORM, 0x41, 262, 40, 0, 262, 40);
    check(VK_FORMAT_R8G8B8A8_UNORM, VK_FORMAT_R8G8B8A8_UNORM, 0x25, 1280, 720, 1, 640, 360);
    check(VK_FORMAT_BC1_RGBA_UNORM_BLOCK, VK_FORMAT_BC1_RGBA_SRGB_BLOCK, 0x41, 262, 40, 0, 262, 40);
    puts("PASS 8 extent tests");
    const char *layer = "VK_LAYER_KHRONOS_validation";
    VkApplicationInfo app = {.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO, .apiVersion = VK_API_VERSION_1_3};
    VkInstanceCreateInfo ci = {.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
                               .pApplicationInfo = &app,
                               .enabledLayerCount = getenv("ULAN_VALIDATE") ? 1u : 0u,
                               .ppEnabledLayerNames = &layer};
    VkInstance instance;
    TRY(vkCreateInstance(&ci, NULL, &instance));
    uint32_t n = 1;
    TRY(vkEnumeratePhysicalDevices(instance, &n, &gpu));
    assert(n == 1);
    VkPhysicalDeviceProperties props;
    vkGetPhysicalDeviceProperties(gpu, &props);
    printf("%s vendor=%x\n", props.deviceName, props.vendorID);
    assert(props.vendorID == 0x13b5);
    uint32_t count = 0;
    vkGetPhysicalDeviceQueueFamilyProperties(gpu, &count, NULL);
    assert(count);
    VkQueueFamilyProperties *families = calloc(count, sizeof(*families));
    assert(families);
    vkGetPhysicalDeviceQueueFamilyProperties(gpu, &count, families);
    uint32_t family = 0;
    while (family < count && !(families[family].queueFlags & VK_QUEUE_GRAPHICS_BIT))
        family++;
    free(families);
    assert(family < count);
    float prio = 1;
    VkDeviceQueueCreateInfo qi = {.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,
                                  .queueFamilyIndex = family,
                                  .queueCount = 1,
                                  .pQueuePriorities = &prio};
    VkPhysicalDeviceFeatures enabled = {.textureCompressionBC = VK_TRUE};
    VkDeviceCreateInfo di = {.sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,
                             .queueCreateInfoCount = 1,
                             .pQueueCreateInfos = &qi,
                             .pEnabledFeatures = &enabled};
    TRY(vkCreateDevice(gpu, &di, NULL, &dev));
    vkGetDeviceQueue(dev, family, 0, &queue);
    VkCommandPoolCreateInfo pi = {.sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
                                  .queueFamilyIndex = family};
    TRY(vkCreateCommandPool(dev, &pi, NULL, &pool));
    assert(block_attachment_image(&props, VK_FORMAT_BC1_RGBA_UNORM_BLOCK, VK_IMAGE_TYPE_2D, 1));
    assert(!block_attachment_image(&props, VK_FORMAT_R8G8B8A8_UNORM, VK_IMAGE_TYPE_2D, 1));
    assert(!block_attachment_image(&props, VK_FORMAT_BC1_RGBA_UNORM_BLOCK, VK_IMAGE_TYPE_2D, 4));
    assert(!block_attachment_image(&props, VK_FORMAT_BC1_RGBA_UNORM_BLOCK, VK_IMAGE_TYPE_1D, 1));
    exercise(VK_FORMAT_BC1_RGBA_UNORM_BLOCK, VK_FORMAT_R16G16B16A16_UINT, 0x41, 0);
    exercise(VK_FORMAT_BC4_UNORM_BLOCK, VK_FORMAT_R16G16B16A16_UINT, 0x49, 0);
    exercise(VK_FORMAT_BC4_UNORM_BLOCK, VK_FORMAT_R16G16B16A16_UINT, 0x49, 1);
    exercise(VK_FORMAT_BC3_UNORM_BLOCK, VK_FORMAT_R32G32B32A32_UINT, 0x44, 2);
    vkDestroyCommandPool(dev, pool, NULL);
    vkDestroyDevice(dev, NULL);
    vkDestroyInstance(instance, NULL);
    return 0;
}
