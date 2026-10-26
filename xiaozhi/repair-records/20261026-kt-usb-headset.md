# N1 小智接入 KT USB 声卡与有线耳麦接听键

日期：2026-10-26。设备：KTMicro KT USB Audio，USB ID `12d1:0010`，序列号 `2021-06-07-0000-0000-0000-`。

## 使用

- 小智的麦克风和播放都使用 KT USB 声卡上的有线耳麦。
- 短按有线耳麦接听键，听到一声提示音后直接提问，不必说唤醒词。
- 原有语音唤醒功能保留。
- 音量加减键调整小智回复和音乐的 USB 播放音量，每次 5 个百分点，范围 0–100%；不改变麦克风输入增益。长按按键有重复事件时按节流后的速率连续调整。
- 服务开机自动选择 USB 双工音频，不等待 OpenRun 连接。
- USB 插拔造成音频中断时，现有健康检查会重启服务，并等待目标 USB 声卡重新出现。按键监听每两秒重新扫描设备，未写死 event 编号。

## 依据与配置

原生 ALSA 输入测试以 48 kHz、16 位、单声道采集；用户已确认回放能听清自己的人声，采集无溢出、无削波。测试录音只在内存中使用，没有保存或上传。

实测接听键从 `KTMicro KT USB Audio Consumer Control` 发送 `KEY_PLAYPAUSE=164` 的按下和松开事件；音量加减分别为 115、114。有线耳麦按钮不依赖蓝牙。监听仅匹配 USB 总线、厂商、产品、序列号及 Consumer Control 名称。唤醒只处理首次按下，过滤松开、长按重复、其他键和 0.8 秒内重复触发；音量单独处理按下及限速后的重复事件。没有独占或拦截其他输入设备。

新增 udev 规则只针对本型号和序列号：UID 1000 可访问声卡控制、采集和播放节点；`xiaozhi-button` 服务附加组只读对应的 evdev。无需小智以 root 运行。

PulseAudio 双工 profile 为 `output:analog-stereo+input:mono-fallback`。新启动检查按卡的 `owner_module` 匹配真实输入/输出，因为这台 PulseAudio 16.1 的 JSON 不提供 source/sink 的 card 字段。

首次配置输出为 70%，输入为 200%（PulseAudio 软件增益，用于接近前一轮内存回放增益）。启动程序不反复覆盖用户后续调整的音量。

新增 `usb-audio.conf` 覆盖旧蓝牙启动前置命令。旧 OpenRun 按键监听停用，原始代码保留；不再需要的 HFP 重拨监听服务停用。小智温度、内存、NAS 文件和本地音乐工具保留，麦克风工具更新为识别 KT 与 AB17X，并正确说明不会改变播放设备。

## 文件

- 新增 `src/utils/usb_audio_route.py`、`src/plugins/usb_headset_button.py`。
- 修改 `src/utils/n1_audio_route.py`、`src/utils/service_ready.py`、`src/bootstrap/plugin_wiring.py` 及用户 MCP 插件 `n1_tools/plugin.py`。
- 新增 `/etc/udev/rules.d/81-xiaozhi-kt-usb.rules`、`/etc/systemd/system/xiaozhi-ai.service.d/usb-audio.conf`。
- 麦克风选择保存为 `usb`，官方服务器绑定配置未改动。

## 验证与回滚

4 项回归测试通过：接听键按下/松开/重复/抖动只触发一次；输入事件溢出时不会误唤醒；使用 PulseAudio 缺少 card 字段的实际 JSON 结构仍能匹配正确 USB 输入/输出；音量到上下限时钳制于 0–100% 且只调整当前 KT USB 播放设备。

常驻服务已确认实际录音流与播放流都在 KT USB 声卡上，接听键设备可读，健康检查未触发重启。

最终有线耳麦实测通过：用户未说唤醒词，短按接听键后听到提示音，提问后正常听到小智回答。用户确认“有提示音，也有正常回答”。

音量键增量功能实测通过：用户在小智说话时操作耳麦音量加减键，确认“能正常变大、变小”。每批按键处理都重新读取真实播放音量，与语音设置音量共存；加音量可解除播放静音。此功能加载后的服务 PID 为 2793943。单独回滚音量键增量功能并保留 USB 对话与接听键唤醒：`sudo python3 /var/backups/codex-xiaozhi-usb-volume-20261026-165505/rollback.py`。

修改前文件、声卡权限和回滚程序保存在 N1：

```sh
sudo python3 /var/backups/codex-xiaozhi-usb-20261026-160508/rollback.py
```

回滚会恢复此前 OpenRun 蓝牙启动方式。需要耳机开机连接后才能恢复原蓝牙对话。

源码备份使用明确文件清单，不含 SSH 密码、私钥、官方服务器配置、录音或完整应用日志。
