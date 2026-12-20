// SPDX-License-Identifier: GPL-2.0-only
// Accept exactly one transport and the filesystem UUID paired at build time.
enum medium { UNKNOWN, UFS, MICROSD, USB };

static enum medium medium_name(const char *s)
{
    if (!strcmp(s,"ufs")) return UFS;
    if (!strcmp(s,"microsd")) return MICROSD;
    if (!strcmp(s,"usb")) return USB;
    return UNKNOWN;
}

static int usb_path(const char *link)
{
    const char *bus = link;
    while ((bus=strstr(bus,"/usb"))) {
        bus += 4;
        if (*bus<'0' || *bus>'9') continue;
        while (*bus>='0' && *bus<='9') bus++;
        if (*bus=='/') return 1;
    }
    return 0;
}

static enum medium transport(const char *link, const char *parent)
{
    char path[128],value[64];
    if (!strncmp(parent,"mmcblk",6)) {
        snprintf(path,sizeof(path),"/sys/class/block/%s/device/type",parent);
        return !sample(path,value,sizeof(value)) && !strcmp(value,"SD") ? MICROSD : UNKNOWN;
    }
    if (strncmp(parent,"sd",2)) return UNKNOWN;
    if (usb_path(link)) return USB;
    const char *host = strstr(link,"/host");
    if (!host) return UNKNOWN;
    char *end;
    long id = strtol(host+5,&end,10);
    if (end==host+5 || *end!='/' || id<0 || id>65535) return UNKNOWN;
    snprintf(path,sizeof(path),"/sys/class/scsi_host/host%ld/proc_name",id);
    return !sample(path,value,sizeof(value)) && !strcmp(value,"ufshcd") ? UFS : UNKNOWN;
}

// The Linux GPT parser has already validated the partition table. Cross-check
// the selected entry against sysfs without assuming a LUN or partition number.
// The XQ-BC52 UFS and the QEMU UFS fixture use 4096-byte logical sectors.
static int geometry(int fd, long part, long start, long size)
{
    unsigned char header[92],entry[128];
    unsigned long long table,first,last;
    unsigned int count,stride;
    static const char name[] = "u\0s\0e\0r\0d\0a\0t\0a\0\0";
    if (part<1 || start<=0 || size<=0 || start%8 || size%8 ||
        lseek(fd,4096,SEEK_SET)!=4096 || read(fd,header,sizeof(header))!=sizeof(header) ||
        memcmp(header,"EFI PART",8)) return 0;
    memcpy(&table,header+72,8);
    memcpy(&count,header+80,4);
    memcpy(&stride,header+84,4);
    if (table!=2 || part>count || count>4096 || stride!=sizeof(entry)) return 0;
    long offset=8192+(part-1)*128;
    if (lseek(fd,offset,SEEK_SET)!=offset || read(fd,entry,sizeof(entry))!=sizeof(entry) ||
        memcmp(entry+56,name,sizeof(name))) return 0;
    memcpy(&first,entry+32,8);
    memcpy(&last,entry+40,8);
    return first==(unsigned long long)start/8 && last==first+(size/8)-1;
}

static long block_number(const char *device, const char *key)
{
    char path[192],value[40],*end;
    snprintf(path,sizeof(path),"/sys/class/block/%s/%s",device,key);
    if (sample(path,value,sizeof(value))) return -1;
    long result=strtol(value,&end,10);
    return end==value || *end ? -1 : result;
}

static int userdata(const char *device, const char *parent)
{
    char path[192],info[1024];
    snprintf(path,sizeof(path),"/sys/class/block/%s/uevent",device);
    if (sample(path,info,sizeof(info))) return 0;
    static const char key[]="\nPARTNAME=userdata";
    const char *label=strstr(info,key);
    if (!label || (label[sizeof(key)-1] && label[sizeof(key)-1]!='\n')) return 0;
    if (block_number(parent,"queue/logical_block_size")!=4096) return 0;
    snprintf(path,sizeof(path),"/dev/%s",parent);
    int fd=open(path,O_RDONLY|O_CLOEXEC);
    if (fd<0) return 0;
    int ok=geometry(fd,block_number(device,"partition"),block_number(device,"start"),
                    block_number(device,"size"));
    close(fd);
    return ok;
}
