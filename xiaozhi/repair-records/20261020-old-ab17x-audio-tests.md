# AB17X USB 声卡实测（2026-10-20）

结论：USB 播放通过；当前有线耳麦与声卡组合的麦克风收音未通过。小智继续使用 OpenRun 蓝牙耳机输入和输出。

## 播放问题与修复

声卡是 AB17X USB Audio，VID/PID `001f:0b23`，序列号 `20241228172028`，ALSA 为 `hw:0,0`。用户使用单个耳麦合用插孔。

原有 udev 规则只为 UID 1000 开放控制和采集节点，播放节点 `pcmC0D0p` 缺少访问权限。因此 PulseAudio 仅提供 USB 录音 profile，没有 USB 播放 sink。

已在仅匹配本声卡的规则中补齐播放节点 ACL：`KERNEL=="controlC*|pcmC*D*[cp]"`，并重新发现 USB ALSA card。现在提供 `output:analog-stereo+input:analog-stereo`，USB 输入、输出均存在。未重启 PulseAudio，未把小智切换到 USB。

先通过 PulseAudio 播放、录音、回放；随后直接用原生 ALSA 分别测试 48 kHz、16 位左右声道及 24 位双声道。设备均成功打开，无输出下溢，内核显示 USB Playback Running。准备时间加长并重复两遍后，用户明确确认“左耳和右耳都能听到”。再次通过 PulseAudio 测试，用户也确认“提示音正常”。USB 输出音量最终为 70%，未静音。

## 麦克风结果

硬件 Headset capture 开关已开，录音音量 120/120，即硬件最大值、0 dB；PulseAudio 输入未静音、100%。

在要求用户对麦克风连续说话的 12 秒 PulseAudio 录音中，双声道 RMS 约 `0.0000728`，峰值约 `0.000885`。用户反馈提示音正常，但回放人声很小或没有。

进一步暂停 USB 的 PulseAudio 录音源，直接打开原生 ALSA `hw:0,0`、48 kHz、16 位双声道采集 10 秒。内核确认 Capture Running，接收数据完整，溢出数 0。实际 RMS 约 `0.0000282`，峰值约 `0.000336`，接近底噪。回放在内存中放大 32 倍后，用户仍明确反馈“只有噪声或没有人声”。

这说明录音设备及数据通道能工作，但当前组合没有收到有效人声。不能仅凭这些测试认定声卡或耳麦哪一个损坏；下一步需换一副已知收音正常的耳麦，或在另一台设备上测试当前耳麦，以定位模拟收音链路的问题。

所有用户录音仅保留于 N1 测试进程内存，结束后释放；没有保存录音文件或上传录音。`usb-test-results.json` 仅含设备状态、采样指标与测试结果。

## 保留状态与备份

- USB 声卡保留输入/输出双工 profile、播放权限修复。
- 小智实际输入/输出保留 OpenRun；默认 PulseAudio 输入/输出为蓝牙。
- USB 修复前规则、设备 ACL 和回滚脚本：`/var/backups/codex-n1-usb-audio-20261020-191619`。
- 回滚本次 USB 权限修复：`sudo python3 /var/backups/codex-n1-usb-audio-20261020-191619/rollback.py`。
- 原小智工具总回滚备份也补充了 USB 播放节点的原始 ACL。
- 更新后的源码、快照、记录及指标备份在 N1 原工具备份及 UN68U `/vol1/1000/codex/N1-xiaozhi-tools-20261020/`，不含录音或登录凭据。
