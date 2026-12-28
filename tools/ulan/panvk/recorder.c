#define _GNU_SOURCE
#include "diag.h"
#include <vulkan/vulkan.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

enum { CAP = 32768 };
struct row {
    uint64_t id, ns;
    char s[232];
    uint64_t commit;
};
_Static_assert(sizeof(struct row) == 256, "row layout");
static struct row *ring;
static _Atomic uint64_t serial;
static uint64_t (*frame)(void), (*pending)(void);
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static struct queue {
    void *ptr;
    uint64_t base;
    int known;
    void (*sample)(void *, const char *);
} qs[16];
static struct cb {
    const void *ptr;
    unsigned count;
    int valid;
} cbs[4096];
static pid_t owner;

__attribute__((constructor)) static void start(void) {
    const char *path = getenv("ULAN_RING");
    if (!path || !*path)
        return;
    int fd = open(path, O_CREAT | O_EXCL | O_RDWR | O_CLOEXEC, 0600);
    if (fd < 0) {
        perror("ULAN_RING");
        _exit(125);
    }
    size_t size = CAP * sizeof(*ring);
    int e = posix_fallocate(fd, 0, size);
    if (e) {
        errno = e;
        perror("allocate ring");
        _exit(125);
    }
    ring = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (ring == MAP_FAILED) {
        perror("mmap ring");
        _exit(125);
    }
    owner = getpid();
    frame = dlsym(RTLD_DEFAULT, "renderer_present_count");
    pending = dlsym(RTLD_DEFAULT, "vk_pending_seq");
    fprintf(stderr, "[tile-diag] pid=%d frame=%d seq=%d\n", owner, !!frame, !!pending);
    unsetenv("LD_PRELOAD");
    unsetenv("ULAN_RING");
    td_log(NULL, "START pid=%d", owner);
}
void td_log(const void *p, const char *fmt, ...) {
    if (!ring || getpid() != owner)
        return;
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    uint64_t n = atomic_fetch_add_explicit(&serial, 1, memory_order_relaxed) + 1;
    struct row *r = &ring[(n - 1) % CAP];
    __atomic_store_n(&r->commit, 0, __ATOMIC_SEQ_CST);
    r->id = n;
    r->ns = (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
    int k = snprintf(r->s, sizeof r->s, "%lx ", (unsigned long)p);
    va_list ap;
    va_start(ap, fmt);
    int len = vsnprintf(r->s + k, sizeof r->s - k, fmt, ap);
    va_end(ap);
    if (len < 0 || len + k >= (int)sizeof r->s)
        strcpy(r->s + k, "TRUNCATED");
    __atomic_store_n(&r->commit, n, __ATOMIC_RELEASE);
}
void td_queue(void *p, void (*sample)(void *, const char *)) {
    pthread_mutex_lock(&lock);
    for (unsigned i = 0; i < 16; i++)
        if (!qs[i].ptr) {
            qs[i] = (struct queue){p, 1, 1, sample};
            break;
        }
    td_log(p, "QUEUE");
    pthread_mutex_unlock(&lock);
}
void td_untrack(void *p) {
    pthread_mutex_lock(&lock);
    for (unsigned i = 0; i < 16; i++)
        if (qs[i].ptr == p)
            qs[i] = (struct queue){0};
    td_log(p, "DESTROY");
    pthread_mutex_unlock(&lock);
}
static struct cb *lookup(const void *p) {
    unsigned h = ((uintptr_t)p >> 5) % 4096;
    for (unsigned i = 0; i < 4096; i++) {
        struct cb *c = &cbs[(h + i) % 4096];
        if (!c->ptr || c->ptr == p)
            return c;
    }
    return NULL;
}
void td_begin(const void *p, unsigned level) {
    pthread_mutex_lock(&lock);
    struct cb *c = lookup(p);
    if (c)
        *c = (struct cb){p, 0, 1};
    td_log(p, "BEGIN level=%u", level);
    pthread_mutex_unlock(&lock);
}
void td_end(const void *p, unsigned count, int valid) {
    pthread_mutex_lock(&lock);
    struct cb *c = lookup(p);
    valid = valid && c && c->ptr == p && c->valid;
    if (c)
        *c = (struct cb){p, count, valid};
    td_log(p, "END n=%u valid=%d", count, valid);
    pthread_mutex_unlock(&lock);
}
void td_submit(const void *q, const void *p) {
    pthread_mutex_lock(&lock);
    struct cb *c = lookup(p);
    struct queue *s = NULL;
    for (unsigned i = 0; i < 16; i++)
        if (qs[i].ptr == q)
            s = &qs[i];
    if (s && (!c || !c->ptr || !c->valid))
        s->known = 0;
    unsigned n = (c && c->ptr) ? c->count : 0;
    td_log(p, "SEND q=%lx base=%lu n=%u valid=%d", (unsigned long)q, s ? s->base : 0, n, s && s->known);
    if (s)
        s->base += n;
    pthread_mutex_unlock(&lock);
}
static void lost(const char *where) {
    td_log(NULL, "LOST where=%s", where);
    if (!ring)
        return;
    if (!pthread_mutex_trylock(&lock)) {
        for (unsigned i = 0; i < 16; i++)
            if (qs[i].ptr && qs[i].sample)
                qs[i].sample(qs[i].ptr, "lost");
        pthread_mutex_unlock(&lock);
    }
    msync(ring, sizeof(*ring) * CAP, MS_SYNC);
}
#define NEXT(fn)                                                                                             \
    __typeof__(&fn) real = (__typeof__(&fn))dlsym(RTLD_NEXT, #fn);                                           \
    if (!real) {                                                                                             \
        fprintf(stderr, "missing %s\n", #fn);                                                                \
        abort();                                                                                             \
    }
VkResult vkQueueSubmit2(VkQueue q, uint32_t n, const VkSubmitInfo2 *s, VkFence f) {
    NEXT(vkQueueSubmit2);
    uint64_t seq = pending ? pending() : 0, fr = frame ? frame() : 0;
    for (unsigned i = 0; i < n; i++)
        for (unsigned j = 0; j < s[i].commandBufferInfoCount; j++)
            td_log(s[i].pCommandBufferInfos[j].commandBuffer,
                   "API seq=%lu frame=%lu idx=%u fence=%lx sem=%lx val=%lu", seq, fr, j, (unsigned long)f,
                   s[i].signalSemaphoreInfoCount ? (unsigned long)s[i].pSignalSemaphoreInfos[0].semaphore : 0,
                   s[i].signalSemaphoreInfoCount ? s[i].pSignalSemaphoreInfos[0].value : 0);
    VkResult r = real(q, n, s, f);
    td_log(q, "RETURN seq=%lu r=%d", seq, r);
    if (r == VK_ERROR_DEVICE_LOST)
        lost("submit");
    return r;
}
VkResult vkWaitSemaphores(VkDevice d, const VkSemaphoreWaitInfo *w, uint64_t t) {
    NEXT(vkWaitSemaphores);
    VkResult r = real(d, w, t);
    if (w->semaphoreCount == 1)
        td_log(w->pSemaphores[0], "WAIT val=%lu r=%d", w->pValues[0], r);
    if (r == VK_ERROR_DEVICE_LOST)
        lost("wait");
    return r;
}
VkResult vkWaitForFences(VkDevice d, uint32_t n, const VkFence *f, VkBool32 all, uint64_t t) {
    NEXT(vkWaitForFences);
    VkResult r = real(d, n, f, all, t);
    if (n == 1)
        td_log(f[0], "FENCE r=%d", r);
    if (r == VK_ERROR_DEVICE_LOST)
        lost("fence");
    return r;
}
VkResult vkGetSemaphoreCounterValue(VkDevice d, VkSemaphore s, uint64_t *v) {
    NEXT(vkGetSemaphoreCounterValue);
    VkResult r = real(d, s, v);
    static _Thread_local uint64_t last;
    static _Thread_local VkSemaphore prev;
    if (!r && (prev != s || last != *v)) {
        prev = s;
        last = *v;
        td_log(s, "COUNT val=%lu r=0", *v);
    }
    if (r == VK_ERROR_DEVICE_LOST)
        lost("counter");
    return r;
}
