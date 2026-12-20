// SPDX-License-Identifier: GPL-2.0-only
package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

const block = 1 << 20
const imageSize = 7 << 30

type target struct {
	name, parent, dev, sequence, partuuid string
	start, sectors                        int64
}

func read(path string) string {
	b, err := os.ReadFile(path)
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(b))
}

// The same C code checks transport and UFS GPT geometry on install and boot.
// Never guess between multiple devices or select one partition out of many.
func choose(medium string, rows string) (string, string, error) {
	var parent, partition string
	disks := 0
	for _, line := range strings.Split(strings.TrimSpace(rows), "\n") {
		f := strings.Fields(line)
		if len(f) != 2 || (parent != "" && parent != f[1]) {
			return "", "", errors.New("missing or ambiguous destination")
		}
		parent = f[1]
		if f[0] == parent {
			disks++
		} else {
			if partition != "" {
				return "", "", errors.New("multiple partitions on destination")
			}
			partition = f[0]
		}
	}
	if medium == "ufs" {
		if partition == "" || disks != 0 {
			return "", "", errors.New("expected UFS userdata")
		}
	} else if disks != 1 {
		return "", "", errors.New("expected one removable disk")
	}
	if partition == "" {
		partition = parent
	}
	return partition, parent, nil
}

func inspect(medium string) (target, error) {
	var t target
	rows, err := exec.Command("/init", "--candidates").Output()
	if err != nil {
		return t, err
	}
	name, parent, err := choose(medium, string(rows))
	if err != nil {
		return t, err
	}
	dir := "/sys/class/block/" + name + "/"
	t = target{name: name, parent: parent, dev: read(dir + "dev"), sequence: read("/sys/class/block/" + parent + "/diskseq")}
	t.sectors, err = strconv.ParseInt(read(dir+"size"), 10, 64)
	if err != nil || t.sectors < imageSize/512 || t.sequence == "" || t.dev == "" || read(dir+"ro") != "0" {
		return t, errors.New("destination too small, unidentified or read-only")
	}
	if name != parent {
		t.start, err = strconv.ParseInt(read(dir+"start"), 10, 64)
		if err != nil || t.start <= 0 {
			return t, errors.New("invalid partition offset")
		}
	}
	for _, line := range strings.Split(read(dir+"uevent"), "\n") {
		if strings.HasPrefix(line, "PARTUUID=") {
			t.partuuid = strings.TrimPrefix(line, "PARTUUID=")
		}
	}
	if medium == "ufs" && t.partuuid == "" {
		return t, errors.New("missing userdata PARTUUID")
	}
	return t, nil
}

func (t target) String() string {
	return fmt.Sprintf("/dev/%s (%s) start=%d size=%d MiB PARTUUID=%s", t.name, t.parent, t.start, t.sectors/2048, t.partuuid)
}

// Keep the entire transfer in tmpfs. Omitted blocks represent zeros.
// Reject truncation, oversized data, a different image or a stale boot pair.
func stage(in io.Reader, dst *os.File, size int64, hash, uuid []byte) error {
	h := sha256.New()
	buf := make([]byte, block)
	zero := make([]byte, block)
	var flag [1]byte
	for pos := int64(0); pos < size; pos += block {
		if _, err := io.ReadFull(in, flag[:]); err != nil {
			return err
		}
		switch flag[0] {
		case 0:
			h.Write(zero)
		case 1:
			if _, err := io.ReadFull(in, buf); err != nil {
				return err
			}
			h.Write(buf)
			if _, err := dst.WriteAt(buf, pos); err != nil {
				return err
			}
		default:
			return errors.New("bad block encoding")
		}
	}
	if !bytes.Equal(h.Sum(nil), hash) {
		return errors.New("image SHA256 mismatch")
	}
	if err := dst.Truncate(size); err != nil {
		return err
	}
	if _, err := dst.ReadAt(buf, 0); err != nil {
		return err
	}
	if !bytes.Equal(buf[1080:1082], []byte{0x53, 0xef}) || !bytes.Equal(buf[1128:1144], uuid) {
		return errors.New("wrong ext4 UUID")
	}
	return nil
}

// Ask Linux to discard clean cached pages before each readback. The target
// runs on ARM64. Unit tests on regular files also exercise this path.
func flush(dst *os.File) error {
	if err := dst.Sync(); err != nil {
		return err
	}
	const dontNeed = 4 // POSIX_FADV_DONTNEED
	_, _, errno := syscall.Syscall6(syscall.SYS_FADVISE64, dst.Fd(), 0, 0, dontNeed, 0, 0)
	if errno != 0 {
		return errno
	}
	return nil
}

// Commit the superblock last. An interrupted write must never expose the new
// UUID beside an unverified root. Check the complete readback before publishing.
func restore(src, dst *os.File, size int64, hash []byte) error {
	head := make([]byte, block)
	if _, err := src.ReadAt(head, 0); err != nil {
		return err
	}
	if _, err := dst.WriteAt(make([]byte, block), 0); err != nil {
		return err
	}
	if err := dst.Sync(); err != nil {
		return err
	}
	buf := make([]byte, block)
	for offset := int64(block); offset < size; offset += block {
		if _, err := src.ReadAt(buf, offset); err != nil {
			return err
		}
		if _, err := dst.WriteAt(buf, offset); err != nil {
			return err
		}
		if offset%(1<<30) == 0 {
			fmt.Printf("Written %d GiB\n", offset>>30)
		}
	}
	if err := flush(dst); err != nil {
		return err
	}
	fmt.Println("Verifying Fedora")
	h := sha256.New()
	h.Write(head)
	if _, err := io.CopyN(h, io.NewSectionReader(dst, block, size-block), size-block); err != nil {
		return err
	}
	if !bytes.Equal(h.Sum(nil), hash) {
		return errors.New("destination verification failed")
	}
	if _, err := dst.WriteAt(head, 0); err != nil {
		return err
	}
	if err := flush(dst); err != nil {
		return err
	}
	if _, err := dst.ReadAt(buf, 0); err != nil {
		return err
	}
	if !bytes.Equal(buf, head) {
		return errors.New("header verification failed")
	}
	return nil
}

func install(medium string, src *os.File, hash []byte, vm bool) error {
	var t target
	var err error
	for n := 0; n < 90; n++ {
		t, err = inspect(medium)
		if err == nil {
			break
		}
		if n == 0 {
			fmt.Println("Waiting for", medium, err)
		}
		time.Sleep(time.Second)
	}
	if err != nil {
		return err
	}
	fmt.Printf("\nERASE %s %s\n", medium, t)
	if medium == "ufs" {
		fmt.Println("Android user data will be lost.")
	}
	if !vm {
		fmt.Println("Press and release Volume Up to confirm within 60 seconds. Otherwise wait to cancel.")
		if err := exec.Command("/init", "--confirm").Run(); err != nil {
			return errors.New("not confirmed")
		}
	}
	again, err := inspect(medium)
	if err != nil || again != t {
		return errors.New("destination changed")
	}
	if err := exec.Command("/init", "--guard", t.name, t.parent).Run(); err != nil {
		return errors.New("cannot protect other partitions")
	}
	path := filepath.Join("/dev", t.name)
	disk, err := os.OpenFile(path, os.O_RDWR|syscall.O_EXCL|syscall.O_NOFOLLOW, 0)
	if err != nil {
		return err
	}
	defer disk.Close()
	st, err := disk.Stat()
	if err != nil || st.Mode()&(os.ModeDevice|os.ModeCharDevice) != os.ModeDevice {
		return errors.New("expected block device")
	}
	var seq [8]byte
	// BLKGETDISKSEQ pins the open descriptor to the same kernel disk instance.
	if _, _, e := syscall.Syscall(syscall.SYS_IOCTL, disk.Fd(), 0x80081280, uintptr(unsafe.Pointer(&seq[0]))); e != 0 {
		return e
	}
	if strconv.FormatUint(binary.LittleEndian.Uint64(seq[:]), 10) != t.sequence {
		return errors.New("disk replaced")
	}
	again, err = inspect(medium)
	if err != nil || again != t {
		return errors.New("destination no longer matches")
	}
	return restore(src, disk, imageSize, hash)
}
