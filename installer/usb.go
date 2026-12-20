// SPDX-License-Identifier: GPL-2.0-only
package main

import (
	"bufio"
	"bytes"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

const configfs = "/sys/kernel/config"
const gadget = configfs + "/usb_gadget/xperia"
const role = "/sys/class/usb_role/a600000.usb-role-switch/role"

func attr(path, value string) error {
	f, err := os.OpenFile(gadget+"/"+path, os.O_WRONLY, 0)
	if err != nil {
		return err
	}
	defer f.Close()
	_, err = io.WriteString(f, value)
	return err
}

func raw(f *os.File) error {
	var tty syscall.Termios
	set := func(req uintptr) error {
		_, _, err := syscall.Syscall(syscall.SYS_IOCTL, f.Fd(), req, uintptr(unsafe.Pointer(&tty)))
		if err != 0 {
			return err
		}
		return nil
	}
	if err := set(syscall.TCGETS); err != nil {
		return err
	}
	tty.Iflag, tty.Oflag, tty.Lflag = 0, 0, 0
	tty.Cflag = syscall.B115200 | syscall.CS8 | syscall.CLOCAL | syscall.CREAD
	tty.Cc[syscall.VMIN] = 1
	tty.Cc[syscall.VTIME] = 0
	return set(syscall.TCSETS)
}

func newGadget(serial string) (*os.File, error) {
	if err := syscall.Mount("configfs", configfs, "configfs", 0, ""); err != nil {
		return nil, err
	}
	for _, dir := range []string{"", "/strings/0x409", "/configs/c.1", "/functions/acm.usb0"} {
		if err := os.Mkdir(gadget+dir, 0755); err != nil {
			return nil, err
		}
	}
	for k, v := range map[string]string{
		"idVendor": "0x1d6b", "idProduct": "0x0104", "bDeviceClass": "0xef",
		"bDeviceSubClass": "2", "bDeviceProtocol": "1", "configs/c.1/MaxPower": "504",
		"strings/0x409/product": "Xperia Fedora installer", "strings/0x409/serialnumber": serial,
	} {
		if err := attr(k, v); err != nil {
			return nil, err
		}
	}
	if err := os.Symlink(gadget+"/functions/acm.usb0", gadget+"/configs/c.1/acm.usb0"); err != nil {
		return nil, err
	}
	f, err := os.OpenFile("/dev/ttyGS0", os.O_RDWR|syscall.O_NOCTTY|syscall.O_NONBLOCK, 0)
	if err != nil {
		return nil, err
	}
	if err = raw(f); err != nil {
		return nil, err
	}
	for i := 0; i < 600; i++ {
		dataRole := read("/sys/class/typec/port0/data_role")
		if read(role) == "device" && (dataRole == "device" || strings.Contains(dataRole, "[device]")) &&
			read("/sys/bus/auxiliary/devices/pmic_glink.ucsi.0/usb_data_ready") == "1" {
			if err = attr("UDC", "a600000.usb"); err == nil {
				for j := 0; j < 600; j++ {
					if read("/sys/class/udc/a600000.usb/state") == "configured" {
						return f, nil
					}
					time.Sleep(100 * time.Millisecond)
				}
				return nil, errors.New("USB did not enumerate")
			}
		}
		time.Sleep(500 * time.Millisecond)
	}
	return nil, errors.New("USB peripheral link not ready")
}

func unbind() error {
	if err := attr("UDC", "\n"); err != nil {
		return err
	}
	for _, dir := range []string{"/configs/c.1/acm.usb0", "/functions/acm.usb0", "/configs/c.1", "/strings/0x409", ""} {
		if err := os.Remove(gadget + dir); err != nil {
			return err
		}
	}
	return syscall.Unmount(configfs, 0)
}

func mac(key []byte, data string) string {
	h := hmac.New(sha256.New, key)
	io.WriteString(h, data)
	return hex.EncodeToString(h.Sum(nil))
}

// A workstation may probe new serial ports before the installer opens one.
// Ignore bounded, unrelated probe lines only before the protocol begins.
func challenge(r *bufio.Reader) ([]byte, error) {
	for n := 0; n < 8; n++ {
		line, err := r.ReadSlice('\n')
		if err != nil {
			return nil, err
		}
		if len(line) < 65 {
			continue
		}
		tail := line[len(line)-65:]
		if len(line) != 65 && line[len(line)-66] != '\r' {
			continue
		}
		if nonce, err := hex.DecodeString(string(tail[:64])); err == nil {
			return nonce, nil
		}
	}
	return nil, errors.New("invalid host challenge")
}

// A fresh challenge in each direction prevents replay. Only a host holding
// this build's local key can submit a network profile and start a transfer.
func receive(port io.ReadWriter, file *os.File, key, hash, uuid []byte, medium string) ([]byte, error) {
	r := bufio.NewReaderSize(port, 8192)
	client, err := challenge(r)
	if err != nil {
		return nil, err
	}
	nonce := make([]byte, 32)
	if _, err = rand.Read(nonce); err != nil {
		return nil, err
	}
	session := fmt.Sprintf("%x:%x:%s:%x", client, nonce, medium, hash)
	if _, err = fmt.Fprintf(port, "%x %s\n", nonce, mac(key, "phone:"+session)); err != nil {
		return nil, err
	}
	line, err := r.ReadSlice('\n')
	if err != nil {
		return nil, errors.New("missing install request")
	}
	signature, body, ok := bytes.Cut(line[:len(line)-1], []byte(" "))
	if !ok || !hmac.Equal(signature, []byte(mac(key, "install:"+session+":"+string(body)))) {
		return nil, errors.New("unauthorized install request")
	}
	profile := bytes.Clone(body)
	if _, err := network(profile); err != nil {
		return nil, err
	}
	if _, err = fmt.Fprintln(port, "READY"); err != nil {
		return nil, err
	}
	if err = stage(r, file, imageSize, hash, uuid); err != nil {
		return nil, err
	}
	return profile, nil
}

func transfer(vm bool, medium string, uuid, hash []byte, file *os.File) ([]byte, error) {
	key, err := os.ReadFile("/install-key")
	if err != nil || len(key) != 32 {
		return nil, errors.New("missing install key")
	}
	var port *os.File
	if vm {
		port, err = os.OpenFile("/dev/vport0p1", os.O_RDWR, 0)
	} else {
		port, err = newGadget(hex.EncodeToString(uuid))
	}
	if err != nil {
		return nil, err
	}
	fmt.Println("Connect workstation USB cable and run make install. Waiting up to 30 minutes.")
	timer := time.AfterFunc(30*time.Minute, func() { fmt.Println("Transfer timeout"); os.Exit(1) })
	defer timer.Stop()
	profile, err := receive(port, file, key, hash, uuid, medium)
	if err != nil {
		port.Close()
		return nil, err
	}
	if _, err = fmt.Fprintln(port, "VERIFIED"); err != nil {
		return nil, err
	}
	var ack [1]byte
	if _, err = io.ReadFull(port, ack[:]); err != nil || ack[0] != '!' {
		return nil, errors.New("host did not complete transfer")
	}
	if !vm {
		// Give the host time to drain its final acknowledgement.
		time.Sleep(500 * time.Millisecond)
	}
	port.Close()
	if !vm {
		if err = unbind(); err != nil {
			return nil, err
		}
		if medium == "usb" {
			fmt.Println("Unplug computer now. Connect only the intended USB drive.")
		}
	}
	return profile, nil
}
