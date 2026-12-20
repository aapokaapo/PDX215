// SPDX-License-Identifier: GPL-2.0-only
/* Fedora-only. Do not overwrite a new manual brightness setting. */
#define PDX_LEVEL "/sys/class/backlight/pdx215/brightness"

static int level_read(void)
{
    char text[16];
    return screen_read(PDX_LEVEL,text,sizeof(text)) ? -1 : atoi(text);
}

static int level_write(int value)
{
    char text[16];
    int len=snprintf(text,sizeof(text),"%d",value);
    int fd=open(PDX_LEVEL,O_WRONLY|O_CLOEXEC);
    if (fd<0) return -1;
    int ret=write(fd,text,len)==len ? 0 : -1;
    close(fd);
    return ret;
}

#ifndef PDX_IDLE_FILE
#define PDX_IDLE_FILE "/run/pdx-dashboard/idle"
#endif

struct idle_settings {
    long interval, lead;
    int percent;
};

/* The dashboard publishes an unprivileged, atomically replaced file.
 * Only accept three bounded decimal values. Never follow a link or
 * block the hardware key handler on a pipe. */
static struct idle_settings dashboard_idle(struct idle_settings defaults)
{
    unsigned values[3]={0};
    char buf[24];
    struct stat st;
    int fd=open(PDX_IDLE_FILE,O_RDONLY|O_NONBLOCK|O_NOFOLLOW|O_NOCTTY|O_CLOEXEC);
    if (fd<0) return defaults;
    int n=-1;
    if (!fstat(fd,&st) && S_ISREG(st.st_mode) && st.st_size>0 &&
        st.st_size<(long)sizeof(buf))
        n=read(fd,buf,sizeof(buf));
    close(fd);
    if (n<=0 || n!=st.st_size) return defaults;
    int pos=0;
    for (int i=0;i<3;i++) {
        int start=pos;
        while (pos<n && buf[pos]>='0' && buf[pos]<='9') {
            values[i]=values[i]*10+buf[pos++]-'0';
            if (values[i]>86400) return defaults;
        }
        if (pos==start || pos>=n || buf[pos++]!=(i==2?'\n':' ')) return defaults;
    }
    if (pos!=n || (values[0] && values[0]<10) || values[1]>values[0]/2 ||
        values[2]<5 || values[2]>90) return defaults;
    return (struct idle_settings){values[0]*1000L,values[1]*1000L,values[2]};
}

static int saved_level, dim_level, dim_percent=20;

static void restore_level(void)
{
    if (!saved_level) return;
    int current=level_read();
    if (current<0 || (current==dim_level && level_write(saved_level))) return;
    saved_level=0;
}

static void idle_dim(const struct idle_timer *timer,long now,long lead)
{
    if (!lead || saved_level || timer->deadline<=now) return;
    if (lead>timer->interval/2) lead=timer->interval/2;
    if (timer->deadline-now>lead) return;
    int level=level_read();
    if (level<=32 || level>4095) return;
    dim_level=level*dim_percent/100;
    if (dim_level<32) dim_level=32;
    if (!level_write(dim_level)) saved_level=level;
}
