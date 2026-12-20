// SPDX-License-Identifier: GPL-2.0
/* Only Fedora supplies the timeout. The RAM console remains untimed. */
struct idle_timer {
    long interval, deadline;
};

static long idle_interval(const char *s)
{
    long seconds=0;
    if (!s || !*s) return 0;
    for (; *s; s++) {
        if (*s<'0' || *s>'9') return -1;
        seconds=seconds*10+(*s-'0');
        if (seconds>86400) return -1;
    }
    return seconds*1000;
}

/* Re-arm on input, a missing wake key, or any unconfirmed display state.
 * A failed attempt must not cause a tight blank/wake retry loop. */
static int idle_due(struct idle_timer *t, long now, int activity, int ready)
{
    if (t->interval<=0) return 0;
    if (now<0 || activity || !ready || !t->deadline) {
        t->deadline=now<0 ? 0 : now+t->interval;
        return 0;
    }
    if (now<t->deadline) return 0;
    t->deadline=now+t->interval;
    return 1;
}
