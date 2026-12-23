// SPDX-License-Identifier: GPL-2.0
// Select the paired Fedora filesystem on exactly one configured transport.
#include <nolibc.h>
#include <linux/fs.h>
#include <linux/mount.h>
#include "io.h"
#include "boot.h"
#include "storage.h"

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

struct root_device {
    char name[64],parent[64],path[72];
};

static int protect(const char *dev)
{
    int fd=open(dev,O_RDONLY|O_NONBLOCK|O_CLOEXEC),one=1,ro=0;
    if (fd<0) return -1;
    if (!ioctl(fd,BLKROGET,&ro) && !ro) {
        ioctl(fd,BLKROSET,&one);
        if (ioctl(fd,BLKROGET,&ro)) ro=0;
    }
    close(fd);
    return ro ? 0 : -1;
}

// Do not set the parent disk read-only when the root is one of its
// partitions. Protect every other internal partition before the first mount.
enum { RESCAN = -2 };

static int scan_once(struct root_device *root, enum medium target,
                const unsigned char *uuid, int guard)
{
    char data[4096] __attribute__((aligned(8)));
    int dir=open("/sys/class/block",O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    int count=0,n;
    if (dir<0) return -1;
    while ((n=getdents64(dir,(void *)data,sizeof(data)))>0) {
        for (int i=0;i<n;) {
            struct linux_dirent64 *d=(void *)(data+i);
            i+=d->d_reclen;
            const char *name=d->d_name;
            if (strncmp(name,"sd",2) && strncmp(name,"mmcblk",6)) continue;
            char sys[128],link[1024],dev[72];
            if (strlen(name)>=sizeof(root->name)) goto fail;
            snprintf(sys,sizeof(sys),"/sys/class/block/%s",name);
            snprintf(dev,sizeof(dev),"/dev/%s",name);
            int len=readlink(sys,link,sizeof(link)-1);
            if (len<0 && (errno==ENOENT || errno==ENODEV)) {
                // A directory entry can disappear between getdents and readlink.
                // Only listing is best effort. Never approve a partial guard pass.
                if (!uuid && !guard) continue;
                close(dir);
                return RESCAN;
            }
            if (len<=0 || len>=(int)sizeof(link)-1) goto fail;
            link[len]=0;
            char *parent=strstr(link,"/block/");
            if (!parent) goto fail;
            parent+=7;
            char *child=strchr(parent,'/');
            if (child) *child=0;
            if (!*parent || strlen(parent)>=sizeof(root->parent)) goto fail;
            if (guard) {
                if (strcmp(name,root->parent) && strcmp(name,root->name) &&
                    !usb_path(link) && protect(dev)) goto fail;
                continue;
            }
            if (transport(link,parent)!=target) continue;
            if (target==UFS && (!child || !userdata(name,parent))) continue;
            if (!uuid) {
                printf("%s %s\n",name,parent);
                continue;
            }
            if (matches(dev,uuid)) {
                if (++count>1) goto fail;
                strcpy(root->name,name);
                strcpy(root->parent,parent);
                strcpy(root->path,dev);
            }
        }
    }
    close(dir);
    return n<0 ? -1 : count;
fail:
    close(dir);
    return -1;
}

static int scan(struct root_device *root, enum medium target,
                const unsigned char *uuid, int guard)
{
    for (int attempt=0; attempt<4; attempt++) {
        int result=scan_once(root,target,uuid,guard);
        if (result!=RESCAN) return result;
    }
    // Discovery has an outer retry loop. Protection must finish in full.
    return guard ? -1 : 0;
}

static void stop(const char *why)
{
    printf("Xperia RAM recovery: %s. Powering off in 30 seconds.\n",why);
    sleep(30);
    reboot(LINUX_REBOOT_CMD_POWER_OFF);
    for (;;) sleep(60);
}

// These helpers exist only in the initial RAM filesystem. The same transport
// and GPT checks are used by both the installer and the normal boot path.
static int helper(int argc, char **argv)
{
    char medium[16];
    struct root_device disk;
    if (sample("/root-target",medium,sizeof(medium))) return 1;
    enum medium target=medium_name(medium);
    if (target==UNKNOWN) return 1;
    if (argc==2 && !strcmp(argv[1],"--candidates"))
        return scan(&disk,target,NULL,0)!=0;
    if (argc==4 && !strcmp(argv[1],"--guard") &&
        strlen(argv[2])<sizeof(disk.name) && strlen(argv[3])<sizeof(disk.parent)) {
        strcpy(disk.name,argv[2]);
        strcpy(disk.parent,argv[3]);
        return scan(&disk,target,NULL,1)!=0;
    }
    if (argc!=2 || strcmp(argv[1],"--confirm")) return 1;
    int fd=input_key_fd("pmic_resin","pmic_resin/input0",KEY_VOLUMEUP);
    if (fd<0) return 1;
    int pressed=0;
    for (int i=0;i<600;i++) {
        struct input_event ev;
        while (read(fd,&ev,sizeof(ev))==sizeof(ev)) {
            if (ev.type!=EV_KEY || ev.code!=KEY_VOLUMEUP) continue;
            if (ev.value==1) pressed=1;
            if (pressed && ev.value==0) return 0;
        }
        msleep(100);
    }
    return 1;
}

static int installer(char *mode)
{
    int status;
    pid_t pid=fork();
    if (!pid) {
        char *args[]={"/installer",mode,NULL};
        char *env[]={"PATH=/usr/bin:/bin",NULL};
        execve(args[0],args,env);
        _exit(1);
    }
    return pid>0 && waitpid(pid,&status,0)==pid && status==0;
}

int main(int argc, char **argv)
{
    char compatible[256],medium[16];
    struct root_device disk,again;
    unsigned char uuid[16];
    if (getpid()!=1) return helper(argc,argv);
    if (mount("devtmpfs","/dev","devtmpfs",0,NULL) ||
        mount("proc","/proc","proc",0,NULL) ||
        mount("sysfs","/sys","sysfs",0,NULL)) stop("mount failed");
    if (sample(DT_ROOT "compatible",compatible,sizeof(compatible))) stop("missing board");
    int vm=!strcmp(compatible,"linux,dummy-virt");
    if (!vm && strcmp(compatible,"sony,pdx215-generic")) stop("unexpected board");
    if (sample("/root-target",medium,sizeof(medium))) stop("missing storage target");
    enum medium target=medium_name(medium);
    if (target==UNKNOWN) stop("invalid storage target");
    printf("Fedora target %s\n",medium);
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
    int found=0,installed=0;
    for (int i=0;i<90;i++) {
        int count=scan(&disk,target,uuid,0);
        if (count<0 || count>1) stop("block identity or protection failed");
        if (count==1) { found=1; break; }
        char role[20];
        if (i>=5 && ((!vm && !sample("/sys/class/usb_role/a600000.usb-role-switch/role",role,sizeof(role))
                      && !strcmp(role,"device")) || (vm && !access("/dev/vport0p1",F_OK)))) break;
        sleep(1);
    }
    if (!found) {
        if (vm && access("/dev/vport0p1",F_OK)) stop("paired root absent");
        if (!installer("receive")) stop("installation cancelled or failed");
        if (scan(&disk,target,uuid,0)!=1) stop("installed root unavailable");
        installed=1;
    }
    if (scan(&disk,target,uuid,1)<0) stop("cannot protect other partitions");
    printf("Paired %s root %s\n",medium,disk.path);
    if (mount(disk.path,"/newroot","ext4",MS_RDONLY,"noload")) stop("cannot inspect paired root");
    if (access("/newroot/usr/lib/systemd/systemd",X_OK) ||
        access("/newroot/usr/local/bin/pdx-dashboard",X_OK) ||
        access("/newroot/etc/xperia-root",F_OK)) stop("unprepared filesystem");
    if (umount2("/newroot",0) || scan(&again,target,uuid,0)!=1 ||
        strcmp(disk.path,again.path) || strcmp(disk.parent,again.parent) ||
        scan(&again,target,uuid,1)<0 || mount(again.path,"/newroot","ext4",MS_NOATIME,NULL)) stop("root not ready");
    if (installed) {
        if (!installer("configure")) stop("network setup failed");
        puts("Fedora installation complete. Starting Fedora.");
    }
    if (chdir("/newroot") || mount("/sys","sys",NULL,MS_MOVE,NULL) ||
        mount("/proc","proc",NULL,MS_MOVE,NULL) || mount("/dev","dev",NULL,MS_MOVE,NULL) ||
        mount(".","/",NULL,MS_MOVE,NULL) || chroot(".") || chdir("/")) stop("switch root");
    char *args[]={"/usr/lib/systemd/systemd",NULL};
    char *env[]={"PATH=/usr/sbin:/usr/bin",NULL};
    execve(args[0],args,env);
    stop("systemd failed");
    return 1;
}
