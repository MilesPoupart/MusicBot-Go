package handler

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	botpkg "github.com/liuran001/MusicBot-Go/bot"
	"io"
	"net"
	"os"
	"path/filepath"
	"syscall"
	"time"
)

func nasEnabled() bool { return os.Getenv("VLOG_NAS") == "1" }

func nasReceipt(ctx context.Context, path string, size int64, s botpkg.SongInfo) string {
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
	payload := []byte(filepath.Base(path))
	if s.Platform == "qqmusic" {
		payload, _ = json.Marshal(map[string]any{"name": filepath.Base(path), "mid": s.TrackID, "quality": s.Quality,
			"title": s.SongName, "album": s.SongAlbum, "artist": s.SongArtists, "duration": s.Duration, "rate": s.SampleRate, "bits": s.BitDepth, "bitrate": s.BitRate})
	}
	_, _, err = c.WriteMsgUnix(payload, syscall.UnixRights(int(f.Fd())), nil)
	if err != nil {
		return fallback
	}
	buf := make([]byte, 1024)
	n, err := c.Read(buf)
	if err != nil || n < 2 || buf[0] != '+' {
		return fallback
	}
	name := string(buf[1:n])
	return nasMessage("已保存到 NAS", size, name)
}

func nasMessage(action string, size int64, name string) string {
	return fmt.Sprintf("✅ %s，校验通过\n文件大小 %.2f MiB，超过 Telegram 发送限制\n\n文件名\n%s\n\n保存路径\nR:\\Vlog\\音乐素材\\%s", action, float64(size)/(1024*1024), name, name)
}

func nasLookup(ctx context.Context, mid, quality string, s *botpkg.SongInfo) (string, string) {
	d := net.Dialer{Timeout: 2 * time.Second}
	conn, err := d.DialContext(ctx, "unixpacket", "/tmp/vlog-nas.sock")
	if err != nil {
		return "", ""
	}
	defer conn.Close()
	conn.SetDeadline(time.Now().Add(15 * time.Second))
	req, _ := json.Marshal(map[string]string{"op": "lookup", "mid": mid, "quality": quality})
	if _, err = conn.Write(req); err != nil {
		return "", ""
	}
	raw, oob := make([]byte, 32768), make([]byte, syscall.CmsgSpace(4))
	n, on, _, _, err := conn.(*net.UnixConn).ReadMsgUnix(raw, oob)
	if err != nil {
		return "", ""
	}
	var src *os.File
	if msgs, e := syscall.ParseSocketControlMessage(oob[:on]); e == nil && len(msgs) > 0 {
		if ids, e := syscall.ParseUnixRights(&msgs[0]); e == nil && len(ids) == 1 {
			src = os.NewFile(uintptr(ids[0]), "nas")
			defer src.Close()
		}
	}
	var m struct {
		Mid, Quality, File, Title, Artist, Album, Format, Sha256 string
		Size                                                     int64
		Duration, Rate, Bits, Bitrate                            int
	}
	if json.Unmarshal(raw[:n], &m) != nil || m.Mid != mid || m.Quality != quality || m.Size <= 0 {
		return "", ""
	}
	if m.Size > 50*1024*1024 {
		return "", nasMessage("NAS 已有此版本，无需重新下载", m.Size, m.File)
	}
	if src == nil {
		return "", ""
	}
	tmp, err := os.CreateTemp("", ".nas-*"+filepath.Ext(m.File))
	if err != nil {
		return "", ""
	}
	hash := sha256.New()
	count, err := io.Copy(io.MultiWriter(tmp, hash), io.LimitReader(src, m.Size+1))
	if tmp.Close() != nil || err != nil || count != m.Size || fmt.Sprintf("%x", hash.Sum(nil)) != m.Sha256 {
		os.Remove(tmp.Name())
		return "", ""
	}
	*s = botpkg.SongInfo{Platform: "qqmusic", TrackID: mid, Quality: quality, QualityVerified: true, AudioValidated: true,
		SongName: m.Title, SongArtists: m.Artist, SongAlbum: m.Album, FileExt: m.Format, MusicSize: int(m.Size),
		Duration: m.Duration, SampleRate: m.Rate, BitDepth: m.Bits, BitRate: m.Bitrate, TrackURL: "https://y.qq.com/n/ryqq/songDetail/" + mid}
	return tmp.Name(), ""
}
