// SPDX-License-Identifier: GPL-2.0-only
// Exercise initramfs detection against synthetic sysfs values and a file.
#include <assert.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static const char *card="SD", *driver="ufshcd";

static int sample(const char *path, char *value, int size)
{
    const char *data;
    if (!strcmp(path,"/sys/class/block/mmcblk2/device/type")) data=card;
    else if (!strcmp(path,"/sys/class/scsi_host/host12/proc_name")) data=driver;
    else return -1;
    return snprintf(value,size,"%s",data)>=size ? -1 : 0;
}

#include "boot/storage.h"

int main(void)
{
    assert(medium_name("ufs")==UFS);
    assert(medium_name("microsd")==MICROSD);
    assert(medium_name("usb")==USB);
    assert(medium_name("")==UNKNOWN);
    assert(transport("/devices/platform/usb-controller/usb12/12-3/host12/block/sda","sda")==USB);
    assert(transport("/devices/usb1xxx/block/sda","sda")==UNKNOWN);
    assert(transport("/devices/platform/host12/target12:0:0/block/sdb","sdb")==UFS);
    driver="other";
    assert(transport("/devices/platform/host12/block/sda","sda")==UNKNOWN);
    assert(transport("/devices/host1234/block/sda","sda")==UNKNOWN);
    assert(transport("/devices/mmc/block/mmcblk2","mmcblk2")==MICROSD);
    card="MMC";
    assert(transport("/devices/mmc/block/mmcblk2","mmcblk2")==UNKNOWN);
    assert(!userdata("fake","fake"));

    FILE *disk=tmpfile();
    assert(disk);
    int fd=fileno(disk);
    unsigned char header[92]="EFI PART",entry[128]={0};
    header[72]=2;
    header[80]=2;
    header[84]=128;
    entry[33]=4; // LBA 1024
    entry[40]=255;
    entry[41]=7; // LBA 2047
    for (int i=0;i<8;i++) entry[56+i*2]="userdata"[i];
    assert(pwrite(fd,header,sizeof(header),4096)==sizeof(header));
    assert(pwrite(fd,entry,sizeof(entry),8192+128)==sizeof(entry));
    assert(geometry(fd,2,8192,8192));
    assert(!geometry(fd,1,8192,8192));
    assert(!geometry(fd,2,8193,8192));
    assert(!geometry(fd,2,8200,8192));
    assert(!geometry(fd,2,8192,8184));
    assert(!geometry(fd,3,8192,8192));
    assert(pwrite(fd,"x",1,8192+128+56+16)==1);
    assert(!geometry(fd,2,8192,8192));
    fclose(disk);
    return 0;
}
