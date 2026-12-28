# Fedora, SSH and Cockpit

Follow the [installation guide](../docs/install.md) to prepare Fedora on UFS, microSD or USB. Fedora Minimal runs systemd and NetworkManager. The build installs Cockpit, the dashboard and the Podman runtime. It creates no workloads. The USB installer can add your network profile on the phone at installation time.

## First sign-in

Find the address on the dashboard Network page or look for the DHCP lease for `xperia` on your Wi-Fi or wired LAN. The `admin` account has sudo access through the wheel group. Its unique initial password is in `out/phone/admin-password` on your workstation. Keep this file private and change the password with `passwd` after signing in.

- **SSH** is enabled on port 22. Run `ssh admin@<phone-ip>`, replacing the placeholder with the DHCP address. To add your public key at build time, append `SSH_PUBLIC_KEY="$HOME/.ssh/id_ed25519.pub"` to your chosen `make phone` command. Password login remains available. The phone generates its own SSH host keys on first boot.
- **Cockpit** is enabled at `https://<phone-ip>:9090`. Use the same account. The initial certificate may be self-signed.

Verify the SSH host key or Cockpit certificate over a trusted channel before entering credentials. Check unexpected changes before reconnecting. Root login is locked.

The local display starts the dashboard automatically under the separate unprivileged `dashboard` account. Anyone with physical access can operate its controls, including Wi-Fi sharing. Only display the Wi-Fi QR code to trusted people. The QR code contains the network password.

## Network management

The [USB installer](../docs/install.md#network-preference) offers Wi-Fi by default. The selected Wi-Fi or mobile profile reconnects automatically with a route metric of 50. When mobile is preferred, the optional Wi-Fi profile uses 650 so you can still manage the phone on the LAN. Lower metrics win for equivalent routes. Without an explicit preference, the defaults are Ethernet (100), Wi-Fi (650) and mobile (950). These priorities apply to available connections. They do not monitor Internet reachability.

Inspect connections with `nmcli device status`, `nmcli connection show --active` and `ip route`. To add a network later, use `sudo nmcli --ask device wifi connect "your SSID"`. Keep a second way to reach the phone before changing your current route.

Wi-Fi setup creates a random local MAC address per installation for scanning and connecting to the initial network. The passphrase stays in a root-only NetworkManager file on the Fedora filesystem. Protect the storage. The files on the workstation contain the pairing key and initial admin password. They do not contain your Wi-Fi passphrase.

If Wi-Fi is missing check `systemctl status pdx-wifi` and `sudo journalctl -b -u pdx-wifi -u NetworkManager`. The service checks the Sony firmware before enabling the radio once per boot. For [experimental mobile data](../docs/advanced.md#cellular-data-experimental), check `mmcli -L` before troubleshooting the APN. The supplied profile requires a provisioned modem and an unlocked SIM.

## Experimental phone peripherals

The [board hardware plan](https://github.com/aapokaapo/linux-sony-pdx215/blob/main/docs/hardware.md)
distinguishes build support from hardware tests. New Fedora builds include
BlueZ and atheros-firmware. The build copies the WCN6855 rampatch and
generic NVM from that Fedora filesystem into the initramfs. Installing
the RPM on an existing system alone is insufficient if the UART probes
before the root filesystem is available. Rebuild the matching initramfs
with the two files listed in [build.py](build.py).

On the Xperia UART, `pdx-bluetooth.service` asks BlueZ whether a public
address is missing. It preserves configured controllers. Otherwise it
generates a local address once per installation and stores it in
`/var/lib/pdx-bluetooth/address` (root only). This fallback is independent
of the factory identity. Do not copy it to a second phone. An administrator
can supply the phone's own Bluetooth address there before first pairing.
Changing the address can require pairing again.

Check `systemctl status pdx-bluetooth bluetooth`, `sudo btmgmt info`
and `bluetoothctl show`. To test discovery without pairing, use
`bluetoothctl --timeout 10 scan on`. A focused XQ-BC52 test found nearby
devices with Wi-Fi active. Bluetooth audio, pairing, suspend and
board-specific NVM calibration still need testing.

The default dashboard uses the Fedora FIFO reader. For an optional 60-second
evdev trial, copy [test-touch.sh](../scripts/test-touch.sh) to the phone
and run `sudo bash test-touch.sh` over SSH on a booted XQ-BC52 with the matching
kernel and dashboard. The script checks the bus, stops the reader, and
creates a temporary AC3792 client. It restores the reader on exit. Keep SSH
available during the test. Check `systemctl is-active pdx-touch` afterwards.
The trial makes no persistent boot change.

## Optional VPN software

The [USB installer](../docs/install.md#optional-vpn-software) records your selection for the first Fedora boot. The background service installs only the selected applications and their dependencies. [WireGuard tools](https://packages.fedoraproject.org/pkgs/wireguard-tools/wireguard-tools/) come from Fedora. [ZeroTier](https://www.zerotier.com/download/) and [Tailscale](https://pkgs.tailscale.com/stable/fedora/tailscale.repo) use their respective HTTPS repositories. Each added repository is restricted to that application's package and remains available for updates. The helper checks the downloaded signing key against a pinned digest and DNF checks RPM signatures.

Check progress with `sudo journalctl -b -u pdx-install-vpn.service`. A successful installation removes `/etc/pdx-vpn-install`. If a download fails, the request remains for retry after five minutes, with up to three starts per hour. If the limit is reached, the next boot tries again. Once Internet access is available you can also retry manually.

```sh
sudo systemctl reset-failed pdx-install-vpn.service
sudo systemctl start pdx-install-vpn.service
```

When ready, enable only the services you want to use. For ZeroTier run `sudo systemctl enable --now zerotier-one`, then join your own network. For Tailscale run `sudo systemctl enable --now tailscaled`, then `sudo tailscale up` to sign in. For WireGuard, configure your own tunnel in NetworkManager or with `wg-quick`. No keys, peers or network IDs are included.

## Settings

Swipe between pages. Scroll vertically in **Settings**. Both orientations use a single column in the same order. Returning from a submenu keeps your place. The dashboard defaults to English and provides language, orientation, sensor groups, brightness, dimming and screen timeout controls. Tap the Fedora, Linux and Dashboard row to open **System information**. It shows the OS release, CPU architecture, running kernel release and build, Python version and display language. The dashboard identifier is the first 12 hexadecimal characters of the running script's SHA-256 digest. Compare it with `sha256sum /usr/local/bin/pdx-dashboard` on the phone.

![System information with sample Fedora, Linux and dashboard details](../docs/images/system.png)

The Podman page reflects the local user's workloads.

## Accelerator activity

The Overview resource card shows CPU, memory, Hexagon status and the
percentage of the last sampling interval each subsystem spent awake.
NPU/CDSP uses the SM8350 CDSP sleep counter at 19.2 MHz and includes
non-neural DSP work. VPU uses Venus runtime power management counters.
An open video device can keep the VPU awake without processing frames.
Neither percentage measures compute saturation. A dash indicates missing
counters, a reset or the first sample after a gap.

The dashboard receives a read-only descriptor for the CDSP counter from
systemd. It does not need general access to debugfs.

## Notification LED

The dashboard follows the same current-boot user journal as the Log tab,
including while the display is off. The highest pending priority wins.

| Signal | Meaning |
| --- | --- |
| Battery color for two seconds | Assistant key battery check |
| Red double flash | Unread errors (journal priorities 0–3) |
| Amber single flash | Unread warnings (priority 4) |
| Green flash for 0.3 seconds every 15 seconds | The log monitor is running with no pending alerts |

Tap the red error count or open **Log** to acknowledge both errors and
warnings. This keeps the journal entries intact. The heartbeat indicates
log status only. The LED goes dark if the dashboard stops updating its
status for 45 seconds. To disable automatic indications, run
`sudo systemctl disable --now pdx-status-led.service`.

## Screen timeout

The dashboard and hardware key service both read `/etc/pdx-idle.conf` through systemd. The defaults are 300 seconds before blanking and 30 seconds of dimming. Set either value to zero to disable that behavior. A nonzero blanking timeout must be at least ten seconds. Dimming starts no earlier than halfway through the timeout. A saved dashboard preference overrides these defaults.

## Active connections

Overview and Network show only active connections. When a link drops, its
icon, addresses and traffic rates disappear. They return automatically when
the link comes back. Open **Network → Connect** to reconnect a disconnected
adapter managed by NetworkManager. This button appears only when there is
an adapter available to reconnect.

## Low battery shutdown

Fedora requests a normal power-off when the battery stays at 3% or less
for ten seconds with both USB and wireless power offline. Connecting power
during confirmation cancels the request. Missing readings do not count.
The service sets no wake timer. Power-on from the off state depends on
the phone firmware. This check runs only after Fedora starts.

## Battery charge limit

Open **Settings → Charge limit** on the touchscreen. The default is 80%. Choose 50–100% in five-point steps. Raising the target above 80% requires confirmation because prolonged high charge can shorten battery life. Cancel leaves the previous setting intact.

![Confirming an example increase from 80% to 85%](../docs/images/charge-limit.png)

The dashboard saves the system policy in `/var/lib/pdx-charge/limit`. The Fedora thermal service rechecks it every few seconds and falls back to 80% on missing or invalid input. The assistant-key LED scales to this target. At the limit, Fedora requests a charging pause. While paused, the thermal service renews the hold on valid samples until the battery drops five percentage points below the limit. The kernel lease expires after 30 minutes without renewal. The optional USB pause service uses a separate threshold on a verified 500 mA high-speed USB 2.0 SDP. It stops drawing USB power only above the target and restores input at or below it. With an 80% target, USB input pauses at 81% and returns at 80% while battery charging stays paused until 75%. Sampling and firmware response take time, so the displayed percentage can overshoot. Temperature and battery health checks still apply.

## Wired audio and microphones

The ALSA HiFi profile provides wired headphone output and two alternative
inputs. Choose `Mic` for the internal microphones or `Headset` for the
wired headset microphone. They share a capture path. The pinned kernel
uses MultiMedia1 for playback and MultiMedia2 for capture.

Inspect the available devices on the phone without recording audio.

```sh
alsaucm -c hw:XperiaPDX215 list _verbs
alsaucm -c hw:XperiaPDX215 set _verb HiFi list _devices
alsaucm -c hw:XperiaPDX215 set _verb HiFi get CapturePCM/Mic
```

The installer does not start a recorder.

## Internal speakers

The installer includes PipeWire, WirePlumber and a protected HiFi route.
The Android importer looks for four matching Sony CS35L41 protection
files. Only a verified pair of programs and left/right tunings can be
installed. No factory records are included in the repository or image.

On every boot, including the first one, `pdx-speaker-calibration.service`
checks the PDX215 board, internal UFS path, partition geometry, read-only
state and six factory records. It validates both channels before staging
the values through the write-only ALSA controls. The service never writes
to TA. It creates the empty `/run/pdx-speakers/ready` marker only after
both amplifiers accept the records. The kernel checks the active calibration
when playback starts. Never create the marker manually.

The verified layout is from an XQ-BC52. No handset serial number, drive
letter or partition UUID is assumed. A missing profile, unsupported TA
layout or invalid checksum leaves the speaker route unavailable.
Check the service as an administrator and run `wpctl` as the active
desktop or dashboard user.

```sh
systemctl status pdx-speaker-calibration.service
wpctl status
```

WirePlumber uses the UCM speaker route at 48 kHz in stereo. Software
mixing leaves the protected hardware level under separate control.
**On upgrade, begin at a low volume with the phone away from your ears.**
The kernel now selects Sony's regular stereo analog gain at playback
start. The nominal increase over earlier builds is 18 dB at the same
digital and software mixer levels.
An excursion warning indicates a logged event. Overtemperature,
abnormal mute or loss of DSP supervision still stops the pair.
The opt-in diagnostics stop on any recorded excursion.

With the power sensor group enabled, open **Sensors → Speakers**.
Tap − or + to change the protected stereo level by one step before or
during playback. The dashboard and side keys use the XQ-BC52 music speaker curve from
`/etc/audio/sku_lahaina/audio_policy_volumes.xml` on the vendor partition.
Zero mutes. Fedora samples the curve at 15 positions from −44 to 0 dB,
rounded to the nearest 2 dB. Older kernels capped at 20 keep their own scale.

Use `pdx-speaker-volume get`, `down` or `up` from the active console.
Use `pdx-speaker-volume raw` for the underlying ALSA setting. Reading a
nonstandard level displays the nearest nonzero step without changing it.

The side keys adjust volume while both amplifiers are active and brightness
otherwise. Start quietly. High levels are experimental and DSP limiting
has not been verified under load.

#### Checking Sony speaker profiles offline

If you already have the extracted XQ-BC52 vendor directory, check its
speaker profiles on the build host. The layout was verified with the
Customized EEA 61.2.A.0.472A release. Other releases may differ.

```sh
python3 -B fedora/tests/speaker_profiles.py /path/to/vendor
```

The directory must contain `firmware/{L,R}-cs35l41-dsp1-spk-{prot,cali}.{wmfw,bin}`
with all eight combinations present as regular files. Keep them outside
Git. The check reads the DSP program headers, both algorithm tables,
channel labels, memory offsets and selected coefficients. It checks
both channel payloads even when the file names look correct. It also
matches 20 named CSPL controls against the protection program's own
descriptors, including their word offsets, sizes and access flags.
This catches layout changes even if the initial values still match.
The check leaves the files untouched and requires no device or TA data.

The report uses the Sony nominal SD1 ranges, consistent with the
[CS35L41 reference definitions](https://github.com/LineageOS/android_kernel_samsung_sm8250/blob/9ac73d6d2540da4708564b26e6e8a800136523e4/include/linux/mfd/cs35l41/calibration.h#L49-L55).
For signed 16-bit electrical feedback, multiply VMON by 12300/32768
to get mV and IMON by 2100/32768 to get mA. These factors apply only
to the matching monitor streams. Microphone samples and DSP logger
words use other scales. The check cannot authenticate the files or
establish safe speaker power. It does not install firmware or enable playback.

#### Checking speaker gains without playback

On a provisioned XQ-BC52, select the speaker route, unplug the headphones
and wait for both amplifiers to suspend. Run this from the checkout on
the phone with read access to ALSA and the installed Cirrus firmware.

```sh
python3 -I -B fedora/tests/speaker_playback.py --gain-audit
```

The audit checks both installed protection profiles, the ALSA control
ranges, mute behavior in the scale definitions and the selected indices.
It opens no PCM, writes no controls and leaves the DSPs suspended.
Level 20 requests −46 dB during playback. Level 0 requests mute.

The [CS35L41 gain scale](https://lists.openwall.net/linux-kernel/2024/04/10/1177)
starts at +0.5 dB and advances by 1 dB per index. Both analog controls
use index 0 at idle. The reported −18 dB difference is expected at idle.
During protected stereo playback the kernel selects index 18 on each
channel, matching the +18.5 dB protection profile. It restores index 0
on shutdown. Leave the raw controls alone. This check cannot establish
coil temperature, DSP limiting or a higher safe output level.

#### Verifying the transfer on a provisioned phone

Use an idle XQ-BC52 with the speaker route selected, headphones unplugged,
both amplifiers suspended and both DSP preload switches off. This optional
test requires access to the ALSA controls and the CS35L41 regmap files
in debugfs. Use a trusted checkout on the phone.

```sh
sudo timeout -k 5 25 python3 -I -B fedora/tests/speaker_playback.py --verify-tuning
```

The test checks the installed program and tuning file hashes against the
tested Sony release. It locks both preload switches, temporarily enables
one at a time and reads back 1,470 words per side before DSP startup.
The HALO algorithm header places the YM base at word 14. The packed
coefficients start at YM word 116 and the unpacked tail at word 1584.
Once the DSP runs it can change that memory, even with no audio input.

The test opens no PCM, reads no factory partition and changes no gain.
It releases each preload and checks that both amplifiers suspend. After
an interrupted test, verify both preload switches are off before playback.
A match confirms the coefficient transfer. Current and voltage feedback,
coil temperature and limiting under load still need separate tests.

#### Comparing Android playback gains

If the same vendor tree also contains
`etc/acdbdata/Sony_sagami_Speaker_cal.acdb`, include the audio calibration
database in the offline check.

```sh
python3 -B fedora/tests/speaker_profiles.py --acdb /path/to/vendor
```

The report lists the audio front end modules for stereo device 15 and
the master gain values in database index order. The stock
`etc/audio/sku_lahaina/audio_io_policy.conf` maps Android output types
to the following application IDs on the tested release.

| Application ID | Output | Master gain at indices 0 through 15 |
|---|---|---|
| 69936 | Deep buffer, direct PCM 16, compressed offload 16 | 0 dB through index 3, then roughly 2 dB less per step to −24 dB |
| 69937 | Primary | 0 dB throughout |
| 69940 | Direct PCM 24, compressed offload 24 | Same curve as 69936 |

These are static parameters for a single Android DSP stage. The checker
interprets parameter 0x10bff as a linear Q13 gain. The database indices
do not map directly to Fedora volume levels. The table cannot establish
the active Android gain, amplifier output power or a new playback ceiling.
Keep the database local.

#### Selecting the speaker route

On a provisioned phone, close playback clients and disconnect headphones
before selecting the route. A UCM session should disable `Speaker`
before switching to `Headphones` because both use MultiMedia1.

```sh
alsaucm -c hw:XperiaPDX215 set _verb HiFi list _devices
alsaucm -c hw:XperiaPDX215 set _verb HiFi set _enadev Speaker
aplay -D plughw:XperiaPDX215,0 stereo.wav
```

Use a 48 kHz stereo WAV for testing. The kernel verifies both analog gain
fields and checks the calibration of both channels.

The side keys adjust the speakers while both calibrated amplifiers are
active. When they are idle the keys adjust screen brightness in steps
of 64, within the panel's normal 32–2047 range. The dashboard brightness
slider stays available during playback. Recovery keeps brightness keys.

Use the shared ALSA control to set a level before or during playback.
Zero mutes both speakers. Levels 1–43 span −84 to 0 dB in 2 dB steps.
The driver defaults to 20 (−46 dB). Older kernels may stop at 20.
**High levels are experimental.** Coil temperature and DSP limiting
remain unverified. Keep the phone away from your ears and start quietly.

On start, resume or unmute, both channels ramp to the lower of the
selected level and 20. They start 12 dB below that point, reach 6 dB
below after about 2.2 seconds and finish this stage one second later.
Any remaining increase and live increases use 1/8 dB steps at least
20 ms apart.
Decreases and mute apply on the next check without a ramp.
The requested value is separate from the raw digital volume readback,
which returns to mute on stop. The kernel manages both analog gain controls.
These commands show the setting, select level 17 and mute the pair.

```sh
amixer -c XperiaPDX215 cget 'name=Protected Speaker Playback Volume'
amixer -c XperiaPDX215 cset 'name=Protected Speaker Playback Volume' 17
amixer -c XperiaPDX215 cset 'name=Protected Speaker Playback Volume' 0
```

Set the control back to 20 for the fixed-level diagnostics below.

### Read-only speaker status

Run `pdx-speaker-status` to print one JSON snapshot. The command uses
ALSA control reads. It never starts playback or capture. When both chips
are suspended it skips the mixer entirely. The root filesystem includes
the [reader](speaker_status.py) at `/usr/local/bin/pdx-speaker-status`.

| State | Meaning |
|---|---|
| `unprovisioned` | No valid calibration readiness marker |
| `suspended` | Both amplifiers idle |
| `running` | Both DSP heartbeats advanced during the sample |
| `fault` | A calibration or protection check failed |
| `unavailable` | Incomplete, inaccessible, transitioning or stale snapshot |

Only `running` and `fault` include `channels.L` and `channels.R`.
Each includes `calibrated`, `events` and `raw`. The latter contains
uncalibrated firmware readings. Do not label them as watts or degrees.
The voltage monitor flag is available at `channels.L.raw.BDLOG_VMON_LOW_FLAG`
and the corresponding R path. It can stay set during silence and playback.
It is a diagnostic observation and does not trigger a fault by itself.
The command exits with status 1 for `fault` and `unavailable`. It can
also report `running` during digital silence.

On provisioned phones, open **Sensors** and scroll past the temperature
readings to see **Speakers**. The card follows **Power sensors** in
Settings. It shows each amplifier's calibration or fault state and the
raw peak excursion counter (`BDLOG_MAX_EXC`). The peak can persist in
silence. Idle or incomplete snapshots clear both numbers. The dashboard
checks the card in a background worker while it is visible and skips
ALSA reads when both amplifiers are suspended. It never uses the
microphones. The reader opens one read-only ALSA control handle per
active snapshot and checks both heartbeats before returning data.

### Separating DSP startup from speaker output

These optional checks need a provisioned phone with the internal speaker
route selected, no headphones connected and both amplifiers suspended.
Run them individually from the project root. Stop on any error and check
the kernel log. Each successful test verifies that both amplifiers return
to suspend. None uses the microphones or writes mixer settings.

```sh
timeout -k 2 22 python3 -B fedora/tests/speaker_playback.py --prepare
```

This opens the hardware playback PCM, configures 48 kHz stereo and
leaves it in ALSA's PREPARED state. It submits no frames. Both protection
DSPs run with digital mute. The first flag timestamps are relative to
the return of `snd_pcm_set_params`. The table gives paired read completion
times, raw voltage flags, temperature words and heartbeats.

To observe the transition to RUNNING, select a 500 or 2000 ms preparation
sampling window. After checking the muted route the test starts **speaker
output** with two seconds of all-zero input on the same PCM. The DSP can
still generate its own signals. The log includes the extra time spent
checking the route. RUNNING times start after the first buffer write.

```sh
timeout -k 2 22 python3 -B fedora/tests/speaker_playback.py --silence 500
timeout -k 2 22 python3 -B fedora/tests/speaker_playback.py --silence 2000
```

On one XQ-BC52 both low-voltage flags were already set in PREPARED.
The left temperature word rose during preparation and settled at
different values depending on the preparation interval. The right
word stayed constant. Neither flag timing nor temperature drift
establishes a physical temperature or a safe gain setting.

To compare the initial preparation with two more on the same PCM,
run the following test after both amplifiers have suspended. Each
cycle includes two seconds of preparation and then two seconds of
**speaker output** with zero input. The test checks digital mute
after each drop. It calls `snd_pcm_prepare` between cycles without
reopening the PCM. No microphones or mixer writes are involved.

```sh
timeout -k 2 40 python3 -B fedora/tests/speaker_playback.py --reprepare
```

With TEMPMON enabled on both chips, the left raw temperature word
rose in all three preparations and fell during zero-input playback.
The right word stayed constant. The change can recur within one
session. Compare measurements at the same point in the same cycle.

### Short silent startup comparison

With the same idle speaker route and volume at 20, run this opt-in check.

```sh
timeout -k 2 22 python3 -B fedora/tests/speaker_playback.py --prime
```

The test compares two seconds of muted DSP readings before and after a
single silent buffer on the same PCM. Q6ASM requires periods in multiples
of 480 frames. The test uses four 960-frame periods at 48 kHz (80 ms)
and rejects other geometries before writing. It verifies mute after drain
and suspension after close. The readings exclude the playback interval.
The two trials on a PDX215 showed no lasting change in either low-voltage
flag. Raw temperature words have no verified conversion to coil temperature.

### Monitored playback test

On a provisioned phone with the speaker route selected, wait for both
amplifiers to suspend. From the repository root on the phone, run
the [short test](tests/speaker_playback.py) first. It plays separate
1.5 kHz and 1 kHz tones at one eighth of full digital scale. No microphone,
mixer writes or recording files are involved.

```sh
timeout -k 2 34 python3 -B fedora/tests/speaker_playback.py --play 12
```

Only after a clean pass and a return to idle, the longer test is available.

```sh
timeout -k 2 142 python3 -B fedora/tests/speaker_playback.py --play 120
```

The test starts with silence and checks both live DSPs before sending
tones. It checks calibration, gain, heartbeat, protection events and
the shared interrupt every two seconds. Stop on any failure and inspect
the kernel log. The host tests in `make test` use simulated controls.

One XQ-BC52 completed 12 and 120 seconds with 7 and 61 paired checks
respectively, including the initial silent check. Both chips muted
and suspended after each run. The reported power stayed at zero even
as the excursion readings changed. Treat all reported ranges as raw
firmware data. These tests establish neither a power rating nor a safe
gain increase. Higher levels and longer sessions remain unverified.

### Comparing speaker responses

After a successful short test and return to idle, run this optional
20-second check at the same fixed level.

```sh
timeout -k 2 42 python3 -B fedora/tests/speaker_playback.py --compare
```

The test holds one stream open through five four-second phases. It sends
silence, left only, right only, stereo and finally silence. The table
uses the second reading in each phase to allow queued audio to drain.
Both DSPs must remain healthy. The left excursion peak must rise first
while the right peak stays at its baseline. The right peak must rise
when its tone starts. A failed comparison needs investigation and does
not identify the cause by itself.

On the test handset, both peak values persisted through the final
silence. They cannot indicate whether audio is currently playing.
Temperature readings were constant within each run and the power
field remained zero. Keep the mixer at the test setting of 20.
Use the separate microphone check below for relative acoustic levels.
Coil temperature remains unverified.

### Sampling the protection DSPs more often

After a clean comparison and a return to idle, the same test can take
additional paired readings about every 100 ms.

```sh
timeout -k 2 42 python3 -B fedora/tests/speaker_playback.py --trace
```

This mode uses the same fixed input levels and does not open a microphone.
It reads volatile controls, including the diagnostic fields and the
firmware logger state. It never enables the logger or resets counters.
The normal playback checks continue. An unreadable field, protection
event, stalled heartbeat or overdue trace aborts the test.

The summary gives elapsed time, sample gaps, raw ranges and nonzero
counts. Each trace reports the first and last voltage monitor flag on
each side and counts observed changes in both directions. The first
change in each direction shows the two sample times relative to the
first pair. The report never compares flags across separate traces.
A constant flag cannot distinguish a retained event from a continuing
condition. Do not clear the logger to test this.

For each phase the report also counts nonzero voltage monitor flags
per channel during the second half of the host feed. The test excludes
boundary reads and requires at least five pairs per window. Playback
buffering and sequential reads limit timing precision.

For each channel, the first quiet window defines a separate minimum and
maximum for each temperature and power word. The numbered rows show the
raw range for each window and how many samples fell outside that initial
range. Window 0 is the baseline and window 4 is the final silence.
A change of one count beyond either boundary is visible. A zero count of
departures can still hide changes below the DSP's resolution or between
reads. The Sony descriptors do not specify a conversion to watts or
degrees Celsius.

### Optional read-only DSP memory traces

Use these diagnostics only on the pinned protection firmware with the
speaker route idle, level 20 selected and debugfs register reads available.
Keep the phone away from your ears. Run the comparison first and check
that both amplifiers return to suspend before starting the sweep.

```sh
timeout -k 2 44 python3 -IB fedora/tests/speaker_playback.py --logger-trace
timeout -k 2 52 python3 -IB fedora/tests/speaker_playback.py --logger-sweep
```

The comparison follows the five playback phases of `--trace`. The sweep
uses the same fixed input peaks and microphone checks as `--headroom 20`.
It processes microphone samples in memory in a separate process.
To compare both frequencies on each speaker, wait for suspend after
a successful sweep, then repeat with the two stereo markers exchanged.

```sh
timeout -k 2 52 python3 -IB fedora/tests/speaker_playback.py --crossed-sweep
```

The standard sweep uses 1500 Hz on L and 1000 Hz on R. The crossed
sweep sends 1000 Hz to L and 1500 Hz to R. It changes the microphone
analysis frequencies to match and keeps the channel labels fixed.
Compare changes between input steps within each run. All three tests
require a completed paired DSP read within 100 ms. They leave the
mixer level and logger fields unchanged and use protection firmware.

Each XM row gives the channel, seconds since the first pair, two raw
words at absolute XM indices 0x4a and 0x4b, the voltage monitor flag
and the raw CSPL attenuation word. Attenuation is at CSPL-relative
offset 0x4a, a different address. The last two columns contain absolute
XM word 0x46 and the running peak BDLOG_MAX_EXC. A running peak can
stay high when the input falls. The test checks the second absolute
word against the installed channel tuning. Range rows give minimum,
median and maximum of the first word for each host feed window.
Sequential reads and audio buffering limit timing precision. These
observations do not establish a voltage threshold or a safe gain.

### Muted thermal diagnostics

With the same idle, firmware, volume and debugfs prerequisites, prepare
the speaker route without submitting PCM frames. Run one command at a
time and confirm both amplifiers suspend after each check.

```sh
timeout -k 2 14 python3 -IB fedora/tests/speaker_playback.py --thermal-prepare 2
timeout -k 2 32 python3 -IB fedora/tests/speaker_playback.py --thermal-map 20
```

Both modes accept 2 or 20 seconds. The first compares temperature
controls with DSP memory. The second also samples intermediate slots
around each read and compares S41 with squared estimates from S13 and
S14. S42 is reported relative to the selected calibration code. The
samples are sequential and the model uses raw DSP units. Agreement
does not establish coil temperature or limiter operation under load.

### Continuous four-second tones

After a successful comparison and return to idle, keep the phone away
from your ears and leave the mixer at 20 (−46 dB).

```sh
timeout -k 2 42 python3 -B fedora/tests/speaker_playback.py --hold
```

This runs the same five phases and DSP checks as `--trace`. Each active
phase now uses one continuous four-second tone with a 50 ms fade at
each end. The test plays L at 1500 Hz, R at 1000 Hz, then both together.
It keeps the S16 peak at 4096 and the sum of squared input samples below
that of the four one-second bursts in each original phase. This comparison
describes the digital input only. It cannot establish the speaker's
continuous power rating. The test leaves the mixer unchanged and does
not open the microphones.

On one XQ-BC52, both channels reported `BDLOG_VMON_LOW_FLAG=1` in all
204 pairs, even as the excursion peaks rose in order. The temperature
fields stayed constant and every power read returned zero. The flag
could retain an earlier condition. The measurements do not establish
coil temperature, electrical power or a safe gain increase.

A separate instrumented kernel on the same board captured simultaneous
voltage and current samples during protected playback. Both monitors
responded to the test tone on each channel while the voltage flag stayed
set and the power field read zero. Treat these two fields as raw DSP
diagnostics. A zero value alone cannot tell you whether the loudspeaker
is receiving a signal. The standard image has no SD1 capture endpoint.

The [paired DSP and voltage measurements](https://github.com/aapokaapo/linux-sony-pdx215/blob/main/docs/hardware.md#audio-integration)
also show what happens when the test tone amplitude is halved at
level 20. The median DSP tone dropped by about 6 dB on both channels
and VMON followed. The power word remained zero throughout. Keep the
gain limit unchanged until coil temperature and limiting under load
can be verified independently.

### Optional acoustic check

`--levels`, `--volume-steps` and `--headroom` use the microphones. Run in a quiet
room with the internal Mic route selected on MultiMedia2. `--levels` captures
six 1.2-second samples in memory on the device. It discards the first
200 ms of each capture to exclude codec startup and saves no recordings.
It checks both channels for clipping in every remaining second.

```sh
timeout -k 2 46 python3 -B fedora/tests/speaker_playback.py --levels
```

The test compares input peaks 2048 and 4096 on each speaker in turn,
with silence at both ends. Doubling a linear amplitude gives about
6.02 dB. The result is a relative microphone level. A low signal margin,
a missing increase or a failed protection check makes the test fail.
Room noise and device position can affect the result. This check cannot
determine sound pressure, electrical power or a safe gain setting.

### Checking the stereo volume steps

This optional test **changes the shared speaker volume**. Use the
provisioned speaker and internal microphone routes after `--levels`
passes. Start at level 20 with the phone away from your ears. Keep
the volume keys and other mixer clients idle during the check.

```sh
timeout -k 5 55 python3 -B fedora/tests/speaker_playback.py --volume-steps
```

The test holds the input peak at 2048 out of 32768 and requests levels
20, 17, 18, 19 and 20 between two quiet intervals. It checks both
digital volume readbacks and the protection DSPs. Seven short microphone
captures stay in memory. The first change drops 6 dB. Each rise adds 2 dB. A weak signal,
clipping, a missing increase or a deviation greater than 1.5 dB from the
expected change stops the test. This measures relative response only.

Each level uses one continuous four-second stereo signal with 50 ms
fades. A separate process analyzes the microphone samples. The test
rejects zero and all-ones temperature words and requires zero output
power in initial silence. A change in either temperature word or output
power on either channel stops playback. A separate timer checks the
100 ms read deadline and 350 ms maximum gap even when both the DSP
reader and audio writer are blocked. Scheduling can delay detection.
These diagnostic checks cannot establish watts, degrees Celsius or
thermal headroom on this firmware.

Only the audio feeder changes the shared volume. It briefly locks the
ALSA element, checks the old level and the guard, then writes and reads
back the new level. Another mixer may report busy during that transaction.
Use Ctrl+C to abort. A successful manual mute between transactions is
preserved. Cleanup restores level 20 only for an outstanding test level.
If restoration fails, cleanup requests mute and verifies it. Check the
reported mixer state before using the speakers again after any error or
forced termination.

### Measuring response near full-scale input

Run this check only after the short playback and microphone tests pass.
Keep the phone still in a quiet room with the same internal Mic route.
Use the current `Protected Speaker Playback Volume` setting as the argument.
The test accepts 17 (−52 dB) or 20 (−46 dB) and leaves the mixer unchanged.

```sh
timeout -k 2 57 python3 -B fedora/tests/speaker_playback.py --headroom 20
```

The test takes eight 1.2-second microphone samples in memory over a
32-second sequence. It saves no recordings. Between two silent phases,
the stereo tones use S16 peaks of 4096, 8192, 16384, 24576, 30720 and
4096. A weak signal or a stalled response stops the test before the next
increase. The final increase from 24576 to 30720 would give +1.94 dB
in a linear system. A smaller change indicates reduced response at the
measured frequencies. These readings cannot establish a safe gain limit
or identify which part of the audio path limits the signal.

### Inspecting faults

The [pinned kernel](../boot/kernel.commit) monitors both CS35L41 amplifiers.
An unreadable interrupt state or a hardware protection event can block
the affected codec until it is probed again. Inspect the shared interrupt
and kernel log with playback stopped.

```sh
grep -i cs35l41 /proc/interrupts
sudo journalctl -k -b --grep='cs35l41|Speaker protection|Stereo protection'
```

An idle interrupt counter alone cannot confirm that protection works.
Keep the original fault messages when reporting a problem. Leave the
speaker mixer and calibration controls untouched.

Check whether the amplifiers returned to runtime suspend after audio
clients closed. These reads do not wake the chips. Run the commands
on the phone after a few seconds of idle time.

```sh
for device in /sys/bus/i2c/drivers/cs35l41/*-004[01]; do
    test -r "$device/power/runtime_status" || continue
    printf '%s %s\n' "${device##*/}" "$(cat "$device/power/runtime_status")"
done
```

Both devices reported `suspended` on the XQ-BC52 development build.
If either device is missing, check the kernel log for probe errors.
See the [hardware test notes](https://github.com/aapokaapo/linux-sony-pdx215/blob/main/docs/hardware.md#audio-integration)
for the scope of the muted and acoustic tests.

## Recovery and memory

The phone command line requests a reboot ten seconds after a panic.
The systemd manager requests a 20-second runtime watchdog. On a
physical handset verify the hardware and the effective setting with
the following read-only checks.

```sh
ls -l /dev/watchdog*
cat /proc/sys/kernel/panic
systemctl show -p RuntimeWatchdogUSec
journalctl -b | grep -i watchdog
cat /proc/swaps /proc/pressure/memory
systemctl is-active systemd-oomd
```

On an XQ-BC52 development build, systemd activated the Gunyah watchdog
with a 20-second timeout. Reset on expiry remains untested. Keep the
APSS watchdog node disabled because reading its registers caused a fault
on retail firmware. A panic reboot delay cannot recover a complete hang.

Fedora configures zram with its distribution defaults. The kernel
disables zram writeback. The image includes cryptsetup for encrypted
data volumes. Installation leaves the root filesystem unencrypted.
The installer does not create network shares.

### Optional PipeWire endurance check

Use the active PipeWire user as the first argument from a trusted
checkout on a provisioned phone. Disconnect headphones and stop other
audio clients. Check that the protected level is 20 and software volume
is low. The test plays an original 16-second stereo passage. The second
command repeats it for one hour. Run it only after the short test passes.

```sh
sudo flock -n /run/pdx-speakers/ready python3 -B -m fedora.tests.speaker_music "$USER" 16
sudo flock -n /run/pdx-speakers/ready python3 -B -m fedora.tests.speaker_music "$USER" 3600
```

The test checks both DSPs once per second and stops on a logged
excursion, lost calibration, stalled heartbeat or unexpected power or
temperature words. Require a final PASS with both amplifiers suspended.
This checks playback stability at a quiet level. It cannot certify
the thermal limiter.

For a 16-second check with direct DSP readings, mount debugfs first if
needed and run the following command from the same checkout.

```sh
sudo flock -n /run/pdx-speakers/ready python3 -B -m fedora.tests.speaker_music "$USER" 16 --gain-trace
```

This locks the protected hardware level at its starting value of 20
and leaves PipeWire volume unchanged. One second of silence precedes
and follows the 16 seconds of music. A separate worker samples both
gain paths and the attenuation word every 100 ms. The original heartbeat
and battery checks still run once per second.

The test stops on a reduction, inconsistent readings, a read failure
or a missed sampling deadline. On completion, check the per-channel
median and maximum intervals. Each GAIN row includes the sample index,
side and elapsed seconds at read completion. The first index is zero.
Channel reads are sequential and can miss brief changes. A pass
establishes a baseline only. It does not show that the limiter will
engage under load.

## Audio and charging checks

The image enables BlueZ, the PipeWire sockets and WirePlumber. Before BlueZ
starts, the setup service waits up to ten seconds for the WCN6855 serial
device on this board. It checks the device tree identity independently of
the serial port number. On a development phone, BlueZ registered both A2DP
directions and hands-free profiles. Confirm actual playback and microphone
capture with a paired headset.

The image replaces Fedora's 90-alsa-restore.rules and skips both global
ALSA state services. UCM and the calibration service manage XperiaPDX215.
Restoring mixer state from an older driver can address missing controls,
and reading a suspended protection DSP can fail. External sound cards
use separate alsactl instances. For example, check `pdx-alsa@1.service`
for controlC1. Verify persistence with a USB sound card after a reboot.

The Sensors tab shows Qi input while the wireless power supply reports
online. It displays the reported voltage and current and their product,
independently of net battery power. Missing samples appear as unavailable.
Confirm energy transfer on a charging pad by comparing battery current
before and after placement below the charge limit. Reverse charging is
not enabled.

## Offline clock

After the first successful network time sync, the phone stores its UTC
reference and raw PMK8350 count locally in /var/lib/pdx-rtc/anchor.
The restore unit runs before the network clock services. It skips records
from another installation, counter rollback, samples older than 90 days
and adjustments that would move the system clock backwards. A reset
counter needs a fresh network sync. Never copy the anchor to another phone.

The matching kernel exposes device/volatile_offset under rtc0. Setting
Linux RTC time changes that in-memory offset only. The service skips
older drivers and leaves active alarms intact. Inspect the result with
`timedatectl`, `cat /sys/class/rtc/rtc0/date` and
`journalctl -b -u pdx-rtc@restore -u pdx-rtc@sync`.
