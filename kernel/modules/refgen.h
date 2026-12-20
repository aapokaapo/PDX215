/* SPDX-License-Identifier: GPL-2.0-only */
/* Hold one temporary reference while CCF resolves the DSI pixel clocks. */
#include <linux/device.h>
#include <linux/regulator/consumer.h>
#include <linux/workqueue.h>

static struct device *consumer;
static struct regulator *refgen;

static void put_refgen(void)
{
	regulator_put(refgen);
	refgen = NULL;
	root_device_unregister(consumer);
	consumer = NULL;
}

static void release_refgen(struct work_struct *work)
{
	int ret = regulator_disable(refgen);

	if (ret) {
		pr_err("PDX054 REFGEN release failed %d\n", ret);
		return;
	}
	put_refgen();
	pr_info("PDX054 REFGEN temporary reference released\n");
}

static DECLARE_DELAYED_WORK(refgen_work, release_refgen);

static int __init prepare_refgen(void)
{
	struct device_node *host __free(device_node) =
		of_find_node_by_path("/soc@0/display-subsystem@ae00000/dsi@ae94000");
	int ret;

	if (!host || !of_property_present(host, "refgen-supply"))
		return -ENODEV;

	consumer = root_device_register("pdx215-dsi-handover");
	if (IS_ERR(consumer))
		return PTR_ERR(consumer);

	refgen = of_regulator_get_optional(consumer, host, "refgen");
	if (IS_ERR(refgen)) {
		root_device_unregister(consumer);
		return PTR_ERR(refgen);
	}

	ret = regulator_enable(refgen);
	if (ret) {
		put_refgen();
		return ret;
	}

	ret = regulator_is_enabled(refgen);
	if (ret <= 0) {
		release_refgen(NULL);
		return ret < 0 ? ret : -EIO;
	}

	pr_info("PDX054 REFGEN enabled before DSI registration\n");
	return 0;
}
