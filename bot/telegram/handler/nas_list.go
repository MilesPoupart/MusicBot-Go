package handler

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"strings"
	"time"

	"github.com/mymmrac/telego"
	"github.com/mymmrac/telego/telegoutil"
)

func NASListEnabled() bool { return nasEnabled() }

type nasListHandler struct{ whitelist *Whitelist }
type nasReport struct {
	Summary, Markdown string
	Count             int
	Preview           []string
}

func loadNASReport(ctx context.Context, query string) (report nasReport, ok bool) {
	d := net.Dialer{Timeout: 2 * time.Second}
	c, err := d.DialContext(ctx, "unixpacket", "/tmp/vlog-nas.sock")
	if err != nil {
		return
	}
	defer c.Close()
	c.SetDeadline(time.Now().Add(35 * time.Second))
	request, _ := json.Marshal(map[string]string{"op": "list", "query": query})
	if _, err = c.Write(request); err != nil {
		return
	}
	var raw []byte
	block := make([]byte, 32768)
	for len(raw) < 16<<20 {
		n, e := c.Read(block)
		raw = append(raw, block[:n]...)
		if e == io.EOF {
			break
		}
		if e != nil || n == 0 {
			return
		}
	}
	ok = json.Unmarshal(raw, &report) == nil && report.Markdown != ""
	return
}

func (h nasListHandler) Handle(ctx context.Context, b *telego.Bot, u *telego.Update) {
	if u == nil || u.Message == nil || u.Message.From == nil || u.Message.Chat.Type != "private" || !h.whitelist.Enabled() || !h.whitelist.IsAllowed(u.Message.Chat.ID, u.Message.From.ID) {
		return
	}
	id := telego.ChatID{ID: u.Message.Chat.ID}
	reply := func(text string) { _, _ = b.SendMessage(ctx, &telego.SendMessageParams{ChatID: id, Text: text}) }
	args := strings.Fields(u.Message.Text)
	if len(args) == 0 {
		return
	}
	query := strings.Join(args[1:], " ")
	if len(query) > 1024 {
		reply("筛选词太长，请缩短后重试。")
		return
	}
	r, ok := loadNASReport(ctx, query)
	if !ok {
		reply("暂时无法读取 NAS，请检查共享挂载后重试。")
		return
	}
	if r.Count == 0 {
		if query != "" {
			reply("没有匹配的歌曲。发送 /list 查看全部。")
		} else {
			reply("NAS 音乐素材目录暂无歌曲。")
		}
		return
	}
	caption := "*NAS 音乐清单* · " + mdV2Replacer.Replace(r.Summary) + "\n"
	shown := 0
	for _, s := range r.Preview {
		line := "\n" + mdV2Replacer.Replace(s)
		if len([]rune(caption+line)) > 450 {
			break
		}
		caption += line
		shown++
	}
	if shown < r.Count {
		caption += fmt.Sprintf("\n另有 %d 首，详见附件", r.Count-shown)
	}
	doc := &telego.SendDocumentParams{ChatID: id, Document: telego.InputFile{File: telegoutil.NameReader(strings.NewReader(r.Markdown), "NAS音乐清单.md")}, Caption: caption, ParseMode: telego.ModeMarkdownV2}
	if _, err := b.SendDocument(ctx, doc); err != nil {
		reply("清单已生成，但附件发送失败，请稍后重试。")
	}
}
