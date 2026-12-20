# OpenWrt 私人音乐归档

在 Linux 上设置 `VLOG_NAS=1` 后，私聊中超过 50 MiB 的本地歌曲会直接交给 NAS 归档服务。机器人等待校验结果，再编辑原进度消息，显示文件名和完整 R 盘路径。小文件沿用 Telegram 上传流程，并由缓存监听器归档。未设置开关时沿用上游上传流程。

## 部署

1. 使用 OpenWrt 的 CIFS 挂载插件将对应 Windows R 盘的共享读写挂载到 `/mnt/vlog-home1`。在路由器的 `/opt/musicbot-go/nas-share.txt` 中只写一行共享源，如 `//nas.example/Home1`，须与挂载表一致。账号信息留在挂载插件里。
2. 在仓库根目录使用 Go 1.26.7 或更高版本为 x86_64 路由器编译。执行 `CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -ldflags="-s -w" -o deploy/openwrt/bot-nas .`。
3. 将本目录的 `compose.yaml`、`bot-nas`、`archive.py` 和 `test_archive.py` 放入路由器的 `/opt/musicbot-go`，给二进制文件执行权限。准备私有的 `data/config.ini`，启用单用户白名单，设置缓存目录为 `./cache`，保持 data 目录及配置文件归 UID 19071 所有。不要提交运行时数据。
4. 将 `vlog-archive.init` 安装为可执行的 `/etc/init.d/vlog-archive`。路由器需要 Docker Compose、Python 3.11+、ctypes、inotify 和 Unix 套接字支持。进入 `/opt/musicbot-go`，运行 `docker compose up -d`，再运行 `/etc/init.d/vlog-archive enable` 和 `/etc/init.d/vlog-archive restart`。
5. 执行 `python3 -B test_archive.py` 和 `docker exec vlog-musicbot test -S /tmp/vlog-nas.sock`。用一首超过 50 MiB 的歌曲测试，检查消息中的文件与共享目录是否一致。

## 运行说明

机器人通过容器内的 Unix 套接字传递已打开的音频文件。宿主服务检查共享挂载，写入临时文件并回读 SHA-256，确认一致后改名并返回实际文件名。相同文件会复用已校验副本。目标目录为 `R:\Vlog\音乐素材\Telegram`。更改盘符或目录时需同步调整 Go 提示和 Python 目录配置。

机器人等待回执最多 100 秒。若 NAS 离线，后台仍可能重试。队列和缓存均在内存中，长时间断线、队列满或重启可能丢失未完成的副本。出现未确认提示时先查看目录。可通过 `/etc/init.d/vlog-archive status` 及 `logread` 排查。禁用大文件提示可移除 Compose 中的 `VLOG_NAS` 后重建容器。
