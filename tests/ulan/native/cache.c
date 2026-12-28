
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <sys/mman.h>
#include <unistd.h>
#define U3_SHADER 1u
#define U3_UPLOAD 2u
static unsigned ulan3;
static uint64_t update_calls, update_checks, guest_hits, prefix_bytes, stat_cb_copied, hash_hits, hash_misses,
    seq = 1;
typedef struct {
    void *ptr;
} VkSpan;
static unsigned char guest[12 << 20] __attribute__((aligned(16384)));
static unsigned char pool[48 << 20];
static size_t used;
static uint64_t vk_pending_seq(void) { return seq; }
static void cbwin_cache_drop(void) {}
static VkSpan vk_transient_copy(const void *p, uint64_t n, unsigned align) {
    assert(align == 256 && used + n < sizeof pool);
    void *dest = pool + used;
    memcpy(dest, p, n);
    used += n;
    return (VkSpan){dest};
}
static unsigned early_us = 9000, first_us = 9000, cur_sub;
static bool prof, trace_ticks;
#define LOG(...) fprintf(stderr, __VA_ARGS__)
static uint64_t early_count, early_total;
static uint64_t early_start, early_draws, early_frame, cum_draws = 128, g_scene_frame = 50, frame_id = 50,
                                                       now = 9000000;
static bool in_pass = true, g_debug_frame, g_gpuprof_frame, menu, event, world = true;
static int g_game_version = 190;
static struct { bool main_begun; } subs[] = {{true}};
static uint64_t plat_now_ns(void) { return now; }
static uint64_t renderer_present_count(void) { return frame_id; }
static bool no_chunks_now(void) { return menu; }
bool widescreen_world_play(void) { return world; }
bool framepace_in_event(void) { return event; }
static int calls;
static void renderer_submit(void) { calls++; }
static int first_ab = -1;
#define AB(x) (strcmp((x), "first") == 0 ? first_ab : -1)

// Generated in a temporary directory from the working tree at test time.
#include "cache.inc"
static uint64_t testhash(uint64_t fs) {
    static uint64_t last_fs, last_hash;
#include "hash.inc"
    return last_hash;
}
static uintptr_t address(unsigned pos) { return (uintptr_t)guest + pos; }
static void read_range(unsigned pos, unsigned len) {
    assert(pos + len <= sizeof guest);
    VkSpan s = guest_copy(address(pos), len);
    assert(!memcmp(s.ptr, guest + pos, len));
}
static void write_range(unsigned pos, unsigned len) {
    assert(pos + len <= sizeof guest);
    memset(guest + pos, guest[pos] + 1, len);
    guest_copy_invalidate(address(pos), address(pos + len));
}
static void next(void) {
    seq++;
    used = 0;
}
int main(void) {
    menu = true;
    submit_at_target_change();
    menu = false;
    event = true;
    submit_at_target_change();
    event = false;
    world = false;
    submit_at_target_change();
    world = true;
    now--;
    submit_at_target_change();
    now++;
    in_pass = false;
    submit_at_target_change();
    in_pass = true;
    assert(!calls);
    for (int i = 0; i < 8; i++) {
        submit_at_target_change();
    }
    assert(calls == 3);
    frame_id++;
    submit_at_target_change();
    assert(calls == 4);
    first_us = 2500;
    frame_id++;
    g_scene_frame = frame_id;
    now = 2499999;
    submit_at_target_change();
    assert(calls == 4);
    now++;
    cum_draws = 127;
    submit_at_target_change();
    assert(calls == 4);
    cum_draws++;
    first_ab = 0;
    submit_at_target_change();
    assert(calls == 4);
    first_ab = 1;
    submit_at_target_change();
    assert(calls == 5);
    first_ab = -1;
    now = 8999999;
    submit_at_target_change();
    assert(calls == 5);
    now++;
    submit_at_target_change();
    assert(calls == 6);
    early_us = 0;
    frame_id++;
    submit_at_target_change();
    assert(calls == 6);
    size_t page = sysconf(_SC_PAGESIZE);
    unsigned char *p = mmap(0, page * 3, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    assert(p != MAP_FAILED && !mprotect(p + page, page, PROT_READ | PROT_WRITE));
    ulan3 = 3;
    for (size_t n = 1; n < page; n += n < 4096 ? 1 : 127) {
        unsigned char *q = p + page * 2 - n;
        if (used + n >= sizeof pool)
            next();
        memset(q, 77, n);
        VkSpan r = guest_copy((uintptr_t)q, n);
        assert(!memcmp(r.ptr, q, n));
        guest_copy_invalidate((uintptr_t)q, (uintptr_t)q + 1);
    }
    assert(testhash((uintptr_t)p + 2 * page - 512 - 0x30) ==
           hmix(1469598103934665603ull, p + 2 * page - 512, 512));
    assert(!munmap(p, page * 3));
    puts("PASS guard pages and submission guards");
    for (unsigned mode = 0; mode <= 3; mode++) {
        ulan3 = mode;
        next();
        hash_hits = hash_misses = prefix_bytes = guest_hits = update_checks = update_calls = 0;
        for (int i = 0; i < 12000; i++) {
            read_range(2048, 64);
            write_range(2050, 4);
            read_range(2048, 64);
        }
        read_range(4096, 128);
        write_range(4096, 1);
        read_range(4096, 128);
        for (unsigned n = 1; n <= (1 << 20); n *= 2) {
            next();
            unsigned pos = 16384 - 1;
            read_range(pos, n);
            read_range(pos, n / 2 + 1);
            write_range(pos + n - 1, 2);
            read_range(pos, n);
            write_range(0, 6 << 20);
            read_range(pos, n);
        }
        for (int round = 0; round < 300; round++) {
            next();
            unsigned pos[48], len[48];
            for (int i = 0; i < 48; i++) {
                pos[i] = rand() % (9 << 20);
                len[i] = 1 + rand() % 4096;
            }
            for (int j = 0; j < 320; j++) {
                unsigned k = rand() % 48, x = pos[k], z = len[k];
                if (j % 97 == 0)
                    guest_copy_flush();
                if (j % 13 == 0)
                    write_range(x + rand() % z, 1 + rand() % 5000);
                if (j % 47 == 0)
                    read_range(x, 131073);
                read_range(x, z);
                read_range(x, 1 + rand() % z);
            }
            for (int k = 0; k < 48; k++)
                read_range(pos[k], len[k]);
        }
        for (int i = 0; i < 10000; i++) {
            unsigned x = (i % 63) * 1024;
            if (i % 543 == 0)
                guest[x + 55]++;
            assert(testhash(address(x)) == hmix(1469598103934665603ull, guest + x + 0x30, 512));
        }
        assert(guest_hits > 0 && update_calls > 0);
        // Only the indexed path calls copy_invalidate_page. The fallback scans
        // active slots directly and must never reuse shorter prefixes.
        if (mode & U3_UPLOAD)
            assert(update_checks && prefix_bytes);
        else
            assert(!update_checks && !prefix_bytes);
        if (mode & U3_SHADER)
            assert(hash_hits && hash_misses);
        else
            assert(!hash_hits && !hash_misses);
        printf("PASS mode=%u checks=%lu hits=%lu prefix=%lu hash=%lu/%lu\n", mode, update_checks, guest_hits,
               prefix_bytes, hash_hits, hash_misses);
    }
}
