//go:build !linux

package handler

import "context"

func nasEnabled() bool                                 { return false }
func nasReceipt(context.Context, string, int64) string { return "" }
