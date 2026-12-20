// SPDX-License-Identifier: GPL-2.0-only
#include <linux/module.h>
#include <linux/of.h>
#include "enable.h"
#include "refgen.h"

static bool activate;
module_param(activate, bool, 0);
MODULE_PARM_DESC(activate, "Request one display takeover until reboot");

static int __init pdx_start(void)
{
	const char *token = "msm_drm.dsi_display0=somc,1_panel:";
	const char *args, *state, *p;
	int id = 0, ret;
	unsigned int i;

	if (!activate || !of_machine_is_compatible("sony,pdx215-generic"))
		return -ENODEV;
	if (of_property_read_string(of_chosen, "bootargs", &args))
		return -EINVAL;
	p = strstr(args, token);
	if (!p || (p != args && p[-1] != ' '))
		return -EINVAL;
	p += strlen(token);
	if (*p && *p != ' ')
		return -EINVAL;
	for (i = 0; i < ARRAY_SIZE(paths); i++) {
		struct device_node *np __free(device_node) = of_find_node_by_path(paths[i]);

		if (!np || of_property_read_string(np, "status", &state) ||
		    strcmp(state, "disabled"))
			return -EBUSY;
		if (i == DISPCC_INDEX && !of_device_is_compatible(np, "qcom,sm8350-dispcc"))
			return -ENODEV;
		if (!i && !of_device_is_compatible(np, "sony,pdx215-panel1-retained"))
			return -ENODEV;
	}

	ret = prepare_refgen();
	if (ret) {
		pr_err("PDX054 REFGEN unavailable %d, keeping SimpleDRM\n", ret);
		return ret;
	}

	ret = of_overlay_fdt_apply(overlay, sizeof(overlay), &id, NULL);
	if (ret && id <= 0)
		release_refgen(NULL);
	else
		schedule_delayed_work(&refgen_work, msecs_to_jiffies(12000));
	if (ret && id > 0) {
		pr_err("PDX054 partial overlay %d (%d), reboot required\n", id, ret);
		/* Do not unbind a partially initialized display or allow retries. */
		return 0;
	}
	pr_info("PDX054 display overlay %d result %d\n", id, ret);
	return ret;
}
module_init(pdx_start);

MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("PDX215 one-shot retained panel test");
