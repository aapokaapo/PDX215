// SPDX-License-Identifier: GPL-2.0
// XQ-BC52 61.2.A.0.472A DEFAULT assign3_therm monitors and DTBO 6.
// Report the thermal ceiling to the kernel. No direct charger writes.
static const int trip032[] = {47300,47800,48400,48900,49500,50000,50500,
    51100,51600,52200,52700,53200,53800,54800,55900,57000,58100,59100,60200,61300};
static const int clear032[] = {46200,47300,47800,48400,48900,49500,50000,
    50500,51100,51600,52200,52700,53200,53800,54800,55900,57000,58100,59100,60200};
static const int level032[] = {0,2,3,4,5,6,7,8,9,10,11,12,12,12,12,12,12,12,12,12,12};
// Both wired input tables are identical for this product.
static const int icl032[] = {3000,2750,2500,2250,2000,1750,1500,1250,1000,750,500,250,100,0,0};
static const int fcc032[] = {4450,4050,3650,3250,2850,2500,2150,1800,1450,1100,750,400,50,0,0};

static int update032(int *step,int temp)
{
    while (*step < 20 && temp >= trip032[*step]) ++*step;
    while (*step > 0 && temp < clear032[*step-1]) --*step;
    return level032[*step];
}

static int read032(int *temp)
{
    static int index;
    char path[144],raw[32],*end;
    for (int i=0;i<16;i++) {
        int n=(index+i)%16;
        snprintf(path,sizeof(path),"/sys/bus/iio/devices/iio:device%d/in_temp_assign3_therm_input",n);
        if (sample(path,raw,sizeof(raw))) continue;
        index=n;
        int neg=raw[0]=='-';
        if (raw[neg]<'0' || raw[neg]>'9' || strlen(raw+neg)>6) return -1;
        unsigned long t=strtoul(raw+neg,&end,10);
        if (*end || t>(neg?40000UL:125000UL)) return -1;
        *temp=neg?-(int)t:(int)t;
        return 0;
    }
    return -1;
}

static void thermal_log(const char *line)
{
#ifdef PDX_SYSTEMD
    puts(line);
#else
    attr("/dev/kmsg",line);
#endif
}

#include "charge/policy.h"
#ifdef PDX_SYSTEMD
#include "fedora/charge.h"
#endif
#define CHARGE_DEVICE "/sys/class/power_supply/qcom-battmgr-bat/device/"

static int charge_value(const char *path, unsigned max, unsigned *out)
{
    char raw[16], *end;
    if (sample(path,raw,sizeof(raw)) || raw[0]<'0' || raw[0]>'9' || strlen(raw)>4)
        return -1;
    unsigned long value=strtoul(raw,&end,10);
    if (*end || value>max) return -1;
    *out=value;
    return 0;
}

static void refresh_charge_pause(void)
{
    static int failed;
    char request[16];
    unsigned soc, left;
    if (charge_value(CHARGE_DEVICE "sony_charge_soc",100,&soc) ||
        charge_value(CHARGE_DEVICE "sony_charge_pause_s",3600,&left))
        return;
    // The kernel reports the remaining lease against CLOCK_BOOTTIME.
    // Reuse it across service restarts without persisting wall-clock time.
    unsigned long long remaining=left;
#ifdef PDX_SYSTEMD
    static unsigned previous;
    struct charge_policy cfg = fedora_charge_policy();
    if (previous && cfg.stop > previous) remaining = 0;
    previous = cfg.stop;
#else
    struct charge_policy cfg = default_charge_policy;
#endif
    if (charge_pause(&cfg,0,&remaining,soc)<0) return;
    snprintf(request,sizeof(request),"%u",(unsigned)remaining);
    int error=!!attr(CHARGE_DEVICE "sony_charge_pause_s",request);
    if (error!=failed)
        thermal_log(error ? "Charge pause request failed" : "Charge pause requests restored");
    failed=error;
}

static void thermal032(void)
{
    static int step, previous=-2, ticks, write_failed=-1;
    char line[192];
    int temp=0,level=-1;
    if (!read032(&temp)) level=update032(&step,temp);
    int changed=previous!=level;
    if (++ticks<5 && !changed) return;
    previous=level;
    ticks=0;
    snprintf(line,sizeof(line),"thermal %d",level<0 ? 0 : fcc032[level]);
    int failed=!!attr("/sys/class/power_supply/qcom-battmgr-bat/device/sony_charge_care",line);
    if (!failed && level>=0) refresh_charge_pause();
    if (failed!=write_failed) {
        if (failed) thermal_log("PDX215 thermal ceiling unavailable");
        else if (write_failed==1) thermal_log("PDX215 thermal ceiling restored");
        write_failed=failed;
    }
#ifdef PDX_SYSTEMD
    // Refresh the lease even when there is no new event for the journal.
    if (!changed) return;
#endif
    if (level<0) {
        thermal_log("PDX035 assign3_therm unavailable");
        return;
    }
    snprintf(line,sizeof(line),"PDX035 DEFAULT assign3_mC=%d level=%d thermal_icl_mA=%d thermal_fcc_mA=%d",
             temp,level,icl032[level],fcc032[level]);
    thermal_log(line);
}

static void delay032(void)
{
    for (int i=0;i<5;i++) {
        sleep(1);
        if (i<4) thermal032();
    }
}
