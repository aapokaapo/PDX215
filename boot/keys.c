// SPDX-License-Identifier: GPL-2.0
// PDX215, AArch64 evdev. The console stays awake while the VT is blank.
#ifndef KEYS_TEST
#include <nolibc.h>
#include <linux/input.h>
#include <linux/tiocl.h>
#include <linux/vt.h>
#include <linux/kd.h>
#include <asm/ioctls.h>
#include "idle.h"
#endif

#define HOLD_MS 3000
enum action { NONE, TOGGLE, SHUTDOWN };
struct press { int down; long start; };

static enum action power_event(struct press *p, int value, long now)
{
    if (value==1 && !p->down) {
        p->down=1;
        p->start=now;
    } else if (value==0 && p->down) {
        p->down=0;
        if (now>=p->start)
            return now-p->start>=HOLD_MS ? SHUTDOWN : TOGGLE;
    }
    return NONE;
}

static enum action held(struct press *p,long now,int physical)
{
    if (!p->down || now-p->start<HOLD_MS) return NONE;
    p->down=0;
    return physical==1 ? SHUTDOWN : NONE;
}

static const char *binding(int source,int code)
{
    if (source==1 && code==KEY_VOLUMEUP) return "volume-up";
    if (source!=2) return NULL;
    switch (code) {
    case KEY_VOLUMEDOWN: return "volume-down";
    case KEY_LEFTMETA: return "assistant";
    case KEY_CAMERA_FOCUS: return "focus";
    case KEY_CAMERA: return "camera";
    default: return NULL;
    }
}

#ifndef KEYS_TEST
static void note(const char *text)
{
    int fd=open("/dev/kmsg",O_WRONLY|O_CLOEXEC);
    if (fd>=0) { write(fd,text,strlen(text)); close(fd); }
}

static int vibration_test(void)
{
    const char *path="/sys/class/leds/vibrator/brightness";
    int lock=open("/run/pdx-vibration.lock",O_CREAT|O_RDWR|O_CLOEXEC,0600);
    if (lock<0 || __nolibc_syscall2(__NR_flock,lock,LOCK_EX|LOCK_NB)<0) {
        if (lock>=0) close(lock);
        note("PDX047 vibration test busy");
        return 1;
    }
    int fd=open(path,O_WRONLY|O_CLOEXEC);
    int started=fd>=0 && write(fd,"1",1)==1;
    if (fd>=0) close(fd);
    if (started) msleep(120);
    int stopped=0;
    for (int i=0;started && !stopped && i<2;i++) {
        fd=open(path,O_WRONLY|O_CLOEXEC);
        stopped=fd>=0 && write(fd,"0",1)==1;
        if (fd>=0) close(fd);
    }
    close(lock);
    note(!started ? "PDX047 vibration test unavailable" :
         stopped ? "PDX047 vibration test pulse 120 ms" : "PDX047 vibration stop failed");
    return !stopped;
}

// Reserve tty12 for a black frame. Firmware scanout can retain the
// last image across a logical VT blank. Keep printk on the boot VT.
static int vt_screen(void)
{
    struct vt_stat state;
    int fd=open("/dev/tty1",O_RDWR|O_CLOEXEC|O_NOCTTY);
    if (fd<0) return 1;
    int black=-1, failed=1;
    unsigned char redirect[]={TIOCL_SETKMSGREDIRECT,1};
    if (ioctl(fd,VT_GETSTATE,&state)<0 ||
        (state.v_active!=1 && state.v_active!=12)) goto out;
    int target=state.v_active==1 ? 12 : 1;
    if (target==12) {
        static const char clear[]="\033[0;30;40m\033[2J\033[H\033[?25l";
        black=open("/dev/tty12",O_RDWR|O_CLOEXEC|O_NOCTTY);
        if (black<0 || write(black,clear,sizeof(clear)-1)!=sizeof(clear)-1 ||
            ioctl(fd,TIOCLINUX,redirect)<0) goto out;
    }
    if (ioctl(fd,VT_ACTIVATE,(unsigned long)target)>=0 &&
        ioctl(fd,VT_WAITACTIVE,(unsigned long)target)>=0 &&
        ioctl(fd,VT_GETSTATE,&state)>=0 && state.v_active==target) {
        failed=0;
        note(target==12 ? "PDX043 VT blank" : "PDX043 VT awake");
    }
    if (target==1 || failed) {
        redirect[1]=0;
        ioctl(fd,TIOCLINUX,redirect);
    }
out:
    if (black>=0) close(black);
    close(fd);
    return failed;
}

#include "power.h"
#ifdef PDX_SYSTEMD
#include <linux/inotify.h>
#include "fedora/dim.h"
#include "fedora/idle-touch.h"
#define TOUCH_FDS 1
#else
#define TOUCH_FDS 0
#endif

static int power_exclusive;

static void act(enum action a)
{
    if (a==TOGGLE && (power_exclusive ? screen() : vt_screen())) note("PDX066 screen toggle failed");
    if (a==SHUTDOWN) {
        int fd=open("/run/pdx-poweroff",O_CREAT|O_EXCL|O_WRONLY,0600);
        if (fd<0) note("PDX043 poweroff request failed");
        else { close(fd); note("PDX043 poweroff requested"); }
    }
}

static void discover(struct pollfd *fds)
{
    const char *names[]={"pmic_pwrkey","pmic_resin","gpio-keys"};
    for (int n=0;n<32;n++) {
        char path[64],name[64]={0},phys[64]={0},expected[80];
        snprintf(path,sizeof(path),"/dev/input/event%d",n);
        int fd=open(path,O_RDONLY|O_NONBLOCK|O_CLOEXEC);
        if (fd<0) continue;
        int clock=CLOCK_MONOTONIC;
        if (ioctl(fd,EVIOCGNAME(sizeof(name)-1),name)>0 &&
            ioctl(fd,EVIOCGPHYS(sizeof(phys)-1),phys)>0 &&
            ioctl(fd,EVIOCSCLOCKID,&clock)==0) {
            for (int i=0;i<3;i++) {
                snprintf(expected,sizeof(expected),"%s/input0",names[i]);
                if (fds[i].fd<0 && !strcmp(name,names[i]) && !strcmp(phys,expected)) {
                    if (i==0) {
                    /* kbd otherwise wakes fbcon before the release toggle. */
                    power_exclusive=ioctl(fd,EVIOCGRAB,1UL)==0;
                    note(power_exclusive ? "PDX066 power exclusive" :
                         "PDX066 power shared, using VT fallback");
                }
                fds[i].fd=fd;
                    snprintf(path,sizeof(path),"PDX043 %s event%d ready",name,n);
                    note(path);
                    fd=-1;
                    break;
                }
            }
        }
        if (fd>=0) close(fd);
    }
}

static long now_ms(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC,&ts)) return -1;
    return ts.tv_sec*1000L+ts.tv_nsec/1000000;
}

static int pressed(int fd)
{
    unsigned char bits[(KEY_MAX+8)/8]={0};
    if (ioctl(fd,EVIOCGKEY(sizeof(bits)),bits)<0) return -1;
    return !!(bits[KEY_POWER/8] & (1U<<(KEY_POWER%8)));
}

/* Additional evdev clients only indicate activity. They never grab devices,
 * log key codes, run hooks or dispatch power events. */
#define EXTRA_INPUTS 32
static void watch_inputs(struct pollfd *extra)
{
    static struct timespec seen;
    struct stat st;
    if (stat("/dev/input",&st)) return;
    if (st.st_mtim.tv_sec==seen.tv_sec && st.st_mtim.tv_nsec==seen.tv_nsec) return;
    seen=st.st_mtim;
    for (int n=0;n<EXTRA_INPUTS;n++) {
        char path[64],name[64]={0};
        unsigned long types=0;
        if (extra[n].fd>=0) continue;
        snprintf(path,sizeof(path),"/dev/input/event%d",n);
        int fd=open(path,O_RDONLY|O_NONBLOCK|O_CLOEXEC);
        if (fd<0) continue;
        if (ioctl(fd,EVIOCGNAME(sizeof(name)-1),name)>0 &&
            strcmp(name,"pmic_pwrkey") && strcmp(name,"pmic_resin") &&
            strcmp(name,"gpio-keys") &&
            ioctl(fd,EVIOCGBIT(0,sizeof(types)),&types)>0 &&
            (types & ((1UL<<EV_KEY)|(1UL<<EV_REL))))
            extra[n].fd=fd;
        else close(fd);
    }
}

#ifdef PDX_SYSTEMD
/* A physical KEY_LEFTMETA also reaches the VT keyboard driver, which
 * unblanks the console before the battery hook can run. Only isolate
 * the built-in gpio-keys group while the panel is confirmed off.
 * Never split a key press and release between two sets of listeners. */
static int gpio_route(int fd, int grabbed, int off)
{
    unsigned char keys[(KEY_MAX+8)/8]={0};
    if (fd<0) return 0;
    if (grabbed==off) return grabbed;
    if (ioctl(fd,EVIOCGKEY(sizeof(keys)),keys)<0) return grabbed;
    for (unsigned i=0;i<sizeof(keys);i++)
        if (keys[i]) return grabbed;
    if (ioctl(fd,EVIOCGRAB,(unsigned long)off)<0) return grabbed;
    note(off ? "PDX gpio-keys display off" : "PDX gpio-keys shared");
    return off;
}
#endif

int main(int argc,char **argv)
{
    if (argc==2 && !strcmp(argv[1],"toggle")) return screen();
    if (argc==2 && !strcmp(argv[1],"vibrate")) return vibration_test();
    if (argc!=1) return 2;
    struct idle_timer timer={0};
#ifdef PDX_SYSTEMD
    long lead;
    fedora_idle_defaults(getenv("PDX_IDLE_SECONDS"),getenv("PDX_DIM_SECONDS"),
                         &timer.interval,&lead);
#else
    timer.interval=idle_interval(getenv("PDX_IDLE_SECONDS"));
    if (timer.interval<0) note("PDX invalid idle timeout, automatic blanking disabled");
#endif
    int count=timer.interval>0 || TOUCH_FDS ? 3+EXTRA_INPUTS : 3;
    struct pollfd fds[3+EXTRA_INPUTS+TOUCH_FDS];
    int nfds=count;
    int lost[3+EXTRA_INPUTS]={0},hooks=0;
    struct press p={0};
    long scan=0,check=0;
#ifdef PDX_SYSTEMD
    const struct idle_settings defaults={timer.interval,lead,20};
    long settings_check=0;
    int grabbed=0;
    long route_check=0;
    struct pollfd *touch=&fds[count];
    nfds++;
#endif
    for (int i=0;i<nfds;i++) { fds[i].fd=-1; fds[i].events=POLLIN; }
    for (;;) {
        while (waitpid(-1,NULL,WNOHANG)>0) if (hooks) hooks--;
        long now=now_ms();
        if (now<0) return 1;
        if (now>=scan) {
            if (fds[0].fd<0 || fds[1].fd<0 || fds[2].fd<0) discover(fds);
            if (timer.interval>0) watch_inputs(fds+3);
#ifdef PDX_SYSTEMD
            if (timer.interval>0 && touch->fd<0) touch_watch(touch);
            if (!route_check && fds[2].fd>=0)
                grabbed=gpio_route(fds[2].fd,grabbed,power_exclusive && scanout()==0);
#endif
            scan=now+3000;
        }
        if (poll(fds,nfds,p.down?40:1000)<0) continue;
        int activity=0, notified=0;
#ifdef PDX_SYSTEMD
        if (touch->revents) notified=touch_drain(touch);
#endif
        for (int i=0;i<count;i++) {
            if (fds[i].revents & (POLLERR|POLLNVAL|POLLHUP)) {
                close(fds[i].fd); fds[i].fd=-1; lost[i]=0;
                if (!i) { p.down=0; power_exclusive=0; }
                continue;
            }
            if (!(fds[i].revents & POLLIN)) continue;
            struct input_event ev;
            while (read(fds[i].fd,&ev,sizeof(ev))==sizeof(ev)) {
                if (ev.type==EV_KEY || ev.type==EV_REL || ev.type==EV_ABS ||
                    (ev.type==EV_SYN && ev.code==SYN_DROPPED)) activity=1;
#ifdef PDX_SYSTEMD
                if (activity) restore_level();
#endif
                if (i>=3) continue;
                if (ev.type==EV_SYN && ev.code==SYN_DROPPED) {
                    lost[i]=1;
                    if (!i) p.down=0;
                }
                if (ev.type==EV_SYN && ev.code==SYN_REPORT) lost[i]=0;
                if (lost[i] || ev.type!=EV_KEY || (ev.value!=0 && ev.value!=1)) continue;
                if (!i && ev.code==KEY_POWER) {
                    act(power_event(&p,ev.value,ev.input_event_sec*1000L+ev.input_event_usec/1000));
                    continue;
                }
                const char *key=binding(i,ev.code);
                if (key && hooks<12) {
                    char *args[]={"/bin/sh","/etc/pdx-keys.sh",(char *)key,ev.value?"down":"up",NULL};
                    char *env[]={"PATH=/bin:/usr/bin:/usr/sbin",NULL};
                    int pid=fork();
                    if (!pid) { execve(args[0],args,env); _exit(1); }
                    if (pid>0) hooks++;
                }
            }
        }
        now=now_ms();
        if (p.down && now-p.start>=HOLD_MS) act(held(&p,now,pressed(fds[0].fd)));
#ifdef PDX_SYSTEMD
        if (now>=settings_check) {
            struct idle_settings next=dashboard_idle(defaults);
            if (next.interval!=timer.interval || next.lead!=lead || next.percent!=dim_percent) {
                restore_level();
                timer.interval=next.interval;
                timer.deadline=0;
                lead=next.lead;
                dim_percent=next.percent;
                activity=1;
                scan=0;
            }
            settings_check=now+1000;
        }
#endif
        /* Read the latest touch before deciding whether this tick may blank.
         * The timestamp from before poll() can be a full second too old. */
        if (timer.interval>0 && (activity || notified || now>=check)) {
#ifdef PDX_SYSTEMD
            activity |= touch_changed();
#endif
            int ready=power_exclusive && !p.down && !lost[0] && !activity && scanout()==1;
            int due=idle_due(&timer,now,activity,ready);
#ifdef PDX_SYSTEMD
            if (!ready) restore_level();
            else if (!due) idle_dim(&timer,now,lead);
#endif
            if (due && pressed(fds[0].fd)==0) {
                idle_blank();
#ifdef PDX_SYSTEMD
                restore_level();
                route_check=0;
#endif
            }
            check=now+1000;
        }
#ifdef PDX_SYSTEMD
        if (now>=route_check || fds[0].revents || fds[2].revents) {
            grabbed=gpio_route(fds[2].fd,grabbed,power_exclusive && scanout()==0);
            route_check=now+1000;
        }
#endif
    }
}
#endif
