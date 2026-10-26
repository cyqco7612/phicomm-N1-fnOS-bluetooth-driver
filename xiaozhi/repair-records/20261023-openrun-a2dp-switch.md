# N1 / OpenRun 双击切换音乐与语音模式

适用：当前 N1 的 PulseAudio 16.1、小智程序及 OpenRun（B8:84:11:35:F1:5E）。这是用户态按键和音频路由补丁，不替换内核蓝牙驱动。

## 使用

- 小智有音乐播放会话时，快速双击左侧多功能接听键：HFP → A2DP；切换完成播放两声提示音。
- A2DP 时使用耳机右侧音量键调整播放音量。实际听感与音量同步需用这副耳机验证。
- 再双击：A2DP → HFP；播放一声提示音并恢复原麦克风。歌曲结束后仍可双击返回。
- 单击保留唤醒功能，增加约 0.5 秒的双击判定窗口。A2DP 下单击会先恢复 HFP 再唤醒。
- A2DP 模式没有耳机麦克风，因此无法语音唤醒或语音下令。没有自动使用尚未通过人声测试的 USB 麦克风。
- 程序重启和开机仍进入 HFP，A2DP 状态不跨重启保存。

OpenRun HFP 下双击是耳机原生重拨动作，2026-10-23 抓到 `51 ef 11 41 54 2b 42 4c 44 4e 0d eb`（RFCOMM 的 `AT+BLDN\r`）。耳机仍可能先播报“重拨上一次通话”；N1 将这条命令用作模式切换，不发起电话。A2DP 播放时通常发送 KEY_NEXTSONG=163。程序同时支持这两种原生动作及两次普通播放按键。

## 实现

`headset_redial_bridge.py` 通过 HCI monitor 只识别 hci0 上属于目标 OpenRun 的 ACL/RFCOMM 重拨命令，忽略 SCO 音频。没有录音或原始数据包持久化。仅把固定手势和单调时钟时间发送给 UID 1000 的本地客户端，客户端不能执行命令。systemd 限制文件写入和网络类型；小智主进程不获取 raw Bluetooth 权限。

`headset_profile.py` 使用已有麦克风路由锁，先将当前小智录音流移到静音 monitor，再切换卡 profile、迁移播放流、验证真实路由。A2DP 屏蔽麦克风上传；回到 HFP 后恢复原录音源。切换失败会回滚；回滚失败交由原健康检查重启恢复 HFP。健康检查仅在有时限的切换过程中让行。

保留同一 AudioCodec 和音乐解码器；不更改现有音频采样配置，因此本补丁不等于把小智整个音乐管线改成立体声无损播放。

## 文件与回滚

应用变更：`src/plugins/headset_button.py`、`src/plugins/audio.py`、`src/utils/service_ready.py`、`src/utils/n1_audio_route.py`，新增 `src/utils/headset_profile.py`。

系统新增 `/usr/local/libexec/xiaozhi-headset-redial.py`、`xiaozhi-headset-gesture.service` 及小智服务的 `headset-profile.conf` 依赖。

本机修改前文件保存在 `/var/backups/codex-xiaozhi-profile-20261023-075724/`。回滚：

```sh
sudo python3 /var/backups/codex-xiaozhi-profile-20261023-075724/rollback.py
```

运行状态：`/run/user/1000/xiaozhi-bluetooth-profile.json`（最近一次切换，仅在进程运行时有效）。

验证：`test_gestures.py` 覆盖捕获报文、错误设备/控制器/SCO排除、分片、过期、单击/双击互斥和歌曲结束返回。`probe_profiles.py` 使用实际 AudioCodec、音乐播放器和健康检查，测试双向迁移、A2DP 麦克风保护及故障注入回滚。

## 本次实测结果

2026-10-23：6 个手势与报文回归测试通过。实际 AudioCodec、音乐播放器及健康检查验证 HFP → A2DP → HFP、A2DP 麦克风命令保护和故障注入回滚均通过，音乐会话保持运行。

常驻服务实际物理按键测试：08:00:53 收到 HFP 重拨手势，08:00:54 切入 A2DP；08:01:06 收到 AVRCP 下一曲手势，08:01:07 返回 HFP。常驻服务 PID 1403080 保持不变，NRestarts=0。用户回复“可以，还是提示重拨……是系统默认的吗”。这句重拨提示来自耳机固件的原生双击动作；N1 的本补丁没有拨号实现。更换主机侧命令处理不能阻止耳机预先播放本地提示。
