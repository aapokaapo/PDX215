# Reporting a security issue

Report issues in the current `main` branch to the [maintainer](MAINTAINERS). Older snapshots have no separate maintenance branch.

Use [Report a vulnerability](https://github.com/aapokaapo/PDX215/security/advisories/new) when available. If the private form is unavailable, open an issue titled **Request for private security contact** with no technical details. Wait for a private channel before sharing a reproducer.

Include the commit, phone model, affected component, expected behaviour and impact. Describe the minimum steps needed to reproduce the problem on disposable data. Keep sensitive information out of public issues, commit messages and workflow logs.

Never attach firmware, disk dumps, boot images, signing keys, credentials, Wi-Fi QR codes or unfiltered logs. Remove serial numbers, radio and SIM identifiers, account names, addresses and local paths. If you have published a secret, revoke it first and alert the maintainer privately.

For an issue isolated to the board kernel, use the [kernel security policy](https://github.com/aapokaapo/linux-sony-pdx215/blob/main/SECURITY.md).
