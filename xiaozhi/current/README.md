# 斐讯 N1 小智程序完整备份（2026-10-26）

本快照取自正在运行的 N1，适用当前 fnOS / Debian 12、aarch64、Python 3.11 环境。它是应用和运行环境备份，不是整机磁盘镜像。

## 已包含

- `/vol1/py-xiaozhi` 全部应用源码、中文唤醒模型、Opus / AEC 库；完整运行包另含约 354 MB 的 ARM64 Python `.venv`。
- 实际生效的 systemd 服务与 drop-in、PulseAudio / ALSA 配置、USB 与蓝牙按键权限规则。
- 已验证的板载蓝牙 DTB、当前 fnEnv.txt、BCM4345C0 固件。
- N1 状态、麦克风切换、UN68U 文件查询与本地音频播放 MCP 插件。
- 当前依赖版本、Debian 软件包清单、有效音频流、音量及恢复所需目录权限记录。
- 完整修复记录和 USB 耳麦测试记录（另见仓库中的修复记录目录）。

当前配置：KT USB Audio（12d1:0010）有线耳麦同时负责收音和播放；接听键 164 唤醒；音量键 115/114 控制播放音量；语音唤醒保留；开机不等待 OpenRun。用户已确认按键对话及音量调节均正常。

## 两类备份

GitHub 私有仓库保存源码快照和去除凭据后的完整运行包（Release 附件）。官方服务器绑定配置使用示例文件替代，GitHub 不含真实令牌、SSH 私钥、PulseAudio cookie、录音、运行日志或下载的音乐缓存。

UN68U 的同名备份目录另有 `private/` 子目录，权限 0700；其中 `PRIVATE-CONFIG-NAS-ONLY.tar.gz` 权限 0600，保留官方绑定配置和 MCP 连接配置。这个私有配置包没有上传 GitHub，也没有下载到本机工作区。恢复时配合它可保留原官方绑定。

SSH 私钥未备份。恢复到全新系统后，UN68U 文件工具需要重新生成专用密钥，并在 NAS 端重新授权；NAS 侧受限文件服务源码另行保留。

## 校验

备份目录与 Release 的 `SHA256SUMS` 校验外层文件；解压后的 `SHA256SUMS` 校验每个源码、模型与配置快照。

```sh
sha256sum -c SHA256SUMS
mkdir -p /tmp/n1-suite-restore
tar -xzf N1-Xiaozhi-Suite-*-arm64-runtime.tar.gz -C /tmp/n1-suite-restore
cd /tmp/n1-suite-restore
sha256sum -c SHA256SUMS
```

请只解压本次快照中的一个运行包，避免通配符匹配多个版本。

## 在相同 N1 / Debian 12 系统恢复

以下是人工恢复步骤，备份工作没有在当前 N1 执行这些覆盖操作。先保留原应用、配置和服务，再恢复。

1. 确认架构为 `aarch64`、系统 Python 为 3.11，服务账户 `cyqco7612` 的 UID 为 1000。现有 fnOS 账户主目录为 `/home/admin`，小智服务显式使用 `HOME=/home/cyqco7612`，不要混淆。
2. 安装或确认基础组件：`python3.11`、`bluez`、`pulseaudio`、`pulseaudio-module-bluetooth`、`libasound2`、`libportaudio2`、`libopus0`、`libspeexdsp1`、`ffmpeg`、`acl`。确切版本见 `metadata/debian-packages.tsv`。完整运行包中的 `.venv` 可在相同平台、同一路径直接恢复；跨架构时按依赖清单重建环境。
3. 停止 `xiaozhi-ai.service`，备份现有 `/vol1/py-xiaozhi`，把 `payload/vol1/py-xiaozhi` 恢复到相同路径。`.venv` 的解释器链接和脚本均依赖此路径。
4. 恢复 `payload/home/cyqco7612/.local/share/py-xiaozhi`、`.asoundrc` 及 `payload/home/admin/.config/pulse/daemon.conf` 中存在的文件。将小智数据目录归服务账户所有。目录 ACL 见 `metadata/filesystem-acls.txt`；尤其要让 UID 1000 可遍历 `/vol1` 和应用目录。若原 ACL 未恢复，可对这两层目录设置 `setfacl -m u:1000:rx`，不要对整个数据盘递归放宽权限。
5. 有 NAS 私有配置包时，先在临时目录解压并检查文件清单，再把其中对应文件覆盖回原位置。它们会覆盖 GitHub 中的去除凭据后的示例配置；恢复后小智数据目录应为服务账户所有。没有私有配置包时需要重新完成官方绑定，示例中的 `__RESTORE_FROM_PRIVATE_BACKUP__` 不能作为真实凭据使用。
6. 恢复 `payload/etc/systemd/system/` 下的相关服务与 drop-in，恢复 `payload/etc/udev/rules.d/` 下的三条小智声卡/按键规则。创建 `xiaozhi-button` 组（如不存在）。`usb-audio.conf` 应保留，才能覆盖旧的蓝牙启动前置命令。
7. 执行 `udevadm control --reload-rules`，重新插入 KT USB 声卡，让声卡权限和输入事件权限生效。启用用户驻留 `loginctl enable-linger cyqco7612`，启动 `user@1000.service`，并确保该用户的 PulseAudio socket/service 已启用。
8. 执行 `systemctl daemon-reload` 和 `systemctl enable --now xiaozhi-ai.service`。当前 USB 模式无需启用 `xiaozhi-headset-gesture.service`，也无需让 OpenRun 开机。
9. 查看 `systemctl status xiaozhi-ai`，确认运行；短按有线耳麦接听键，听到提示音后提问，再测试音量加减。

蓝牙 DTB 和固件是同机备用恢复材料。USB 模式恢复无需重新写入 DTB；更换内核或硬件时不要直接套用此设备树。原仓库蓝牙修复目录有单独的安装和回滚说明。

## 快照布局

- `payload/`：按原绝对路径去掉开头 `/` 存放的应用和配置。
- `metadata/`：系统、依赖、有效音频状态、目录 ACL、文件哈希与快照说明。
- `SHA256SUMS`：快照内文件校验清单。
- `README.md`：本说明。

恢复文档提供同平台恢复步骤；没有在正在运行的 N1 上执行覆盖式恢复测试。
