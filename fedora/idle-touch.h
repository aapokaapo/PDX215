// SPDX-License-Identifier: GPL-2.0-only
/* pdx-touch publishes the last contact by renaming a file. Watch the
 * directory, never the replaced inode. The timer also samples the file
 * without notifications, including while the touch service restarts.
 */
#ifndef TOUCH_DIR
#define TOUCH_DIR "/run/pdx-touch"
#endif

static void touch_watch(struct pollfd *p)
{
    int fd=__nolibc_syscall1(__NR_inotify_init1,IN_NONBLOCK|IN_CLOEXEC);
    if (fd<0) return;
    if (__nolibc_syscall3(__NR_inotify_add_watch,fd,TOUCH_DIR,
                          IN_MOVED_TO|IN_MOVE_SELF|IN_DELETE_SELF|IN_ONLYDIR|IN_DONT_FOLLOW)<0) {
        close(fd);
        return;
    }
    p->fd=fd;
}

static int touch_drain(struct pollfd *p)
{
    char events[1024] __attribute__((aligned(__alignof__(struct inotify_event))));
    int n=read(p->fd,events,sizeof(events));
    int changed=0;
    int reset=n<=0 || (p->revents & (POLLERR|POLLNVAL|POLLHUP));
    for (int i=0;i<n;) {
        const struct inotify_event *e=(const void *)(events+i);
        if ((e->mask & IN_MOVED_TO) && e->len && !strcmp(e->name,"activity"))
            changed=1;
        if (e->mask & (IN_IGNORED|IN_MOVE_SELF|IN_DELETE_SELF|IN_Q_OVERFLOW))
            reset=1;
        i+=sizeof(*e)+e->len;
    }
    if (reset) {
        close(p->fd);
        p->fd=-1;
    }
    return changed || reset;
}

static int touch_changed(void)
{
    static char last[32];
    char stamp[sizeof(last)]={0};
    if (screen_read(TOUCH_DIR "/activity",stamp,sizeof(stamp)) ||
        !strcmp(stamp,last)) return 0;
    memcpy(last,stamp,sizeof(last));
    return 1;
}
