// SPDX-License-Identifier: GPL-2.0-only
#include <linux/input.h>

#define FB054 "/sys/class/graphics/fb0/"
#define NOTE054(s) attr("/dev/kmsg","PDX054 " s)

static int input_key_fd(const char *device, const char *location, int key)
{
    for (int i=0;i<32;i++) {
        char path[64],name[64]={0},phys[64]={0};
        unsigned char bits[(KEY_MAX+8)/8]={0};
        snprintf(path,sizeof(path),"/dev/input/event%d",i);
        int fd=open(path,O_RDONLY|O_NONBLOCK|O_CLOEXEC);
        if (fd<0) continue;
        if (ioctl(fd,EVIOCGNAME(sizeof(name)-1),name)>0 &&
            ioctl(fd,EVIOCGPHYS(sizeof(phys)-1),phys)>0 &&
            !strcmp(name,device) && !strcmp(phys,location) &&
            ioctl(fd,EVIOCGBIT(EV_KEY,sizeof(bits)),bits)>key/8 &&
            (bits[key/8] & (1U<<(key%8)))) return fd;
        close(fd);
    }
    return -1;
}

/* A held power key can still be a wake source when the PMIC powers off.
 * Never block shutdown indefinitely on a stuck or missing input device.
 */
static int wait_power_release(int fd)
{
    if (fd<0) return -1;
    unsigned char keys[(KEY_MAX+8)/8]={0};
    for (int i=0;i<=50;i++) {
        if (ioctl(fd,EVIOCGKEY(sizeof(keys)),keys)<=KEY_POWER/8) return -1;
        if (!(keys[KEY_POWER/8] & (1U<<(KEY_POWER%8)))) return 0;
        if (i<50) msleep(20);
    }
    return 1;
}


static void display054(int choice, void (*tick)(unsigned))
{
    char name[64],size[64];
    int fd;
    if (!choice) { NOTE054("SimpleDRM selected by Assistant"); return; }
    if (choice<0) { NOTE054("MSM skipped: key state unavailable"); return; }
    if (sample(FB054 "name",name,sizeof(name)) || strcmp(name,"simpledrmdrmfb") ||
        sample(FB054 "virtual_size",size,sizeof(size)) || strcmp(size,"1096,2560")) {
        NOTE054("MSM skipped: unexpected boot framebuffer");
        return;
    }
    fd=open("/lib/qcom-refgen-regulator.ko",O_RDONLY|O_CLOEXEC);
    if (fd<0) { NOTE054("MSM skipped: REFGEN module missing"); return; }
    long loaded=__nolibc_syscall3(__NR_finit_module,fd,"",0);
    close(fd);
    if (loaded<0) { NOTE054("MSM skipped: REFGEN load failed"); return; }
    NOTE054("REFGEN driver loaded");
    fd=open("/lib/pdx-display-boot.ko",O_RDONLY|O_CLOEXEC);
    if (fd<0) { NOTE054("MSM skipped: no module"); return; }
    NOTE054("starting MSM handover");
    long ret=__nolibc_syscall3(__NR_finit_module,fd,"activate=1",0);
    close(fd);
    if (ret<0) { NOTE054("MSM handover rejected or failed"); return; }
    int steps=tick ? 150 : 15;
    for (int i=0;i<=steps;i++) {
        if (!sample(FB054 "name",name,sizeof(name)) &&
            (!strcmp(name,"msmdrmfb") || !strcmp(name,"msm-kmsdrmfb"))) {
            NOTE054("MSM fb0 registered");
            return;
        }
        if (i==steps) break;
        if (tick) {
            tick(i);
            poll(NULL,0,100);
        } else sleep(1);
    }
    NOTE054("MSM fb0 not detected after 15s, Assistant selects SimpleDRM at boot");
}
