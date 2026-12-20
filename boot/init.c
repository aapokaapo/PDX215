// SPDX-License-Identifier: GPL-2.0
// Portable Fedora root on a USB disk. Never mount internal flash or microSD.
#include <nolibc.h>
#include <linux/fs.h>
#include <linux/mount.h>
#include "io.h"
#include "boot.h"

static int matches(const char *disk, const unsigned char *uuid)
{
    unsigned char super[120];
    int fd = open(disk, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return 0;
    int ok = lseek(fd,1024,SEEK_SET)==1024 &&
             read(fd,super,sizeof(super))==(int)sizeof(super) &&
             super[56]==0x53 && super[57]==0xef &&
             !memcmp(super+104,uuid,16);
    close(fd);
    return ok;
}

// An sdX name alone cannot distinguish UFS and USB. Walk the transport path
// and check the filesystem ID before considering even a read-only mount.
static int find_root(char *root, const unsigned char *uuid)
{
    char data[4096] __attribute__((aligned(8)));
    int dir=open("/sys/class/block",O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    int count=0,n;
    if (dir<0) return -1;
    while ((n=getdents64(dir,(void *)data,sizeof(data)))>0) {
        for (int i=0;i<n;) {
            struct linux_dirent64 *d=(void *)(data+i);
            i+=d->d_reclen;
            char path[300],link[1024],dev[300];
            if (strncmp(d->d_name,"sd",2) && strncmp(d->d_name,"mmcblk",6)) continue;
            snprintf(path,sizeof(path),"/sys/class/block/%s",d->d_name);
            snprintf(dev,sizeof(dev),"/dev/%s",d->d_name);
            int len=readlink(path,link,sizeof(link)-1);
            if (len<=0 || len>=(int)sizeof(link)-1) { count=-1; goto done; }
            link[len]=0;
            if (strstr(link,"/usb") && !strncmp(d->d_name,"sd",2)) {
                if (matches(dev,uuid)) {
                    ++count;
                    strcpy(root,dev);
                }
            } else {
                int fd=open(dev,O_RDONLY|O_NONBLOCK|O_CLOEXEC),one=1,ro=0;
                if (fd<0) { count=-1; goto done; }
                ioctl(fd,BLKROSET,&one);
                int rc=ioctl(fd,BLKROGET,&ro);
                close(fd);
                if (rc || !ro) { count=-1; goto done; }
            }
        }
    }
    if (n<0) count=-1;
done:
    close(dir);
    return count;
}

static void stop(const char *why)
{
    printf("Xperia RAM recovery: %s. Powering off in 30 seconds.\n",why);
    sleep(30);
    reboot(LINUX_REBOOT_CMD_POWER_OFF);
    for (;;) sleep(60);
}

int main(void)
{
    char compatible[256],disk[300];
    unsigned char uuid[16];
    if (getpid()!=1) return 1;
    if (mount("devtmpfs","/dev","devtmpfs",0,NULL) ||
        mount("proc","/proc","proc",0,NULL) ||
        mount("sysfs","/sys","sysfs",0,NULL)) stop("mount failed");
    if (sample(DT_ROOT "compatible",compatible,sizeof(compatible))) stop("missing board");
    int vm=!strcmp(compatible,"linux,dummy-virt");
    if (!vm && strcmp(compatible,"sony,pdx215-generic")) stop("unexpected board");
    int fd=open("/root-id",O_RDONLY|O_CLOEXEC);
    if (fd<0 || read(fd,uuid,16)!=16) stop("missing UUID");
    close(fd);
    if (!vm) {
        // Keep simpledrm if the loader did not supply the expected framebuffer.
        for (int i=0;i<50 && access(FB054 "name",F_OK);i++) msleep(100);
        display054(1,NULL);
        fd=open("/lib/cirrus_cs40l2x.ko",O_RDONLY|O_CLOEXEC);
        if (fd>=0) {
            __nolibc_syscall3(__NR_finit_module,fd,"",0);
            close(fd);
        }
    }
    int found=0;
    for (int i=0;i<90;i++) {
        int count=find_root(disk,uuid);
        if (count<0 || count>1) stop("block identity or protection failed");
        if (count==1) { found=1; break; }
        sleep(1);
    }
    if (!found) stop("paired root absent");
    if (mount(disk,"/newroot","ext4",MS_RDONLY,"noload")) stop("cannot inspect USB root");
    if (access("/newroot/usr/lib/systemd/systemd",X_OK) ||
        access("/newroot/usr/local/bin/pdx-dashboard",X_OK) ||
        access("/newroot/etc/xperia-root",F_OK)) stop("unprepared filesystem");
    if (umount2("/newroot",0) || find_root(disk,uuid)!=1 ||
        mount(disk,"/newroot","ext4",MS_NOATIME,NULL)) stop("root not ready");
    if (chdir("/newroot") || mount("/sys","sys",NULL,MS_MOVE,NULL) ||
        mount("/proc","proc",NULL,MS_MOVE,NULL) || mount("/dev","dev",NULL,MS_MOVE,NULL) ||
        mount(".","/",NULL,MS_MOVE,NULL) || chroot(".") || chdir("/")) stop("switch root");
    char *args[]={"/usr/lib/systemd/systemd",NULL};
    char *env[]={"PATH=/usr/sbin:/usr/bin",NULL};
    execve(args[0],args,env);
    stop("systemd failed");
    return 1;
}
