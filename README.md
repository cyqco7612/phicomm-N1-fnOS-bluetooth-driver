# phicomm N1 飞牛os蓝牙驱动

## 2026-10-26：整套小智程序备份

新增 **[当前程序、模型、配置和恢复说明](xiaozhi/current/README.md)**，以及 **[修复与实测记录](xiaozhi/repair-records/)**。

当前 N1 使用 KT USB 声卡有线耳麦：接听键唤醒，音量键调节小智回复与音乐，语音唤醒保留，开机不等待蓝牙耳机。

包含 ARM64 Python 环境的 **[完整运行包（私有 Release）](https://github.com/cyqco7612/phicomm-N1-fnOS-bluetooth-driver/releases/tag/xiaozhi-suite-20261026-195901)** 可在同平台恢复。官方绑定配置仅存于 UN68U 的受限私有配置包，没有上传 GitHub；SSH 私钥、运行日志和音乐缓存不在本备份内。

本次源码快照、完整运行包、文件哈希和恢复文档位于 UN68U：`/vol1/1000/codex/N1-Xiaozhi-Suite-20261026-195901/`。

下面保留 2026-10-19 的原始蓝牙驱动修复备份说明。


斐讯 N1（S905D / GXL）在飞牛 fnOS、Debian 12、`6.18.18-trim` 内核上的板载 AP6255 / BCM4345C0 蓝牙修复备份。

本包修复设备树配置，使用系统现有的 `hci_uart` / `btbcm` 驱动。不是另行编写的内核蓝牙驱动。

## 已验证结果

2026-10-19 在实机完成重启和扫描验证：

- 正常识别 BCM4345C0，加载 BCM4345C0.hcd。
- hci0：UP RUNNING；UART 收发错误均为 0。
- 12 秒扫描发现 7 台周围蓝牙设备。
- Wi-Fi、SSH 恢复正常。
- 随后完成 OpenRun by Shokz 的连接并设为默认 A2DP 输出，静音音频传输测试通过。
- PulseAudio 用户音频服务已配置为持续运行及开机启动。
- 遥控器、主观听音及 HFP 麦克风未验证。

完整步骤、排查命令、故障证据、耳机连接与回滚方法见 **[完整修复过程](docs/repair-process.md)**。最后一次实机状态复核时间为 2026-10-19 22:46:07 +08:00。

## 根因

先前的 overlay 将 `GPIOX_17` 错写成了 `27`（0x1b）。GXL 的内核定义中：

```c
#define BOOT_1   27
#define GPIOX_17 96
```

因此正确配置为 `shutdown-gpios = <0x20 0x60 0x00>`。0x20 是本 DTB 的控制器 phandle；不要把此常数用于其他 DTB。

同时启用 uart_A、CTS/RTS、wifi32k LPO 时钟，将最大串口速率设为 2000000。

## 文件

| 目录 | 内容 |
| --- | --- |
| `dtb/` | 已在实机验证的修复后 DTB |
| `dts/` | 修复后完整 DTS 源文件 |
| `backup/original/` | 修复前 DTB、Muse 修改前 DTB、原 fnEnv.txt |
| `firmware/brcm/` | 实机原有的 BCM4345C0.hcd 固件 |
| `reference/` | 实机内核配置和 GXL GPIO 定义 |
| `scripts/` | 安装和回滚工具 |
| `docs/` | 详细诊断及修复记录 |
| `history/` | 实际修复脚本和耳机连接记录 |
| `audio/` | PulseAudio 配置与用户级 systemd 服务快照 |
| `SHA256SUMS` | 文件完整性校验清单 |

## 校验备份

在解压目录运行：

```sh
sha256sum -c SHA256SUMS
```

## 恢复安装

只适用于已验证的斐讯 N1、aarch64、`6.18.18-trim` 内核及本包记录的原 DTB。安装脚本会检查这些条件并备份原启动配置；不满足时退出，避免覆盖其他系统的设备树。

```sh
sudo python3 scripts/install.py
sudo systemctl reboot
```

安装器恢复板载蓝牙设备树；音频服务与耳机连接的配置见完整修复过程第 7–11 节。安装器将打印新的备份目录。重启后检查：

```sh
sudo dmesg | grep -E 'Bluetooth: hci0|BCM4345'
sudo hciconfig hci0
bluetoothctl show
bluetoothctl --timeout 12 scan on
```

## 回滚

将下面的目录替换成安装器打印的目录：

```sh
sudo python3 scripts/rollback.py /var/backups/phicomm-n1-bluetooth-YYYYmmdd-HHMMSS
sudo systemctl reboot
```

2026-10-19 本次实机修复另有原始备份，保存在 N1：

```text
/var/backups/codex-n1-bt-20261019-221913
```

其中的 `rollback.sh` 可以恢复本次修复前的启动配置。

## 上游与文件来源

- [Linux N1 设备树](https://github.com/torvalds/linux/blob/master/arch/arm64/boot/dts/amlogic/meson-gxl-s905d-phicomm-n1.dts)
- [Linux GXL GPIO 定义](https://github.com/torvalds/linux/blob/master/include/dt-bindings/gpio/meson-gxl-gpio.h)

DTB/DTS 派生自设备自带的 Linux 设备树；固件和内核配置来自该设备现有安装，其权利与许可仍归各自上游。本仓库用于私人备份与恢复。
