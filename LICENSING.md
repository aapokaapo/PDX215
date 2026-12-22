# Licensing and sources

Original project code, configuration, translations, documentation and original dashboard illustrations are licensed under the [GNU General Public License, version 2 only](LICENSE) (`GPL-2.0-only`). The legacy Linux SPDX identifier `GPL-2.0` means version 2 only. Preserve existing notices and the terms of third-party material.

| Material | Origin and treatment |
| --- | --- |
| Fedora | The build obtains Fedora packages separately. They retain their own licenses. The project is independent of Fedora and Sony. |
| Kernel and headers | [boot/kernel.commit](boot/kernel.commit) selects a specific [board repository](https://github.com/aapokaapo/linux-sony-pdx215) commit. Upstream Linux files, exported headers and separately obtained modules retain their own terms. |
| Board data | [Thermal policy](boot/sony.h) describes the tested XQ-BC52 configuration. The [firmware manifest](firmware/firmware.sha256) contains filenames and hashes. The user supplies the matching device files and recovery image. |
| Dashboard examples | [Screenshots](docs/images/) use simulated data. Third-party fonts and marks retain their own rights. |

No license to redistribute proprietary device firmware, recovery images or trademarks is granted here. Generated files may contain device-specific data, credentials and software with separate redistribution obligations. Keep `out/` and `stock/` private.
