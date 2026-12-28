// Linux adaptation of BOTWRecompAndroid 91ee85d. See save_journal.h.
#if defined(__linux__) && !defined(__ANDROID__)
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "save_journal.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

#define SJ_PATH 2048
// B: original file in data/, N: previously absent path. T: complete tree
// recorded postorder. Legacy D records only establish directory existence.
typedef struct { char kind; char *rel; } Entry;
struct SaveJournal {
    char root[1024], jdir[1100], done[1110], manifest[1120], data[1120];
    SaveJournal *next;
    bool active, failed;
    int mfd, lockfd;
    uint32_t epoch;
    Entry *entries;
    size_t n, cap;
};
static pthread_mutex_t list_lock = PTHREAD_MUTEX_INITIALIZER;
static SaveJournal *list;

static bool join(char *out, const char *base, const char *rel) {
    int n = snprintf(out, SJ_PATH, "%s%s%s", base, *rel ? "/" : "", rel);
    return n >= 0 && n < SJ_PATH;
}

static bool sync_path(const char *p) {
    int fd = open(p, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return false;
    bool ok = fsync(fd) == 0;
    return !close(fd) && ok;
}

static bool sync_parent(const char *p) {
    char d[SJ_PATH];
    if (!join(d, p, "")) return false;
    char *s = strrchr(d, '/');
    if (!s) return sync_path(".");
    s[s == d] = 0;
    return sync_path(d);
}

static bool legal(const char *rel) {
    if (!*rel || strchr(rel, '\n') || strchr(rel, '\r')) return false;
    for (const char *p = rel;;) {
        size_t n = strcspn(p, "/");
        if (!n || (n == 1 && *p == '.') || (n == 2 && !strncmp(p, "..", 2))) return false;
        if (!p[n]) return true;
        p += n + 1;
    }
}

// Validate every component below the trusted save parent. Refuse symlinks and
// linked files: another name could change a file without passing its own hook.
static bool inspect(const char *base, const char *rel, mode_t *mode) {
    char path[SJ_PATH];
    if (!join(path, base, rel)) return false;
    for (char *p = path + strlen(base);; p = strchrnul(p + 1, '/')) {
        char c = *p;
        *p = 0;
        struct stat st;
        if (lstat(path, &st)) {
            *mode = 0;
            return errno == ENOENT;
        }
        if (!S_ISDIR(st.st_mode) && !(S_ISREG(st.st_mode) && st.st_nlink == 1)) return false;
        if (!c) { *mode = st.st_mode; return true; }
        if (!S_ISDIR(st.st_mode)) { *mode = 0; return true; }
        *p = c;
    }
}

static bool mkdir_p(const char *path) {
    char dir[SJ_PATH];
    if (!join(dir, path, "")) return false;
    for (char *p = dir + 1;; p++) {
        if (*p && *p != '/') continue;
        char c = *p;
        *p = 0;
        struct stat sb;
        if (mkdir(dir, 0700)) {
            if (errno != EEXIST || stat(dir, &sb) || !S_ISDIR(sb.st_mode)) return false;
        } else if (!sync_parent(dir)) return false;
        if (!c) return true;
        *p = c;
    }
}

static bool mkdir_parent(const char *path) {
    char dir[SJ_PATH];
    if (!join(dir, path, "")) return false;
    char *p = strrchr(dir, '/');
    if (!p || p == dir) return true;
    *p = 0;
    return mkdir_p(dir);
}

// Also used to sync a newly created or renamed subtree on Commit. Never descend
// into a symlink, including when clearing a previously committed journal.
static bool walk(const char *path, bool remove) {
    struct stat st;
    if (lstat(path, &st)) return errno == ENOENT;
    if (!S_ISDIR(st.st_mode)) return remove ? !unlink(path) : S_ISREG(st.st_mode) && sync_path(path);
    DIR *d = opendir(path);
    if (!d) return false;
    bool ok = true;
    while (ok) {
        errno = 0;
        struct dirent *e = readdir(d);
        if (!e) { ok = !errno; break; }
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..")) continue;
        char child[SJ_PATH];
        ok = join(child, path, e->d_name) && walk(child, remove);
    }
    closedir(d);
    return ok && (remove ? !rmdir(path) : sync_path(path));
}

static bool copy_file(const char *src, const char *dst) {
    int in = open(src, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    if (in < 0) return false;
    int out = open(dst, O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0600);
    bool ok = out >= 0;
    char buf[65536];
    while (ok) {
        ssize_t n = read(in, buf, sizeof buf);
        if (n <= 0) { ok = n == 0; break; }
        if (write(out, buf, (size_t)n) != n) ok = false;
    }
    close(in);
    if (out >= 0) {
        if (ok && fsync(out)) ok = false;
        if (close(out)) ok = false;
    }
    return ok;
}

SaveJournal *sj_open(const char *root) {
    if (!root || !*root || strlen(root) >= sizeof(((SaveJournal *)0)->root)) return NULL;
    pthread_mutex_lock(&list_lock);
    SaveJournal *j;
    for (j = list; j; j = j->next) if (!strcmp(j->root, root)) break;
    if (!j && (j = calloc(1, sizeof *j))) {
        snprintf(j->root, sizeof j->root, "%s", root);
        snprintf(j->jdir, sizeof j->jdir, "%s.journal", root);
        snprintf(j->done, sizeof j->done, "%s.done", j->jdir);
        snprintf(j->manifest, sizeof j->manifest, "%s/manifest", j->jdir);
        snprintf(j->data, sizeof j->data, "%s/data", j->jdir);
        j->mfd = j->lockfd = -1;
        j->epoch = 1;
        j->next = list;
        list = j;
    }
    pthread_mutex_unlock(&list_lock);
    return j;
}
uint32_t sj_epoch(const SaveJournal *j) { return j->epoch; }
bool sj_active(const SaveJournal *j) { return j->active; }
void sj_fail(SaveJournal *j) { if (!j->failed) j->epoch++; j->failed = true; }

static void clear_entries(SaveJournal *j) {
    for (size_t i = 0; i < j->n; i++) free(j->entries[i].rel);
    free(j->entries);
    j->entries = NULL;
    j->n = j->cap = 0;
}

// Keep an exclusive lock across repeated mounts of the same save in one process.
static bool acquire(SaveJournal *j) {
    if (j->lockfd >= 0) return true;
    char lock[1100];
    snprintf(lock, sizeof lock, "%s.lock", j->root);
    if (!mkdir_parent(lock)) return false;
    int fd = open(lock, O_CREAT | O_RDWR | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd < 0) return false;
    if (flock(fd, LOCK_EX | LOCK_NB)) { close(fd); return false; }
    j->lockfd = fd;
    return true;
}

static bool opened(SaveJournal *j) {
    if (j->failed) return false;
    if (j->active) return true;
    // Never erase a journal whose recovery failed or was never attempted.
    if (!acquire(j) || mkdir(j->jdir, 0700)) return false;
    j->mfd = open(j->manifest, O_CREAT | O_EXCL | O_WRONLY | O_APPEND | O_CLOEXEC, 0600);
    if (j->mfd < 0 || mkdir(j->data, 0700) || fsync(j->mfd) || !sync_path(j->jdir) || !sync_parent(j->jdir)) return false;
    j->active = true;
    return true;
}

static bool known(const SaveJournal *j, const char *rel) {
    for (size_t i = 0; i < j->n; i++) {
        const Entry *e = j->entries + i;
        size_t n = strlen(e->rel);
        if (!strcmp(e->rel, rel) || (e->kind != 'D' && !strncmp(e->rel, rel, n) && rel[n] == '/')) return true;
    }
    return false;
}

static bool append(SaveJournal *j, char kind, const char *rel) {
    if (j->n == j->cap) {
        size_t cap = j->cap ? j->cap * 2 : 32;
        Entry *p = realloc(j->entries, cap * sizeof *p);
        if (!p) return false;
        j->cap = cap;
        j->entries = p;
    }
    char *s = strdup(rel);
    if (!s) return false;
    j->entries[j->n++] = (Entry){kind, s};
    return true;
}

static bool record(SaveJournal *j, char kind, const char *rel) {
    if (!legal(rel)) return false;
    char line[SJ_PATH + 4];
    int n = snprintf(line, sizeof line, "%c %s\n", kind, rel);
    if (n < 0 || n >= (int)sizeof line || write(j->mfd, line, n) != n || fsync(j->mfd) || !append(j, kind, rel)) {
        sj_fail(j);
        return false;
    }
    return true;
}

static bool keep(SaveJournal *j, const char *rel) {
    char path[SJ_PATH], dst[SJ_PATH];
    mode_t mode;
    if (!join(path, j->root, rel) || !inspect(j->root, rel, &mode)) return false;
    if (!mode || (*rel && known(j, rel))) return true;
    if (S_ISREG(mode)) {
        return join(dst, j->data, rel) && mkdir_parent(dst) && copy_file(path, dst) && sync_parent(dst) && record(j, 'B', rel);
    }
    DIR *d = opendir(path);
    if (!d) return false;
    bool ok = true;
    while (ok) {
        errno = 0;
        struct dirent *e = readdir(d);
        if (!e) { ok = !errno; break; }
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..")) continue;
        char child[SJ_PATH];
        int n = snprintf(child, sizeof child, "%s%s%s", rel, *rel ? "/" : "", e->d_name);
        ok = n > 0 && n < (int)sizeof child && keep(j, child);
    }
    closedir(d);
    // Only allow deleting an entire tree during rollback once the backups of
    // all its descendants are durable, even if an earlier copy was interrupted.
    return ok && (!*rel || record(j, 'T', rel));
}

static bool before(SaveJournal *j, const char *path, bool create) {
    size_t n = strlen(j->root);
    if (j->failed || strncmp(path, j->root, n) || (path[n] && path[n] != '/')) return false;
    path += n;
    while (*path == '/') path++;
    char rel[SJ_PATH];
    if (strlen(path) >= sizeof rel) return false;
    strcpy(rel, path);
    n = strlen(rel);
    while (n && rel[n - 1] == '/') rel[--n] = 0;
    mode_t mode;
    if ((*rel && !legal(rel)) || !inspect(j->root, rel, &mode)) return false;
    if (create) return mode || (*rel && opened(j) && (known(j, rel) || record(j, 'N', rel)));
    return !mode || (opened(j) && keep(j, rel));
}

bool sj_before_write(SaveJournal *j, const char *path) { return before(j, path, false); }
bool sj_before_create(SaveJournal *j, const char *path) { return before(j, path, true); }
bool sj_before_remove(SaveJournal *j, const char *path) { return before(j, path, false); }
bool sj_before_rename(SaveJournal *j, const char *from, const char *to) {
    return before(j, from, false) && before(j, to, false) && before(j, to, true);
}

// Commit and successful rollback both make the data durable before marking
// the journal done. Cleanup may be retried after a crash at any point.
static bool drop(SaveJournal *j) {
    if (!walk(j->done, true) || rename(j->jdir, j->done)) return false;
    if (!sync_parent(j->done)) { sj_fail(j); return false; }
    if (j->mfd >= 0) close(j->mfd);
    j->mfd = -1;
    j->active = false;
    j->epoch++;
    clear_entries(j);
    if (!walk(j->done, true)) fprintf(stderr, "[save] deferred journal cleanup: %s\n", j->done);
    return true;
}

bool sj_commit(SaveJournal *j) {
    if (j->failed) return false;
    if (!j->active) return true;
    // Sync new trees as well as deleted files' parents (the latter might
    // otherwise be missed by an iteration over surviving paths).
    return walk(j->root, false) && sync_parent(j->root) && drop(j);
}

static bool read_manifest(SaveJournal *j) {
    mode_t mode;
    if (!inspect(j->jdir, "manifest", &mode)) return false;
    if (!mode) {
        // An empty directory can be left by interrupted journal creation.
        DIR *dir = opendir(j->jdir);
        if (!dir) return false;
        bool empty = true;
        struct dirent *e;
        errno = 0;
        while ((e = readdir(dir))) if (strcmp(e->d_name, ".") && strcmp(e->d_name, "..")) empty = false;
        empty = empty && errno == 0;
        closedir(dir);
        return empty;
    }
    if (!S_ISREG(mode)) return false;
    FILE *f = fopen(j->manifest, "rb");
    if (!f) return false;
    bool ok = true;
    char line[SJ_PATH + 8];
    while (fgets(line, sizeof line, f)) {
        size_t n = strlen(line);
        if (!n || line[n - 1] != '\n') { ok = feof(f); break; }
        line[n - 1] = 0;
        char *rel = line + 2;
        if (n < 4 || line[1] != ' ' || !strchr("BDNT", line[0]) || !legal(rel) || known(j, rel) ||
            !inspect(j->root, rel, &mode) || (line[0] == 'B' && (!inspect(j->data, rel, &mode) || !S_ISREG(mode))) ||
            !append(j, line[0], rel)) { ok = false; break; }
    }
    if (ferror(f)) ok = false;
    fclose(f);
    return ok;
}

static bool restore(SaveJournal *j) {
    if (!read_manifest(j)) return false;
    char path[SJ_PATH], src[SJ_PATH], tmp[SJ_PATH];
    if (!join(tmp, j->jdir, "restore.tmp")) return false;
    for (size_t i = j->n; i-- > 0;) {
        Entry e = j->entries[i];
        mode_t mode;
        if (!join(path, j->root, e.rel) || !inspect(j->root, e.rel, &mode)) return false;
        if (mode && (e.kind == 'N' || e.kind == 'T' || (e.kind == 'B' && S_ISDIR(mode))) && !walk(path, true)) return false;
    }
    for (size_t i = 0; i < j->n; i++) {
        Entry e = j->entries[i];
        if (e.kind != 'D' && e.kind != 'T') continue;
        if (!join(path, j->root, e.rel) || !mkdir_p(path)) return false;
    }
    for (size_t i = 0; i < j->n; i++) {
        Entry e = j->entries[i];
        if (e.kind != 'B') continue;
        if (!join(path, j->root, e.rel) || !join(src, j->data, e.rel) || !mkdir_parent(path)) return false;
        if (unlink(tmp) && errno != ENOENT) return false;
        if (!copy_file(src, tmp) || rename(tmp, path)) return false;
    }
    return walk(j->root, false) && sync_parent(j->root) && drop(j);
}

int sj_recover(SaveJournal *j) {
    if (j->failed || !acquire(j)) return -1;
    if (j->active) return 0;
    mode_t mode;
    if (!inspect(j->root, "", &mode) || (mode && !S_ISDIR(mode))) return -1;
    if (!inspect(j->done, "", &mode)) return -1;
    int result = 0;
    if (mode) {
        if (!S_ISDIR(mode) || !walk(j->done, true)) return -1;
        result = 2;
    }
    if (!inspect(j->jdir, "", &mode)) return -1;
    if (!mode) return result;
    if (!S_ISDIR(mode) || !restore(j)) {
        clear_entries(j);
        fprintf(stderr, "[save] recovery failed. Journal retained: %s\n", j->jdir);
        return -1;
    }
    fprintf(stderr, "[save] restored last committed save: %s\n", j->root);
    return 1;
}
#endif
