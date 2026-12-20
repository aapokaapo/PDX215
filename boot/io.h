// SPDX-License-Identifier: GPL-2.0
#define DT_ROOT "/sys/firmware/devicetree/base/"
static int send_bytes(int fd, const char *p, int len)
{
    while (len > 0) {
        int n = write(fd, p, len);
        if (n <= 0) return -1;
        p += n;
        len -= n;
    }
    return 0;
}


static int attr(const char *path, const char *value)
{
    int fd = open(path, O_WRONLY);
    if (fd < 0) return -1;
    int rc = send_bytes(fd, value, strlen(value));
    close(fd);
    return rc;
}

static int sample(const char *path, char *buf, int size)
{
    buf[0] = 0;
    int fd = open(path, O_RDONLY);
    if (fd < 0) return -1;
    int n = read(fd,buf,size-1);
    close(fd);
    if (n <= 0 || n >= size-1) { buf[0] = 0; return -1; }
    if (buf[n-1] == '\n') n--;
    buf[n] = 0;
    return 0;
}
