#pragma once
#include <stdint.h>
void td_log(const void *, const char *, ...) __attribute__((format(printf, 2, 3)));
void td_begin(const void *, unsigned);
void td_end(const void *, unsigned, int);
void td_submit(const void *, const void *);
void td_queue(void *, void (*)(void *, const char *));
void td_untrack(void *);
