// SPDX-License-Identifier: GPL-2.0-only
package main

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

func TestSelect(t *testing.T) {
	for _, c := range []struct{ medium, rows, want string }{
		{"ufs", "sdf84 sdf", "sdf84"}, {"ufs", "sda sda", ""}, {"ufs", "sda1 sda\nsdb1 sdb", ""},
		{"usb", "sda sda\nsda1 sda", "sda1"}, {"usb", "sda sda\nsdb sdb", ""},
		{"usb", "", ""}, {"usb", "sda sda\nsda1 sda\nsda2 sda", ""},
		{"microsd", "mmcblk1 mmcblk1", "mmcblk1"}, {"microsd", "mmcblk1p1 mmcblk1\nmmcblk1 mmcblk1", "mmcblk1p1"},
	} {
		got, _, err := choose(c.medium, c.rows)
		if got != c.want || (err == nil) != (got != "") {
			t.Errorf("%+v => %q %v", c, got, err)
		}
	}
}

func TestReceiveAndCommit(t *testing.T) {
	dir := t.TempDir()
	input := make([]byte, block)
	copy(input[1080:], []byte{83, 239})
	copy(input[1128:], "paired-test-uuid")
	complete := append(bytes.Clone(input), make([]byte, block)...)
	sum := sha256.Sum256(complete)
	wire := append(append([]byte{1}, input...), 0)
	file := func(name string) *os.File {
		f, e := os.Create(filepath.Join(dir, name))
		if e != nil {
			t.Fatal(e)
		}
		t.Cleanup(func() { f.Close() })
		return f
	}
	src, dst := file("image"), file("target")
	uuid := input[1128:1144]
	for _, bad := range [][]byte{{2}, wire[:400], wire[:len(wire)-1], {0, 0}} {
		if stage(bytes.NewReader(bad), src, 2*block, sum[:], uuid) == nil {
			t.Fatal("accepted invalid payload")
		}
	}
	if stage(bytes.NewReader(wire), src, 2*block, sum[:], []byte("wrong")) == nil {
		t.Fatal("accepted wrong pairing")
	}
	if err := stage(bytes.NewReader(wire), src, 2*block, sum[:], uuid); err != nil {
		t.Fatal(err)
	}
	if err := restore(src, dst, 2*block, make([]byte, 32)); err == nil {
		t.Fatal("accepted bad readback")
	}
	header := make([]byte, block)
	if _, err := dst.ReadAt(header, 0); err != nil || !bytes.Equal(header, make([]byte, block)) {
		t.Fatal("published incomplete root")
	}
	if err := restore(src, dst, 2*block, sum[:]); err != nil {
		t.Fatal(err)
	}
	got, err := os.ReadFile(dst.Name())
	if err != nil || !bytes.Equal(complete, got) {
		t.Fatal("bad result")
	}
}

func TestProfiles(t *testing.T) {
	for _, body := range []string{`{"mode":"wifi","ssid":"test","password":"bad"}`, `{"mode":"mobile","apn":"x\n[connection]"}`, `{"mode":"other"}`} {
		if _, err := network([]byte(body)); err == nil {
			t.Fatal("unexpected network options")
		}
	}
	if len(configFiles(settings{Mode: "auto"}, "")) != 0 {
		t.Fatal("unexpected automatic profile")
	}
	for _, p := range []settings{{Mode: "wifi", SSID: "Wi-Fi ä;test", Password: " example\\word "}, {Mode: "mobile", APN: "internet"}} {
		files := configFiles(p, "02:00:00:00:00:01")
		profile := files["system-connections/xperia-"+p.Mode+".nmconnection"]
		if !strings.Contains(profile, "route-metric=50") {
			t.Fatal("missing route preference")
		}
		if _, err := exec.LookPath("nmcli"); err == nil {
			cmd := exec.Command("nmcli", "--offline", "connection", "modify", "connection.id", "test")
			cmd.Stdin = strings.NewReader(profile)
			out, err := cmd.CombinedOutput()
			if err != nil || !bytes.Contains(out, []byte("route-metric=50")) {
				t.Fatalf("%v %s", err, out)
			}
			if p.Mode == "mobile" && !bytes.Contains(out, []byte("home-only=true")) {
				t.Fatal("missing roaming guard")
			}
			if p.Mode == "wifi" && (!bytes.Contains(out, []byte("cloned-mac-address")) || !bytes.Contains(out, []byte("psk="))) {
				t.Fatal("Wi-Fi profile lost credentials or address")
			}
		}
	}
}

func TestSerialProbe(t *testing.T) {
	nonce := strings.Repeat("42", 32)
	for _, prefix := range []string{"", "AT\r", "AT\r\nATZ\r"} {
		got, err := challenge(bufio.NewReader(strings.NewReader(prefix + nonce + "\n")))
		if err != nil || !bytes.Equal(got, bytes.Repeat([]byte{0x42}, 32)) {
			t.Fatal("lost challenge after modem probe")
		}
	}
	if _, err := challenge(bufio.NewReader(strings.NewReader(strings.Repeat("AT\n", 8) + nonce + "\n"))); err == nil {
		t.Fatal("ignored too many probes")
	}
}

func TestMobileWithLocalWifi(t *testing.T) {
	opts, err := network([]byte(`{"mode":"mobile","apn":"example","ssid":"guest","password":"testing only"}`))
	if err != nil {
		t.Fatal(err)
	}
	files := configFiles(opts, "02:00:00:00:00:01")
	if !strings.Contains(files["system-connections/xperia-mobile.nmconnection"], "route-metric=50") ||
		!strings.Contains(files["system-connections/xperia-wifi.nmconnection"], "route-metric=650") {
		t.Fatal("local Wi-Fi must keep a lower preference than selected mobile data")
	}
	if _, err := network([]byte(`{"mode":"mobile","apn":"example","ssid":"guest"}`)); err == nil {
		t.Fatal("accepted incomplete fallback profile")
	}
}

func TestVPNRequest(t *testing.T) {
	for _, raw := range []string{`["unknown"]`, `["tailscale","tailscale"]`, `["wireguard\nzerotier"]`, `["--repo"]`, `"all"`} {
		if _, err := network([]byte(`{"mode":"auto","vpns":` + raw + `}`)); err == nil {
			t.Fatalf("accepted %s", raw)
		}
	}
	dir := t.TempDir()
	path := filepath.Join(dir, "pdx-vpn-install")
	if err := saveSettings(dir, settings{Mode: "auto"}, ""); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(path); !os.IsNotExist(err) {
		t.Fatal("unexpected install request")
	}
	p, err := network([]byte(`{"mode":"auto","vpns":["wireguard","zerotier"]}`))
	if err != nil {
		t.Fatal(err)
	}
	if err := saveSettings(dir, p, ""); err != nil {
		t.Fatal(err)
	}
	if data, err := os.ReadFile(path); err != nil || string(data) != "wireguard\nzerotier\n" {
		t.Fatal("wrong request")
	}
	if err := saveSettings(dir, p, ""); err == nil {
		t.Fatal("overwriting request")
	}
}
