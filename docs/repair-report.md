# 斐讯 N1 板载蓝牙修复记录

2026-10-19，Asia/Shanghai。设备：192.168.1.38，Debian 12，Linux 6.18.18-trim。

## 结论

板载蓝牙硬件正常，已修复并完成重启和扫描验证。此前的 HCI Reset 超时来自设备树 GPIO 编号错误，不能据此判定芯片损坏或 Linux 无法使用板载蓝牙。

## 直接证据

此前加载的 overlay 使用：

```dts
shutdown-gpios = <0x20 0x1b 0x00>;
```

其中 0x1b = 27。设备自身的内核头文件 `include/dt-bindings/gpio/meson-gxl-gpio.h` 定义：

```c
#define BOOT_1   27
#define GPIOX_17 96
```

现场 pinctrl 显示 BOOT_1 属于 eMMC 复用组，真正的 GPIOX_17 没有被蓝牙驱动申请。原来的“shutdown 高电平”发生在错误的 GPIO 上。正确设置是：

```dts
shutdown-gpios = <0x20 0x60 0x00>;
```

0x60 = 96。0x20 是本机这份 DTB 的 GPIO 控制器 phandle，不能当作其他设备树的通用常数。

## 已实施的变更

生成独立设备树 `/boot/dtb/amlogic/meson-gxl-s905d-phicomm-n1-codex-bt.dtb`，只修改 `/soc/bus@c1100000/serial@84c0`：

- 启用 uart_A 和 TX/RX、CTS/RTS 引脚复用。
- 添加 `brcm,bcm43438-bt` 蓝牙子节点，GPIOX_17 使用 96。
- 使用已有 wifi32k 时钟作为 lpo，最大串口速率 2000000。
- 修改 `/boot/fnEnv.txt` 的 fdtfile，指向新文件。

原 DTB 保留。现有 `hci_uart`、`btbcm`、`BCM4345C0.hcd` 足够，不需要替换驱动或固件。

修复后 DTB SHA-256：

```text
66bcc1a000cb23b51410c57456a30daba4c499cf84cb9287262b953f44ff217e
```

## 验证

- 对新旧 DTB 排序反编译比较，差异限定在上述 UART/蓝牙节点。
- 已完成一次系统重启，加载新设备树。
- 内核识别 `BCM: chip id 107`、`BCM4345C0`，并加载 `brcm/BCM4345C0.hcd`。
- `hci0` 为 UART 控制器，状态 `UP RUNNING`，HCI/LMP 版本 4.2。
- GPIO 调试信息显示 `gpio-96 | shutdown | out hi`，原错误的 gpio-27 不再归蓝牙所有。
- 12 秒蓝牙扫描发现 7 台周围设备；测试结束后扫描已停止。
- 扫描后 RX/TX errors 都是 0，没有后续 HCI timeout/Reset failed 日志。
- Wi-Fi 和 SSH 已恢复，地址仍为 192.168.1.38。

耳机、遥控器尚未配对；音频播放及 HFP 麦克风链路尚未验证。

## 备份及回滚

设备上的备份目录：

```text
/var/backups/codex-n1-bt-20261019-221913
```

包含原启动配置、原 DTB、Muse 修改前的 DTB、修复前运行中的 DTB、新 DTB、修复后 DTS 及 rollback.sh。

如确需回滚，以 root 执行：

```sh
sh /var/backups/codex-n1-bt-20261019-221913/rollback.sh
systemctl reboot
```

本地 `session.jsonl` 保存诊断和修复输出，不包含 SSH 密码。

## 公开来源

- [Linux GXL GPIO 定义](https://github.com/torvalds/linux/blob/master/include/dt-bindings/gpio/meson-gxl-gpio.h)
- [Linux N1 设备树](https://github.com/torvalds/linux/blob/master/arch/arm64/boot/dts/amlogic/meson-gxl-s905d-phicomm-n1.dts)
- [N1 Linux 6.6.43 蓝牙初始化成功日志](https://github.com/ophub/amlogic-s9xxx-armbian/issues/2454)

设备树和 GPIO 映射以本机实际文件为准；公开来源用于交叉核对。
