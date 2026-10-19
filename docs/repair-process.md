# 完整修复过程：N1 板载蓝牙与 OpenRun 耳机

日期：2026-10-19，时区：Asia/Shanghai。本文记录本次实际排查、修改、验证和回滚方法。

## 1. 设备与最终结果

| 项目 | 实机信息 |
| --- | --- |
| 主机 | 斐讯 N1，Amlogic S905D / GXL |
| 系统 | 飞牛 fnOS，Debian GNU/Linux 12 |
| 内核 | 6.18.18-trim，aarch64 |
| 无线模块 | AP6255，蓝牙识别名 BCM4345C0 |
| 蓝牙连接 | 板载 UART 蓝牙，未使用 USB 蓝牙适配器 |
| 耳机 | OpenRun by Shokz，B8:84:11:35:F1:5E |
| 音频服务 | PulseAudio 16.1，运行用户 cyqco7612，UID 1000 |
| 最后复核 | 2026-10-19 22:46:07 +08:00 |

最后复核时，耳机已配对、已信任并保持连接，A2DP 被设为默认输出，PulseAudio 服务处于 enabled / active，用户 linger 已启用。蓝牙控制器收发错误均为 0。

完成的是高音质播放连接和静音音频传输测试；没有进行主观听音测试，也没有启用或测试 HFP 麦克风。

## 2. 为什么原来的“硬件坏了”结论不成立

最初现象是：hci0 能创建，但最基础的 HCI Reset（0x0c03）超时，日志显示 `BCM: Reset failed (-110)`。

hci0 出现只表示内核注册了控制器接口，不能证明芯片已经上电。多个 UART、多个波特率都没有回应，也不能排除所有测试都建立在错误的供电控制配置上。

实机检查确认：

- 内核已有 `hci_uart`、`btbcm` 和 Broadcom 支持。
- `BCM4345C0.hcd` 已安装。
- UART TX/RX、CTS/RTS 引脚已复用到 uart_A。
- `wifi32k` / LPO 时钟已启用，调试信息显示约 32.768 kHz。
- 关键错误在 `shutdown-gpios` 的 GPIO 编号。

## 3. 第一处根因：GPIOX_17 写成了 BOOT_1

原 overlay 实际写入：

```dts
shutdown-gpios = <0x20 0x1b 0x00>;
```

0x1b 是十进制 27。实机内核头文件定义：

```c
#define BOOT_1   27
#define GPIOX_17 96
```

文件原件保存在 [reference/meson-gxl-gpio.h](../reference/meson-gxl-gpio.h)。

GPIO / pinctrl 调试信息进一步确认：

```text
pin 27 (BOOT_1): ... function emmc group emmc_nand_d07
pin 96 (GPIOX_17): (MUX UNCLAIMED) (GPIO UNCLAIMED)
```

因此，当时观察到的 `gpio-27 | shutdown | out hi` 发生在错误的 GPIO 上；真正的蓝牙使能脚 GPIOX_17 没有被蓝牙驱动使用。

正确值应为：

```dts
shutdown-gpios = <0x20 0x60 0x00>;
```

0x60 是十进制 96。0x20 是本机这份 DTB 的 GPIO 控制器 phandle；其他 DTB 必须重新核对，不能直接照抄。

## 4. 实际排查命令

以下是本次使用的主要只读检查。需要 root 权限的命令可加 sudo。

```sh
uname -a
cat /etc/os-release
tr '\0' '\n' < /proc/device-tree/model
tr '\0' '\n' < /proc/device-tree/compatible

grep -n -E 'GPIOX_17|BOOT_1' \
  /usr/src/linux-headers-$(uname -r)/include/dt-bindings/gpio/meson-gxl-gpio.h

dtc -q -I fs -O dts /sys/firmware/devicetree/base
dtc -q -I dtb -O dts /boot/overlay-user/n1-bt.dtbo.disabled

cat /sys/kernel/debug/gpio
cat /sys/kernel/debug/pwm
cat /sys/kernel/debug/clk/clk_summary
cat /sys/kernel/debug/pinctrl/c8834000.bus:pinctrl@4b0-pinctrl-meson/pinmux-pins
cat /proc/tty/driver/meson_uart

hciconfig -a
btmgmt info
dmesg | grep -Ei 'bluetooth|hci|uart|bcm|pwm|clock'
```

这些检查将问题定位到实际配置值，而不是继续试探其他 GPIO。

## 5. 备份与设备树修复

22:19 创建了设备上的备份目录：

```text
/var/backups/codex-n1-bt-20261019-221913
```

备份了原 fnEnv.txt、原 DTB、Muse 修改前的 DTB，以及修复前正在运行的设备树。原 DTB 保留，另外生成：

```text
/boot/dtb/amlogic/meson-gxl-s905d-phicomm-n1-codex-bt.dtb
```

修改仅限 `/soc/bus@c1100000/serial@84c0`（uart_A）及其 bluetooth 子节点：

```dts
status = "okay";
pinctrl-0 = <0x100 0x101>;
pinctrl-names = "default";
uart-has-rtscts;

bluetooth {
    compatible = "brcm,bcm43438-bt";
    shutdown-gpios = <0x20 0x60 0x00>;
    clocks = <0x3b>;
    clock-names = "lpo";
    max-speed = <2000000>;
};
```

本次实际执行的 Python 修复脚本原件保存在 [history/prepare-device-tree-fix.py](../history/prepare-device-tree-fix.py)。它包含 phandle 校验、备份、fdtput 修改、DTB 校验及启动配置切换；属于历史执行记录，不是可以反复运行的通用安装器。

当前恢复安装应使用 [scripts/install.py](../scripts/install.py)，其用法见 README。

启动配置只将 fdtfile 改为：

```ini
fdtfile=amlogic/meson-gxl-s905d-phicomm-n1-codex-bt.dtb
```

安装后的配置快照见 [reference/fnEnv.installed.txt](../reference/fnEnv.installed.txt)。

修复后 DTB 的 SHA-256：

```text
66bcc1a000cb23b51410c57456a30daba4c499cf84cb9287262b953f44ff217e
```

## 6. 第一次重启与板载蓝牙验证

先将新旧 DTB 排序反编译后比较，确认差异只在上述 UART / 蓝牙节点，然后在 22:19 执行系统重启。约 22:21 网络恢复。

重启后出现实际芯片回应及固件加载记录：

```text
Bluetooth: hci0: BCM: chip id 107
Bluetooth: hci0: BCM4345C0
Bluetooth: hci0: BCM4345C0 'brcm/BCM4345C0.hcd' Patch
```

控制器状态为 `UP RUNNING`，并具有实际地址、HCI/LMP 版本和 MTU 信息，不再是空控制器。GPIO 调试信息变为：

```text
gpio-96 ( ... |shutdown ) out hi
```

12 秒扫描发现 7 台周围设备，扫描结束后已停止发现。Wi-Fi 和 SSH 恢复正常，控制器收发错误均为 0。

这确认了硬件、接线和现有驱动能够正常工作。此次没有安装新的内核蓝牙驱动，也没有替换原有固件。

## 7. 第二处根因：有配对记录，但音频服务无法运行

OpenRun 的设备信息显示：

```text
Paired: yes
Bonded: yes
Trusted: yes
Connected: no
```

BlueZ 日志报：

```text
a2dp-sink profile connect failed ... Protocol not available
br-connection-profile-unavailable
```

系统已经安装 `pulseaudio`、`pulseaudio-module-bluetooth` 和 `pulseaudio-utils`，但音频服务没有持续运行。进一步检查发现：账号 cyqco7612 的 HOME 被设置为 `/home/admin`，该目录却不存在，PulseAudio 日志反复出现：

```text
Failed to create secure directory (/home/admin/.config/pulse): No such file or directory
```

因此，已经配对不等于具备可用的 A2DP 音频服务；必须补齐音频服务运行条件。

## 8. 音频服务修复

在设备上另建了音频配置变更前的备份：

```text
/var/backups/codex-n1-audio-20261019-224021
```

备份原始状态见 [backup/audio-before/state.json](../backup/audio-before/state.json)，包括 HOME 是否存在、原 daemon.conf 是否存在及原 linger 状态。

本次变更：

1. 创建 `/home/admin`、`.config`、`.config/pulse`，归账号 cyqco7612 所有。
2. 在该账号的 PulseAudio daemon.conf 设置 `exit-idle-time = -1`，避免空闲退出后蓝牙音频能力消失。
3. 启用该账号的 linger，让用户服务在关闭 SSH 后继续运行，并在开机后启动。
4. 启用并启动现有的用户级 pulseaudio.socket / pulseaudio.service。

主要命令如下；目录所有者与用户名是本机实际值：

```sh
sudo install -d -m 0700 -o cyqco7612 -g Users \
  /home/admin /home/admin/.config /home/admin/.config/pulse

# 设置该用户的 daemon.conf：exit-idle-time = -1。
# 完成后的文件见 audio/pulse/daemon.conf；修改前应先备份已有配置。

sudo loginctl enable-linger cyqco7612

sudo runuser -u cyqco7612 -- env XDG_RUNTIME_DIR=/run/user/1000 \
  systemctl --user reset-failed pulseaudio.service pulseaudio.socket

sudo runuser -u cyqco7612 -- env XDG_RUNTIME_DIR=/run/user/1000 \
  systemctl --user enable --now pulseaudio.socket pulseaudio.service

sudo runuser -u cyqco7612 -- env XDG_RUNTIME_DIR=/run/user/1000 pactl info
```

音频配置和系统自带服务文件的快照位于 `audio/`。没有备份 PulseAudio 身份验证 cookie，也没有备份蓝牙配对密钥。

实际执行的完整音频修复命令保存在 [history/configure-user-audio.executed.sh](../history/configure-user-audio.executed.sh)，包括配置备份、目录所有者、文件权限和服务启动步骤。

修复后 PulseAudio 用户服务器的地址为：

```text
/run/user/1000/pulse/native
```

从 root 管理这个用户的音频服务，应使用上述 runuser 和 XDG_RUNTIME_DIR；直接以 root 运行 pactl 可能连接到另一个服务器。

## 9. 耳机连接、一次外部重启与最终重连

使用已有配对关系连接：

```sh
sudo bluetoothctl connect B8:84:11:35:F1:5E
```

首次连接成功后，22:41 蓝牙守护进程被另一处正在进行的操作重启，连接因此断开。确认 Muse 也在同时操作后，用户让其暂停，随后再次连接成功。此次断开不能归因于蓝牙硬件或 GPIO 修复失败。

连接后出现以下输出设备：

```text
bluez_sink.B8_84_11_35_F1_5E.a2dp_sink
```

将其设为当前用户的默认输出：

```sh
sudo runuser -u cyqco7612 -- env XDG_RUNTIME_DIR=/run/user/1000 \
  pactl set-default-sink bluez_sink.B8_84_11_35_F1_5E.a2dp_sink
```

## 10. 音频传输与保持连接验证

进行了 0.5 秒静音 PCM 流测试：单声道、16 kHz、16 bit，经 paplay 发送到 OpenRun 的 A2DP 输出，退出状态为 0。此测试不播放可听提示音，不等同于人耳听音确认。

```sh
python3 - <<'PY'
import subprocess
command = [
    'runuser', '-u', 'cyqco7612', '--', 'env',
    'XDG_RUNTIME_DIR=/run/user/1000', 'paplay',
    '--raw', '--rate=16000', '--channels=1', '--format=s16le',
    '--device=bluez_sink.B8_84_11_35_F1_5E.a2dp_sink'
]
subprocess.run(command, input=b'\0' * 16000, timeout=12, check=True)
PY
```

之后空闲 12 秒再次检查，连接仍为 yes，蓝牙守护进程没有再次重启。22:46 的独立 SSH 会话又复核了一次：

```text
Connected: yes
Default sink: bluez_sink.B8_84_11_35_F1_5E.a2dp_sink
PulseAudio: enabled / active
Linger=yes
hci0: UP RUNNING
RX: acl 240, errors 0
TX: acl 959, errors 0
```

完整状态快照见 [reference/latest-state.json](../reference/latest-state.json)。耳机连接配置记录见 [history/openrun-connection.json](../history/openrun-connection.json)。

## 11. 日常检查与重新连接

```sh
sudo bluetoothctl info B8:84:11:35:F1:5E
sudo bluetoothctl connect B8:84:11:35:F1:5E

sudo runuser -u cyqco7612 -- env XDG_RUNTIME_DIR=/run/user/1000 \
  pactl get-default-sink

sudo runuser -u cyqco7612 -- env XDG_RUNTIME_DIR=/run/user/1000 \
  systemctl --user status pulseaudio --no-pager
```

本次配置了音频服务开机运行；没有另写自动重连耳机的定时任务。耳机关机、离开范围或回连其他主机后，可能仍需要重新连接。

## 12. 回滚与恢复范围

设备树恢复安装、校验和回滚见仓库 README。新的安装器会生成自己的 `/var/backups/phicomm-n1-bluetooth-*` 目录，使用 `scripts/rollback.py` 回滚。

本次最初修复也可使用设备上的原始脚本：

```sh
sudo sh /var/backups/codex-n1-bt-20261019-221913/rollback.sh
sudo systemctl reboot
```

脚本原件也保存在 [history/rollback-original.sh](../history/rollback-original.sh)，其中的备份路径特指这台 N1。

音频修改前的原始状态单独保存在 `backup/audio-before/` 和设备的 `/var/backups/codex-n1-audio-20261019-224021/`。恢复音频配置时，应参照 state.json：此次原 HOME 和用户 daemon.conf 都不存在。原始备份中的 `daemon.conf.before` 因此是空文件，不应把它误认为缺失备份。

不需要为了回滚音频服务而删除整个用户目录；该目录在修复后已经成为账号正常使用的 HOME，可能产生新的用户文件。

## 13. 证据文件与日志说明

- `history/prepare-device-tree-fix.py`：实际执行的设备树修复源文件。
- `docs/execution-log.redacted.jsonl`：24 条执行记录，含命令、标准输出、错误输出与退出状态。
- `reference/latest-state.json`：22:46 最后一次实机状态复核。
- `audio/`：音频配置及 systemd 用户服务原件。
- `backup/`：设备树和音频配置修改前的备份。

执行日志已去除登录密码、令牌和 PulseAudio cookie 标识，并替换无关周围蓝牙设备的地址；N1 控制器和 OpenRun 地址保留用于定位。日志属于此次排查的历史记录，不应整批自动重放。

文件完整性由仓库根目录的 SHA256SUMS 校验。GitHub 保持私有；un68u 保留上一版目录和 ZIP，再更新当前备份。
