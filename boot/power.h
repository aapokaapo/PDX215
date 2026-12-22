/* SPDX-License-Identifier: GPL-2.0-only */
/* fb_info.blank may start at POWERDOWN even with active scanout. */
static int screen_read(const char *path, char *buf, int size)
{
    int fd=open(path,O_RDONLY|O_CLOEXEC);
    if (fd<0) return -1;
    int n=0;
    while (n<size-1) {
        int r=read(fd,buf+n,size-1-n);
        if (r<=0) { if (r<0) n=0; break; }
        n+=r;
    }
    close(fd);
    buf[n]=0;
    return n ? 0 : -1;
}

/* DRM card numbers depend on probe order. Reject ambiguous connectors. */
static int scanout(void)
{
    char path[80], value[16];
    int state=-1;
    for (int i=0;i<16;i++) {
        snprintf(path,sizeof(path),"/sys/class/drm/card%d-DSI-1/dpms",i);
        if (screen_read(path,value,sizeof(value))) continue;
        if (state>=0) return -1;
        if (!strcmp(value,"On\n")) state=1;
        else if (!strcmp(value,"Off\n")) state=0;
        else return -1;
    }
    return state;
}

static int set_blank(int off)
{
    int fd=open("/sys/class/graphics/fb0/blank",O_WRONLY|O_CLOEXEC);
    if (fd<0) return 1;
    int failed=write(fd,off ? "4" : "0",1)!=1;
    close(fd);
    return failed || scanout()!=!off;
}

static int screen(void)
{
    char name[64];
    if (screen_read("/sys/class/graphics/fb0/name",name,sizeof(name)) ||
        strcmp(name,"msm-kmsdrmfb\n")) return vt_screen();
    int active=scanout();
    /* Never request darkness when scanout cannot be verified. */
    if (active<0 || set_blank(active)) {
        note("PDX066 uncertain DRM state, requesting wake");
        return set_blank(0);
    }
    note(active ? "PDX066 CRTC inactive" : "PDX066 CRTC active");
    return 0;
}

/* Automatic blanking must never toggle an already sleeping panel or change VT. */
static void idle_blank(void)
{
    char name[64];
    int mode=-1;
    int tty=open("/dev/tty0",O_RDONLY|O_NOCTTY|O_CLOEXEC);
    if (tty<0) return;
    int ret=ioctl(tty,KDGETMODE,&mode);
    close(tty);
#ifdef PDX_SYSTEMD
    /* Only the tty1 dashboard opts into blanking in graphics mode. */
    if (!ret && mode==KD_GRAPHICS &&
        !screen_read("/sys/class/tty/tty0/active",name,sizeof(name)) &&
        !strcmp(name,"tty1\n") &&
        !screen_read("/run/pdx-dashboard/mode",name,sizeof(name)) &&
        !strcmp(name,"graphics"))
        mode=KD_TEXT;
#endif
    if (ret || mode!=KD_TEXT ||
        screen_read("/sys/class/graphics/fb0/name",name,sizeof(name)) ||
        strcmp(name,"msm-kmsdrmfb\n") || scanout()!=1) return;
    if (set_blank(1)) {
        note("PDX idle blank failed, requesting wake");
        set_blank(0);
    } else note("PDX idle display off");
}
