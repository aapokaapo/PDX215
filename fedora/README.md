# Fedora, SSH and Cockpit

Follow the [installation guide](../docs/install.md) to prepare Fedora on UFS, microSD or USB. Fedora Minimal runs systemd and NetworkManager. The build installs Cockpit, the dashboard and the Podman runtime. It creates no workloads or saved network profiles.

## First sign-in

Connect Ethernet on a trusted LAN and look for the DHCP lease for `xperia`. The `admin` account has sudo access through the wheel group. Its unique initial password is in `out/phone/admin-password` on your workstation. Keep this file private and change the password with `passwd` after signing in.

- **SSH** is enabled on port 22. Run `ssh admin@<phone-ip>`, replacing the placeholder with the DHCP address. To add your public key at build time, append `SSH_PUBLIC_KEY="$HOME/.ssh/id_ed25519.pub"` to your chosen `make phone` command. Password login remains available. The phone generates its own SSH host keys on first boot.
- **Cockpit** is enabled at `https://<phone-ip>:9090`. Use the same account. The initial certificate may be self-signed.

Verify the SSH host key or Cockpit certificate over a trusted channel before entering credentials. Check unexpected changes before reconnecting. Root login is locked.

The local display starts the dashboard automatically under the separate unprivileged `dashboard` account. Anyone with physical access can operate its controls, including Wi-Fi sharing. Only display the Wi-Fi QR code to trusted people. The QR code contains the network password.

## Settings

Swipe between pages. Settings defaults to English and provides language, orientation, sensor groups, brightness, dimming and screen timeout controls. The Podman page reflects the local user's workloads.

## Screen timeout

The dashboard and hardware key service both read `/etc/pdx-idle.conf` through systemd. The defaults are 300 seconds before blanking and 30 seconds of dimming. Set either value to zero to disable that behavior. A nonzero blanking timeout must be at least ten seconds. Dimming starts no earlier than halfway through the timeout. A saved dashboard preference overrides these defaults.

## Battery charge limit

Open **Settings → Charge limit** on the touchscreen. The default is 80%. Choose 50–100% in five-point steps. Raising the target above 80% requires confirmation because prolonged high charge can shorten battery life. Cancel leaves the previous setting intact.

![Confirming an example increase from 80% to 85%](../docs/images/charge-limit.png)

The dashboard saves the system policy in `/var/lib/pdx-charge/limit`. The Fedora thermal service rechecks it every few seconds and falls back to 80% on missing or invalid input. The assistant-key LED scales to this target. The usual resume threshold is five points below it. A timed hold can also expire, so the configured target is a preference and actual charge may vary. Temperature and battery health checks still apply.
