// SPDX-License-Identifier: GPL-2.0-only
package main

import (
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"syscall"
)

type settings struct {
	Mode, SSID, Password, APN string
	VPNs                      []string
}

func network(body []byte) (settings, error) {
	var p settings
	invalid := errors.New("invalid network options")
	if json.Unmarshal(body, &p) != nil {
		return p, invalid
	}
	seen := make(map[string]bool)
	for _, app := range p.VPNs {
		if seen[app] || (app != "zerotier" && app != "wireguard" && app != "tailscale") {
			return p, invalid
		}
		seen[app] = true
	}
	if p.Mode == "wifi" || (p.Mode == "mobile" && (p.SSID != "" || p.Password != "")) {
		if len(p.SSID) < 1 || len(p.SSID) > 32 || !regexp.MustCompile(`^[ -~]{8,63}$`).MatchString(p.Password) {
			return p, invalid
		}
	}
	switch p.Mode {
	case "mobile":
		if !regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9.-]{0,99}$`).MatchString(p.APN) {
			return p, invalid
		}
	case "auto", "ethernet", "wifi":
	default:
		return p, invalid
	}
	return p, nil
}

func configFiles(p settings, mac string) map[string]string {
	files := map[string]string{}
	if p.Mode == "auto" {
		return files
	}
	kind := map[string]string{"wifi": "wifi", "ethernet": "ethernet", "mobile": "gsm"}[p.Mode]
	files["conf.d/10-xperia-priority.conf"] = fmt.Sprintf("[connection-xperia-primary]\nmatch-device=type:%s\nipv4.route-metric=50\nipv6.route-metric=50\n", kind)
	if p.Mode == "mobile" {
		files["system-connections/xperia-mobile.nmconnection"] = fmt.Sprintf(`[connection]
id=xperia-mobile
type=gsm
autoconnect=true
[gsm]
home-only=true
auto-config=false
apn=%s
[ipv4]
method=auto
route-metric=50
[ipv6]
method=disabled
`, p.APN)
	}
	if p.Mode == "wifi" || (p.Mode == "mobile" && p.SSID != "") {
		metric := 50
		if p.Mode == "mobile" {
			metric = 650
		}
		profile := "[connection]\nid=xperia-wifi\ntype=wifi\nautoconnect=true\n"
		// Byte list form preserves leading spaces, punctuation and non-ASCII SSIDs.
		profile += "[wifi]\nmode=infrastructure\nssid="
		for _, b := range []byte(p.SSID) {
			profile += fmt.Sprintf("%d;", b)
		}
		pass := strings.NewReplacer("\\", "\\\\", " ", "\\s").Replace(p.Password)
		profile += "\ncloned-mac-address=" + mac + "\n[wifi-security]\nkey-mgmt=wpa-psk\npsk=" + pass + "\n"
		files["conf.d/10-xperia-scan.conf"] = "[device-xperia-scan]\nmatch-device=type:wifi\nwifi.scan-generate-mac-address-mask=FE:FF:FF:FF:FF:FF " + mac + "\n"
		profile += fmt.Sprintf("[ipv4]\nmethod=auto\nroute-metric=%d\n[ipv6]\nmethod=auto\nroute-metric=%d\n", metric, metric)
		files["system-connections/xperia-wifi.nmconnection"] = profile
	}
	return files
}

func configure() error {
	data, err := os.ReadFile("/network-request")
	if err != nil {
		return err
	}
	p, err := network(data)
	if err != nil {
		return err
	}
	mac := make([]byte, 6)
	if _, err = rand.Read(mac); err != nil {
		return err
	}
	mac[0] = (mac[0] | 2) & 0xfe
	err = saveSettings("/newroot/etc", p, fmt.Sprintf("%02X:%02X:%02X:%02X:%02X:%02X", mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]))
	if err != nil {
		return err
	}
	return os.Remove("/network-request")
}

func saveSettings(etc string, p settings, mac string) error {
	files := make(map[string]string)
	for name, text := range configFiles(p, mac) {
		files[filepath.Join("NetworkManager", name)] = text
	}
	if len(p.VPNs) > 0 {
		files["pdx-vpn-install"] = strings.Join(p.VPNs, "\n") + "\n"
	}
	for name, text := range files {
		path := filepath.Join(etc, name)
		f, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
		if err != nil {
			return err
		}
		if _, err = f.WriteString(text); err != nil {
			return err
		}
		if err = f.Sync(); err != nil {
			return err
		}
		if err = f.Close(); err != nil {
			return err
		}
	}
	return nil
}

func run() error {
	if len(os.Args) == 2 && os.Args[1] == "configure" {
		return configure()
	}
	medium := read("/root-target")
	if medium != "ufs" && medium != "microsd" && medium != "usb" {
		return errors.New("unknown target")
	}
	hash, err := hex.DecodeString(read("/root-sha256"))
	if err != nil || len(hash) != 32 {
		return errors.New("invalid image digest")
	}
	uuid, err := os.ReadFile("/root-id")
	if err != nil || len(uuid) != 16 {
		return errors.New("missing UUID")
	}
	vm := read("/sys/firmware/devicetree/base/compatible") == "linux,dummy-virt\x00"
	if err = syscall.Mount("tmpfs", "/stage", "tmpfs", syscall.MS_NOSUID|syscall.MS_NODEV|syscall.MS_NOEXEC, "size=4G,mode=0700"); err != nil {
		return err
	}
	defer syscall.Unmount("/stage", 0)
	f, err := os.OpenFile("/stage/image", os.O_CREATE|os.O_EXCL|os.O_RDWR, 0600)
	if err != nil {
		return err
	}
	defer f.Close()
	profile, err := transfer(vm, medium, uuid, hash, f)
	if err != nil {
		return err
	}
	if err = os.WriteFile("/network-request", profile, 0600); err != nil {
		return err
	}
	return install(medium, f, hash, vm)
}

func main() {
	if err := run(); err != nil {
		fmt.Println("Installer stopped:", err)
		os.Exit(1)
	}
}
