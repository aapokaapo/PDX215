// SPDX-License-Identifier: GPL-2.0-only
// Only the dashboard owns this directory. Never follow links or wait on a FIFO
// in the root thermal monitor. A missing or malformed setting means 80/75.
#ifndef PDX_LIMIT_FILE
#define PDX_LIMIT_FILE "/var/lib/pdx-charge/limit"
#endif
static struct charge_policy fedora_charge_policy(void)
{
    struct charge_policy cfg = default_charge_policy;
    int fd = open(PDX_LIMIT_FILE, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) return cfg;
    struct stat st;
    char data[5];
    int n = (!fstat(fd, &st) && S_ISREG(st.st_mode)) ? read(fd, data, sizeof(data)) : -1;
    close(fd);
    if (n <= 0 || n >= (int)sizeof(data)) return cfg;
    if (data[n-1] == '\n') --n;
    unsigned limit;
    if (n == 3 && !memcmp(data, "100", 3)) limit = 100;
    else if (n == 2 && data[0] >= '5' && data[0] <= '9' &&
             (data[1] == '0' || data[1] == '5'))
        limit = (data[0] - '0') * 10 + data[1] - '0';
    else return cfg;
    cfg.stop = limit;
    cfg.resume = limit - 5;
    return cfg;
}

// A running Fedora monitor renews an active hold until the resume threshold.
// Without fresh samples the kernel lease still expires. Never start a new
// hold inside the margin while charging up towards the selected limit.
static inline int fedora_charge_pause(const struct charge_policy *cfg,
                                      unsigned long long *remaining, int soc)
{
    int paused = charge_pause(cfg, 0, remaining, soc);
    if (paused > 0)
        *remaining = cfg->hold_seconds;
    return paused;
}
