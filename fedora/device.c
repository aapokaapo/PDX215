// SPDX-License-Identifier: GPL-2.0
#include <nolibc.h>
#include <linux/fs.h>
#include <linux/mount.h>
#define PDX_SYSTEMD
#include "../boot/io.h"
#include "../boot/sony.h"
#include "../boot/boot.h"

int main(int argc, char **argv)
{
    char model[128];
    if (argc != 2 || sample(DT_ROOT "compatible", model, sizeof(model)) ||
        strcmp(model, "sony,pdx215-generic")) return 2;
    if (!strcmp(argv[1], "battery")) {
        unsigned capacity;
        if (charge_value("/sys/class/power_supply/qcom-battmgr-bat/capacity",
                         100, &capacity)) return 1;
        printf("%u %u\n", capacity, fedora_charge_policy().stop);
        return 0;
    }
    if (!strcmp(argv[1], "thermal")) {
        for (;;) {
            thermal032();
            sleep(1);
        }
    }
    if (!strcmp(argv[1], "release")) {
        const char *vib = "/sys/class/leds/vibrator/brightness";
        if (!attr(vib, "1")) {
            msleep(120);
            if (attr(vib, "0")) puts("vibration stop failed");
        }
        int fd = input_key_fd("pmic_pwrkey", "pmic_pwrkey/input0", KEY_POWER);
        if (wait_power_release(fd)) puts("power release unconfirmed");
        if (fd >= 0) close(fd);
        return 0;
    }
    return 2;
}
