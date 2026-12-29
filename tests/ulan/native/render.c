// Reuse the byte-backed Android mocks with Vulkan SDK function pointers on Linux.
#include <sys/resource.h>
#define main render_tests
#include "test_rt_load_upload.c"
#undef main

// The mock records render passes outside gameplay. The host cache tests cover
// world, menu and event transitions separately.
bool widescreen_world_play(void) { return false; }
bool framepace_in_event(void) { return false; }

static void test_direct_cs(void) {
    g_vk.props.limits.maxStorageBufferRange = 4096;
    gmem_buf = (VkBuffer)(uintptr_t)1;
    gmem_placed = true;
    gmem_size = 4096;
    gfast_n = 3;
    memset(gmap_tab, 0xaa, sizeof gmap_tab);
    assert(!prepare_direct_cs());
    ulan_direct_cs = true;
    gmem_size++;
    assert(!prepare_direct_cs());
    gmem_size = 0;
    assert(!prepare_direct_cs());
    gmem_size = 4096;
    g_vk.host_import = true;
    assert(!prepare_direct_cs());
    g_vk.host_import = false;
    gmem_placed = false;
    assert(!prepare_direct_cs());
    gmem_placed = true;
    g_debug_frame = true;
    assert(!prepare_direct_cs());
    g_debug_frame = false;
    assert(gfast_n == 3 && gmap_tab[0] == 0xaaaaaaaau && !direct_dispatches);
    assert(prepare_direct_cs() && !gfast_n && direct_dispatches == 1);
    for (size_t i = 0; i < sizeof gmap_tab / sizeof gmap_tab[0]; i++) assert(!gmap_tab[i]);
    gmem_buf = VK_NULL_HANDLE;
    assert(!prepare_direct_cs());
    gmem_placed = ulan_direct_cs = false;
    gmem_size = direct_dispatches = 0;
    g_vk.props.limits.maxStorageBufferRange = 0;
}

static void test_feedback_guards(void) {
    assert(!snapshots_live());
    for (int i = 0; i < 8; ++i) {
        snap_ok[i] = true;
        assert(snapshots_live());
        snap_ok[i] = false;
    }
    assert(!snapshots_live());
    bool old_dirty = st.rt_dirty, old_pass = in_pass;
    st.rt_dirty = false;
    in_pass = true;
    need_slot5();
    assert(!st.rt_dirty);
    pass_omit5 = true;
    in_pass = false;
    need_slot5();
    assert(!st.rt_dirty);
    in_pass = true;
    need_slot5();
    need_slot5();
    assert(st.rt_dirty && slot5_reopened == 1);
    st.rt_dirty = old_dirty;
    in_pass = old_pass;
    pass_omit5 = false;
    slot5_reopened = 0;
}

static VkResult result;
static VkResult VKAPI_CALL counter_error(VkDevice d, VkSemaphore sem, uint64_t *v) {
    *v = UINT64_MAX;
    return VK_ERROR_DEVICE_LOST;
}

static VkResult VKAPI_CALL wait_mock(VkDevice d, const VkSemaphoreWaitInfo *info, uint64_t timeout) {
    assert(timeout == 10000000000ull && *info->pValues == 8);
    return result;
}

int main(int argc, char **argv) {
    seq_thread = 0;
    if (argc == 1) { test_direct_cs(); test_feedback_guards(); return render_tests(); }
    struct rlimit zero = {0, 0};
    assert(!setrlimit(RLIMIT_CORE, &zero));
    result = atoi(argv[1]);
    g_vk.props.vendorID = strtoul(argv[2], NULL, 0);
    vkWaitSemaphores = wait_mock;
    submit_seq = 6;
    for (int i = 0; i < DL_CAP; ++i) dl_note("old");
    if (getenv("LARECOMP_VK_DEVLOST_TRACE")) assert(dl_on == atoi(getenv("LARECOMP_VK_DEVLOST_TRACE")));
    submit_seq = 7;
    for (int i = 0; i < 405; ++i) dl_note("event %d", i);
    assert(vk_completed_seq() == 7 && atomic_load(&done_cached) == 7);
    submit_seq = 8;
    vkGetSemaphoreCounterValue = counter_error;
    assert(vk_completed_seq() == 7 && atomic_load(&done_cached) == 7);
    atomic_store(&seq_thread_error, VK_ERROR_OUT_OF_HOST_MEMORY);
    assert(seq_wait_done(8) == VK_ERROR_OUT_OF_HOST_MEMORY);
    atomic_store(&seq_thread_error, VK_SUCCESS);
    vk_wait_seq(8);
    assert(result == VK_SUCCESS && atomic_load(&done_cached) == 8);
    return 0;
}
