# Contributing to Fedora on PDX215

This repository contains the installer, Fedora integration and touchscreen dashboard for the Sony Xperia 1 III XQ-BC52. Report board-level driver and device-tree issues in [linux-sony-pdx215](https://github.com/aapokaapo/linux-sony-pdx215).

## Start without a phone

Fork the repository and create a topic branch from `main`. See [workstation setup](docs/install.md#workstation-setup) and [test dependencies](docs/advanced.md#development-tests). The following tests do not need a connected phone or personal firmware.

```sh
git switch -c topic
make test
make test-installer
make test-dashboard
git diff --check
```

| Change | Useful checks |
| --- | --- |
| Dashboard or translations | Run the dashboard suite with the documented fonts. Include simulated portrait and landscape examples for visual changes. |
| USB installer or storage | Cover cancellation, a rejected target and interrupted transfers. Keep UFS, microSD and USB selection explicit. |
| Kernel integration | Run `make check`. Explain any [board revision](boot/kernel.commit) change and link its passing build. |
| Firmware import | Use synthetic fixtures. A report can include the model, build ID and missing filename. Keep the actual firmware private. |

For a first contribution, improve a reproducible installation step, add a failure case or review a dashboard translation. Keep distribution defaults independent of personal services, home networks and accounts.

## Pull requests

Explain the observed problem and how you tested the fix. Distinguish host tests, emulation and physical-device observations. A physical test is optional. Read [recovery requirements](docs/install.md#recovery-and-backups) before any boot or storage changes. Never flash or erase a phone just to reproduce a report.

Check staged files before submitting. Exclude `out/`, `stock/`, signing keys, QR codes, credentials, personal addresses, logs and device identifiers. Preserve existing notices and follow [licensing](LICENSING.md) and the [code of conduct](CODE_OF_CONDUCT.md). Report vulnerabilities [privately](SECURITY.md).
