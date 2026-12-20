// SPDX-License-Identifier: GPL-2.0
/* Userspace policy only. The driver owns thermal limits and OEM voting. */
#ifndef PDX_CHARGE_POLICY_H
#define PDX_CHARGE_POLICY_H

struct charge_policy {
    unsigned stop, resume, hold_seconds;
};

static const struct charge_policy default_charge_policy = {80, 75, 1800};

/* Update on a validated online sample, using CLOCK_BOOTTIME seconds.
 * A negative result means no decision, never permission to increase FCC.
 */
static int charge_pause(const struct charge_policy *cfg, unsigned long long now,
                        unsigned long long *until, int capacity)
{
    if (cfg->resume >= cfg->stop || cfg->stop > 100 || !cfg->hold_seconds)
        return -1;
    if (capacity < 0 || capacity > 100)
        return -1;
    if ((unsigned)capacity >= cfg->stop)
        *until = now + cfg->hold_seconds;
    else if ((unsigned)capacity <= cfg->resume || *until <= now)
        *until = 0;
    return *until > now;
}
#endif
