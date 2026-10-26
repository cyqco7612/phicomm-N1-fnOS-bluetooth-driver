"""Wake a headless assistant from the configured Bluetooth headset button and control volume."""
import asyncio
import contextlib
import json
import os
import re
import struct
import sys
import time
from pathlib import Path

from src.constants.constants import AbortReason, ListeningMode
from src.logging import get_logger
from src.plugins.base import Plugin

logger = get_logger()
INPUT_EVENT = struct.Struct('@llHHi')

# BlueZ maps AVRCP play/pause to KEY_PLAYCD and KEY_PAUSECD.
WAKE_KEYS = frozenset((200, 201))
DOUBLE_KEYS = frozenset((163,))  # OpenRun's native AVRCP double-click: KEY_NEXTSONG.
VOLUME_UP_KEYS = frozenset((115,))      # KEY_VOLUMEUP
VOLUME_DOWN_KEYS = frozenset((114,))    # KEY_VOLUMEDOWN
VOLUME_KEYS = frozenset((114, 115))
MUTE_KEYS = frozenset((113,))           # KEY_MUTE


class HeadsetButtonPlugin(Plugin):
    name = 'headset_button'
    priority = 35
    requires = ['audio']

    def __init__(self, music_player=None):
        super().__init__()
        self._music_player = music_player
        self._loop = None
        self._watcher = None
        self._activation = None
        self._volume_task = None
        self._pending_single = None
        self._profile_task = None
        self._redial_watcher = None
        self._last_double = float('-inf')
        self._double_window = 0.5
        self._fd = None
        self._path = None
        self._identity = None
        self._buffer = b''
        self._sync_lost = False
        self._last_press = float('-inf')
        self._last_problem = None
        self._device_name = os.getenv('XIAOZHI_HEADSET_BUTTON_NAME', 'OpenRun by Shokz (AVRCP)')
        self._physical = os.getenv('XIAOZHI_HEADSET_BUTTON_PHYS', '')
        self._music_only_volume = os.getenv('XIAOZHI_HEADSET_VOLUME_MUSIC_ONLY', '0') == '1'

        # Volume management state
        self._last_volume_press = float('-inf')
        self._pending_volume_delta = 0
        self._cached_volume: int | None = None
        self._last_vol_sync = float('-inf')

    async def start(self):
        if sys.platform != 'linux' or os.getenv('XIAOZHI_HEADSET_BUTTON') != '1':
            return
        self._loop = asyncio.get_running_loop()
        self._started = True
        self._scan_device()
        self._watcher = self._cmd.spawn(self._watch_devices(), 'headset_button_devices')
        self._redial_watcher = self._cmd.spawn(self._watch_redial(), 'headset_hfp_redial')
        logger.info('Headset button wake & volume enabled: %s (music_only=%s)',
                    self._device_name, self._music_only_volume)

    async def _watch_devices(self):
        while self._started:
            await asyncio.sleep(2)
            self._scan_device()

    def _matches_device(self, entry):
        try:
            device = entry / 'device'
            return ((device / 'name').read_text().strip() == self._device_name
                    and (device / 'id/bustype').read_text().strip() == '0005'
                    and (not self._physical
                         or (device / 'phys').read_text().strip().lower() == self._physical.lower()))
        except OSError:
            return False

    def _scan_device(self):
        import fcntl

        if self._fd is not None:
            try:
                current = os.stat(self._path)
                if ((current.st_dev, current.st_ino, current.st_rdev) == self._identity
                        and self._matches_device(Path('/sys/class/input') / self._path.name)):
                    return
            except OSError:
                pass
            self._close_device()

        for entry in sorted(Path('/sys/class/input').glob('event*')):
            if not self._matches_device(entry):
                continue
            path = Path('/dev/input') / entry.name
            fd = None
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
                # Verify the opened fd too, so a hotplug race cannot select a different input.
                name = bytearray(256)
                fcntl.ioctl(fd, 0x81004506, name)  # EVIOCGNAME(256)
                if name.split(b'\0', 1)[0].decode(errors='replace') != self._device_name:
                    raise OSError('Input device changed while opening it')
                physical = bytearray(256)
                fcntl.ioctl(fd, 0x81004507, physical)  # EVIOCGPHYS(256)
                if (self._physical and physical.split(b'\0', 1)[0].decode().lower()
                        != self._physical.lower()):
                    raise OSError('Input controller changed while opening it')
                identity = os.fstat(fd)
                self._loop.add_reader(fd, self._read_events)
                self._fd, self._path = fd, path
                self._identity = (identity.st_dev, identity.st_ino, identity.st_rdev)
                self._buffer = b''
                self._sync_lost = False
                self._last_problem = None
                logger.info('Headset button listening: %s', path)
                return
            except OSError as exc:
                if fd is not None:
                    os.close(fd)
                problem = str(exc)
                if problem != self._last_problem:
                    logger.warning('Headset button unavailable: %s', problem)
                    self._last_problem = problem

    def _read_events(self):
        try:
            data = os.read(self._fd, INPUT_EVENT.size * 64)
            if not data:
                self._close_device()
                return
            self._consume_events(data)
        except BlockingIOError:
            return
        except OSError as exc:
            logger.info('Headset button disconnected: %s', exc)
            self._close_device()

    def _consume_events(self, data):
        self._buffer += data
        complete = len(self._buffer) // INPUT_EVENT.size * INPUT_EVENT.size
        events, self._buffer = self._buffer[:complete], self._buffer[complete:]
        for _, _, kind, code, value in INPUT_EVENT.iter_unpack(events):
            if kind == 0 and code == 3:  # SYN_DROPPED: ignore until the next report.
                self._sync_lost = True
            if self._sync_lost:
                if kind == 0 and code == 0:
                    self._sync_lost = False
                continue

            # Process volume and mute keys
            if kind == 1:
                if code in VOLUME_KEYS and value in (1, 2):
                    self._on_volume_button(code, value)
                    continue
                if code in MUTE_KEYS and value == 1:
                    self._cmd.spawn(self._toggle_mute(), 'headset_button_mute')
                    continue

            if kind == 1 and value == 1 and code in DOUBLE_KEYS:
                self._on_double_press('avrcp_next')
                continue
            # Some firmware emits two play presses; others emit native Next/BLDN.
            if kind != 1 or value != 1 or code not in WAKE_KEYS:
                continue
            now = time.monotonic()
            if now - self._last_press < 0.06:
                continue
            if (self._pending_single is not None and not self._pending_single.done()
                    and now - self._last_press <= self._double_window):
                self._on_double_press('two_play_presses')
                self._last_press = now
                continue
            self._last_press = now
            logger.info('Headset button pressed: code=%d', code)
            self._pending_single = self._cmd.spawn(self._single_after_delay(), 'headset_single_click')

    async def _single_after_delay(self):
        await asyncio.sleep(self._double_window)
        self._pending_single = None
        if self._profile_task is not None and not self._profile_task.done():
            return
        if self._activation is not None and not self._activation.done():
            return
        self._activation = self._cmd.spawn(self._activate(), 'headset_button_wake')

    def _on_double_press(self, origin):
        from src.utils.headset_profile import music_mode
        if self._pending_single is not None:
            self._pending_single.cancel()
            self._pending_single = None
        now = time.monotonic()
        if now - self._last_double < 1:
            return
        if self._profile_task is not None and not self._profile_task.done():
            return
        if self._activation is not None and not self._activation.done():
            return
        # Returning to HFP is always allowed, including after the song has ended.
        if not music_mode() and not self._is_music_playing():
            logger.info('Headset double-click ignored: no active music session (%s)', origin)
            return
        self._last_double = now
        logger.info('Headset double-click: %s', origin)
        self._profile_task = self._cmd.spawn(self._toggle_profile(), 'headset_profile_switch')

    async def _watch_redial(self):
        """The restricted helper reports only this headset's HFP AT+BLDN command."""
        while self._started:
            writer = None
            try:
                reader, writer = await asyncio.open_unix_connection('/run/xiaozhi-headset/gesture.sock')
                logger.info('Headset HFP double-click listener connected')
                while self._started:
                    line = await reader.readline()
                    if not line:
                        break
                    message = json.loads(line)
                    age = time.monotonic() - message.get('monotonic', 0)
                    if message.get('gesture') == 'hfp_redial' and 0 <= age < 2:
                        self._on_double_press('hfp_redial')
            except (OSError, ValueError):
                pass
            finally:
                if writer is not None:
                    writer.close()
                    with contextlib.suppress(OSError):
                        await writer.wait_closed()
            await asyncio.sleep(2)

    async def _toggle_profile(self):
        from src.utils.headset_profile import A2DP, HFP, music_mode, switch_profile
        try:
            if self._ctx.is_listening():
                await self._cmd.stop_listening()
            if self._ctx.is_speaking():
                await self._cmd.abort_speaking(AbortReason.USER_INTERRUPTION)
            target = HFP if music_mode() else A2DP
            await switch_profile(target)
            # Two notes: music-only mode. One note: microphone restored.
            audio = self.get_dep('audio')
            if audio and audio.codec:
                from src.utils.service_ready import play_chime
                await play_chime(audio.codec, startup=target == A2DP)
            self._cached_volume = None
        except Exception:
            logger.exception('Headset double-click profile switch failed')

    def _is_music_playing(self) -> bool:
        try:
            return bool(self._music_player and self._music_player.is_playing)
        except Exception:
            return False

    def _on_volume_button(self, code: int, value: int):
        from src.utils.headset_profile import music_mode, transition_active
        if music_mode() or transition_active():
            return  # A2DP uses its native absolute/local volume, without a second step.
        now = time.monotonic()
        # Rate-limit repeats (value=2) and bounces
        min_interval = 0.12 if value == 2 else 0.05
        if now - self._last_volume_press < min_interval:
            return
        self._last_volume_press = now

        # If user explicitly configured music-only volume control
        if self._music_only_volume and not self._is_music_playing():
            logger.debug('Headset volume button ignored: music is not playing')
            return

        delta = 5 if code in VOLUME_UP_KEYS else -5
        self._pending_volume_delta += delta

        if self._volume_task is None or self._volume_task.done():
            self._volume_task = self._cmd.spawn(
                self._apply_pending_volume(), 'headset_button_volume'
            )

    async def _apply_pending_volume(self):
        try:
            while self._pending_volume_delta != 0:
                delta = self._pending_volume_delta
                self._pending_volume_delta = 0

                now = time.monotonic()
                if self._cached_volume is None or (now - self._last_vol_sync > 2.0):
                    curr = await self._query_current_volume()
                    if curr is not None:
                        self._cached_volume = curr
                    elif self._cached_volume is None:
                        self._cached_volume = 50

                target = max(0, min(100, self._cached_volume + delta))
                self._cached_volume = target
                self._last_vol_sync = time.monotonic()

                await self._exec_pactl('set-sink-volume', '@DEFAULT_SINK@', f'{target}%')
                if delta > 0:
                    await self._exec_pactl('set-sink-mute', '@DEFAULT_SINK@', '0')

                is_music = self._is_music_playing()
                logger.info(
                    'Headset volume adjusted: %d%% (delta=%+d, music_playing=%s)',
                    target, delta, is_music
                )
        except Exception as exc:
            logger.warning('Failed to apply headset volume: %s', exc)

    async def _query_current_volume(self) -> int | None:
        try:
            out = await self._exec_pactl('get-sink-volume', '@DEFAULT_SINK@')
            if out:
                match = re.search(r'(\d+)%', out)
                if match:
                    return int(match.group(1))
        except Exception as exc:
            logger.debug('Failed to query sink volume: %s', exc)
        return None

    async def _toggle_mute(self):
        try:
            await self._exec_pactl('set-sink-mute', '@DEFAULT_SINK@', 'toggle')
            logger.info('Headset mute toggled')
        except Exception as exc:
            logger.warning('Failed to toggle headset mute: %s', exc)

    async def _exec_pactl(self, *args) -> str:
        proc = await asyncio.create_subprocess_exec(
            '/usr/bin/pactl', *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        try:
            out, err = await asyncio.wait_for(proc.communicate(), 2.0)
            if proc.returncode != 0:
                logger.debug('pactl error: %s', err.decode(errors='replace').strip())
            return out.decode(errors='replace').strip()
        except asyncio.TimeoutError:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()
            raise

    async def _activate(self):
        try:
            from src.utils.headset_profile import HFP, music_mode, switch_profile
            if music_mode():
                await switch_profile(HFP)
            audio = self.get_dep('audio')
            if not audio or not audio.codec:
                return
            if self._ctx.is_speaking():
                await self._cmd.abort_speaking(AbortReason.USER_INTERRUPTION)
                await audio.codec.clear_audio_queue()
            if not self._ctx.is_listening() or not self._ctx.is_audio_channel_opened():
                if not await self._cmd.connect_protocol():
                    logger.warning('Headset button wake failed: protocol did not connect')
                    return
                mode = (ListeningMode.REALTIME
                        if self._ctx.get_config().get_config('AEC_OPTIONS.ENABLED', True)
                        else ListeningMode.AUTO_STOP)
                await self._cmd.start_listening(mode)
            if self._ctx.is_listening() and self._ctx.is_audio_channel_opened():
                from src.utils.service_ready import play_chime
                await play_chime(audio.codec)
                logger.info('Headset button wake ready: listening')
        except Exception:
            logger.exception('Headset button wake failed')

    def _close_device(self):
        if self._fd is not None:
            self._loop.remove_reader(self._fd)
            os.close(self._fd)
        self._fd = self._path = self._identity = None
        self._buffer = b''
        self._sync_lost = False

    async def stop(self):
        self._started = False
        self._close_device()
        for task in (self._watcher, self._activation, self._volume_task,
                     self._pending_single, self._profile_task, self._redial_watcher):
            if task is not None and not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    def register_resources(self, pool):
        pool.register('headset_button', self.stop)
