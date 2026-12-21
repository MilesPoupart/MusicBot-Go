# OpenWrt 私人音乐归档

在 Linux 上设置 `VLOG_NAS=1` 后，私聊点播 QQ 音乐歌曲会先查共享目录。已校验的歌曲可直接从 NAS 获取。超过 50 MiB 时显示文件名和完整 R 盘路径，小文件继续发送到聊天。未设置开关时沿用上游上传流程。

在已启用白名单的私聊中发送 `/list`，机器人会用 MarkdownV2 在聊天中展示歌曲。发送 `/list 歌手名` 可筛选。列表按歌手曲目数排序，每页最多 5 首，点击翻页按钮可在原消息中浏览。点选编号可获取对应歌曲的 NAS 副本，未匹配索引的文件仅供查看。列表、搜索和链接点歌命中 NAS 后，音频说明或大文件路径消息会显示「本文件直接通过NAS缓存获取」。点击歌名可打开 QQ 音乐，每首还会显示歌手、专辑、时长、音质和大小。列表只核对文件存在性和大小，实际取用时校验 SHA-256。未建立索引的音频会标为未匹配。

## 部署

1. 使用 OpenWrt 的 CIFS 挂载插件将对应 Windows R 盘的共享读写挂载到 `/mnt/vlog-home1`。在路由器的 `/opt/musicbot-go/nas-share.txt` 中只写一行共享源，如 `//nas.example/Home1`，须与挂载表一致。账号信息留在挂载插件里。
2. 在仓库根目录使用 Go 1.26.7 或更高版本为 x86_64 路由器编译。执行 `CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -ldflags="-s -w" -o deploy/openwrt/bot-nas .`。
3. 将本目录的 `compose.yaml`、`bot-nas`、`archive.py`、`nas_index.py` 和 `test_archive.py` 放入路由器的 `/opt/musicbot-go`，给二进制文件执行权限。准备私有的 `data/config.ini`，启用单用户白名单，设置缓存目录为 `./cache`，保持 data 目录及配置文件归 UID 19071 所有。不要提交运行时数据。
4. 将 `vlog-archive.init` 安装为可执行的 `/etc/init.d/vlog-archive`。路由器需要 Docker Compose、Python 3.11+、ctypes、inotify 和 Unix 套接字支持。进入 `/opt/musicbot-go`，运行 `docker compose up -d`，再运行 `/etc/init.d/vlog-archive enable` 和 `/etc/init.d/vlog-archive restart`。
5. 执行 `python3 -B test_archive.py` 和 `docker exec vlog-musicbot test -S /tmp/vlog-nas.sock`。用一首超过 50 MiB 的歌曲测试，检查消息中的文件与共享目录是否一致。

## 运行说明

机器人通过容器内的 Unix 套接字传递已打开的音频文件。宿主服务检查共享挂载，写入临时文件并回读 SHA-256，确认一致后改名并返回实际文件名。目标目录为 `R:\Vlog\音乐素材`。更改盘符或目录时需同步调整 Go 提示和 Python 目录配置。

电脑和路由器共用 `nas_index.py` 的 `save` 和 `lookup`。每首歌的元信息保存在 `索引/qqmusic-<MID>-<音质>.json`，不同 MID 或音质不会合并。新归档会刷新 `音乐素材清单.csv`。Excel 锁定文件时 CSV 可能未及时更新，机器人始终读取实际目录和 JSON。

NAS 重启或短暂断网后，挂载记录可能仍在，但读取失败。检查共享内文件能否实际访问，再核对 `/proc/fs/cifs/Stats` 和系统日志。恢复连接前避免向空挂载点写入，归档服务会拒绝错误或缺失的挂载。

机器人等待回执最多 100 秒。若 NAS 离线，后台仍可能重试。队列和缓存均在内存中，长时间断线、队列满或重启可能丢失未完成的副本。出现未确认提示时先查看目录。可通过 `/etc/init.d/vlog-archive status` 及 `logread` 排查。禁用大文件提示可移除 Compose 中的 `VLOG_NAS` 后重建容器。
