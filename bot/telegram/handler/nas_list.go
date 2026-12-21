package handler

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"os"
	"strconv"
	"strings"
	"time"
	"unicode/utf16"

	botpkg "github.com/liuran001/MusicBot-Go/bot"
	"github.com/mymmrac/telego"
)

func NASListEnabled() bool { return nasEnabled() }

const nasCacheNote = "本文件直接通过NAS缓存获取"

type nasListHandler struct {
	whitelist *Whitelist
	music     *MusicHandler
}
type nasReport struct {
	Summary string
	Count   int
	Items   []string
	Keys    []string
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
	ok = json.Unmarshal(raw, &report) == nil && report.Summary != "" && report.Count == len(report.Items)
	return
}

func nasPages(items []string) []string {
	var pages []string
	var page string
	width, count := 0, 0
	for _, item := range items {
		n := len(utf16.Encode([]rune(item))) + 2
		if count > 0 && (count >= 5 || width+n > 3500) {
			pages = append(pages, page)
			page, width, count = "", 0, 0
		}
		page += "\n\n" + item
		width += n
		count++
	}
	if count > 0 {
		pages = append(pages, page)
	}
	return pages
}

func (h nasListHandler) Handle(ctx context.Context, b *telego.Bot, u *telego.Update) {
	if u == nil || !h.whitelist.Enabled() {
		return
	}
	var id telego.ChatID
	var query string
	page, editID := 0, 0
	if cb := u.CallbackQuery; cb != nil {
		if cb.Message == nil {
			return
		}
		msg := cb.Message.Message()
		if msg == nil || msg.Chat.Type != "private" || msg.Chat.ID != cb.From.ID || !h.whitelist.IsAllowed(msg.Chat.ID, cb.From.ID) {
			return
		}
		_ = b.AnswerCallbackQuery(ctx, &telego.AnswerCallbackQueryParams{CallbackQueryID: cb.ID})
		if strings.HasPrefix(cb.Data, "nasget ") {
			args := strings.Fields(cb.Data)
			if len(args) != 3 || h.music == nil {
				return
			}
			req := *msg
			req.From = &cb.From
			req.Text = ""
			status := newStatusSession(ctx, b, h.music.RateLimiter, msg.Chat.ID, 0, nil)
			var song botpkg.SongInfo
			path, receipt := nasLookup(ctx, args[1], args[2], &song)
			if receipt != "" {
				status.Upsert(receipt)
				return
			}
			if path == "" {
				status.Upsert("NAS 文件不可用或校验失败，请刷新 /list 后重试。")
				return
			}
			status.Upsert(nasCacheNote + "\n正在发送 " + song.SongName)
			release := func() { _ = os.Remove(path) }
			if err := h.music.sendMusic(ctx, b, status.Message(), &req, &song, path, "", nil, release, song.Platform, song.TrackID); err != nil {
				release()
				status.Upsert("音频发送失败，请稍后重试。")
			}
			return
		}
		n, err := strconv.Atoi(strings.TrimPrefix(cb.Data, "naspage "))
		if err != nil || n < 0 {
			return
		}
		page, editID, id.ID = n, msg.MessageID, msg.Chat.ID
		lines := strings.SplitN(msg.Text, "\n", 3)
		if len(lines) > 1 && strings.HasPrefix(lines[1], "筛选 · ") {
			query = strings.TrimPrefix(lines[1], "筛选 · ")
		}
	} else {
		if u.Message == nil || u.Message.From == nil || u.Message.Chat.Type != "private" || !h.whitelist.IsAllowed(u.Message.Chat.ID, u.Message.From.ID) {
			return
		}
		id.ID = u.Message.Chat.ID
		args := strings.Fields(u.Message.Text)
		if len(args) == 0 {
			return
		}
		query = strings.Join(args[1:], " ")
	}
	reply := func(text string) { _, _ = b.SendMessage(ctx, &telego.SendMessageParams{ChatID: id, Text: text}) }
	if len([]rune(query)) > 120 {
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
	pages := nasPages(r.Items)
	page = min(page, len(pages)-1)
	text := "*NAS 音乐清单* · " + mdV2Replacer.Replace(r.Summary)
	var keys *telego.InlineKeyboardMarkup
	if len(pages) > 1 {
		text += fmt.Sprintf(" · %d/%d 页", page+1, len(pages))
		var row []telego.InlineKeyboardButton
		if page > 0 {
			row = append(row, telego.InlineKeyboardButton{Text: "‹ 上一页", CallbackData: fmt.Sprintf("naspage %d", page-1)})
		}
		if page+1 < len(pages) {
			row = append(row, telego.InlineKeyboardButton{Text: "下一页 ›", CallbackData: fmt.Sprintf("naspage %d", page+1)})
		}
		keys = &telego.InlineKeyboardMarkup{InlineKeyboard: [][]telego.InlineKeyboardButton{row}}
	}
	if query != "" {
		text += "\n筛选 · " + mdV2Replacer.Replace(strings.ReplaceAll(query, "\\", "\\\\"))
	}
	text += pages[page]
	start := 0
	for _, prior := range pages[:page] {
		start += strings.Count(prior, "\n\n")
	}
	var picks []telego.InlineKeyboardButton
	for i := start; i < min(start+strings.Count(pages[page], "\n\n"), len(r.Keys)); i++ {
		if r.Keys[i] != "" {
			picks = append(picks, telego.InlineKeyboardButton{Text: fmt.Sprintf("%02d", i+1), CallbackData: "nasget " + r.Keys[i]})
		}
	}
	if len(picks) > 0 {
		if keys == nil {
			keys = &telego.InlineKeyboardMarkup{}
		}
		keys.InlineKeyboard = append([][]telego.InlineKeyboardButton{picks}, keys.InlineKeyboard...)
		text += "\n\n点选编号获取歌曲"
	}
	preview := &telego.LinkPreviewOptions{IsDisabled: true}
	if editID != 0 {
		_, err := b.EditMessageText(ctx, &telego.EditMessageTextParams{ChatID: id, MessageID: editID, Text: text, ParseMode: telego.ModeMarkdownV2, ReplyMarkup: keys, LinkPreviewOptions: preview})
		if err != nil && !strings.Contains(err.Error(), "message is not modified") {
			reply("翻页失败，请重新发送 /list。")
		}
		return
	}
	params := &telego.SendMessageParams{ChatID: id, Text: text, ParseMode: telego.ModeMarkdownV2, LinkPreviewOptions: preview}
	if keys != nil {
		params.ReplyMarkup = keys
	}
	if _, err := b.SendMessage(ctx, params); err != nil {
		reply("清单消息发送失败，请稍后重试。")
	}
}
