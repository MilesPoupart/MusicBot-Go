package handler

import (
	"context"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"syscall"
	"time"
)

func nasEnabled() bool { return os.Getenv("VLOG_NAS") == "1" }

func nasReceipt(ctx context.Context, path string, size int64) string {
	fallback := "⚠️ 文件超过 Telegram 发送限制，未能确认 NAS 保存成功。请检查共享目录后重试。\n" + filepath.Base(path)
	f, err := os.Open(path)
	if err != nil {
		return fallback
	}
	defer f.Close()
	if ctx == nil {
		ctx = context.Background()
	}
	d := net.Dialer{Timeout: 3 * time.Second}
	conn, err := d.DialContext(ctx, "unixpacket", "/tmp/vlog-nas.sock")
	if err != nil {
		return fallback
	}
	defer conn.Close()
	stop := context.AfterFunc(ctx, func() { conn.Close() })
	defer stop()
	conn.SetDeadline(time.Now().Add(100 * time.Second))
	c := conn.(*net.UnixConn)
	_, _, err = c.WriteMsgUnix([]byte(filepath.Base(path)), syscall.UnixRights(int(f.Fd())), nil)
	if err != nil {
		return fallback
	}
	buf := make([]byte, 1024)
	n, err := c.Read(buf)
	if err != nil || n < 2 || buf[0] != '+' {
		return fallback
	}
	name := string(buf[1:n])
	return fmt.Sprintf("✅ 已保存到 NAS，校验通过\n文件大小 %.2f MiB，超过 Telegram 发送限制\n\n文件名\n%s\n\n保存路径\nR:\\Vlog\\音乐素材\\Telegram\\%s", float64(size)/(1024*1024), name, name)
}
