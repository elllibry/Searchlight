package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"unsafe"
)

func main() {
	exe, err := os.Executable()
	if err != nil {
		panic(err)
	}
	root := filepath.Dir(exe)
	cmd := exec.Command(filepath.Join(root, "runtime", "python.exe"), "-X", "utf8", "-u", "desktop.py")
	cmd.Dir = root
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: 0x08000000}
	log, err := os.OpenFile(filepath.Join(root, "searchlight.log"), os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0600)
	if err == nil {
		defer log.Close()
		cmd.Stdout = log
		cmd.Stderr = log
		err = cmd.Run()
	}
	if err != nil {
		msg, _ := syscall.UTF16PtrFromString("Не удалось запустить Searchlight. Распакуйте весь архив в доступную для записи папку. Проверьте searchlight.log и Microsoft Visual C++ Redistributable x64.\n" + err.Error())
		syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(msg)), 0, 16)
	}
}
