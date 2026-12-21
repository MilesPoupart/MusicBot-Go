//go:build !linux

package handler

import "context"
import botpkg "github.com/liuran001/MusicBot-Go/bot"

func nasEnabled() bool                                                             { return false }
func nasReceipt(context.Context, string, int64, botpkg.SongInfo) string            { return "" }
func nasLookup(context.Context, string, string, *botpkg.SongInfo) (string, string) { return "", "" }
