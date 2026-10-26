"""Wake from the verified KT USB headset KEY_PLAYPAUSE event."""
import asyncio
import json
import os
import sys
import time

from src.logging import get_logger
from src.plugins.headset_button import HeadsetButtonPlugin, INPUT_EVENT
from src.utils.n1_audio_route import pactl

logger = get_logger()


class UsbHeadsetButtonPlugin(HeadsetButtonPlugin):
    name = 'usb_headset_button'

    def __init__(self):
        super().__init__()
        self._device_name = 'KTMicro KT USB Audio Consumer Control'
        self._physical = ''
        self._music_only_volume = False

    def _matches_device(self, entry):
        try:
            device = entry / 'device'
            return ((device / 'name').read_text().strip() == self._device_name
                    and (device / 'id/bustype').read_text().strip() == '0003'
                    and (device / 'id/vendor').read_text().strip() == '12d1'
                    and (device / 'id/product').read_text().strip() == '0010'
                    and (device / 'uniq').read_text().strip() == '2021-06-07-0000-0000-0000-')
        except OSError:
            return False

    async def start(self):
        if sys.platform != 'linux' or os.getenv('XIAOZHI_USB_HEADSET_BUTTON') != '1':
            return
        self._loop = asyncio.get_running_loop()
        self._started = True
        self._scan_device()
        self._watcher = self._cmd.spawn(self._watch_devices(), 'usb_headset_button_devices')
        logger.info('USB headset buttons enabled: wake=164; volume=114/115')

    def _consume_events(self, data):
        self._buffer += data
        complete = len(self._buffer) // INPUT_EVENT.size * INPUT_EVENT.size
        events, self._buffer = self._buffer[:complete], self._buffer[complete:]
        for _, _, kind, code, value in INPUT_EVENT.iter_unpack(events):
            if kind == 0 and code == 3:
                self._sync_lost = True
            if self._sync_lost:
                if kind == 0 and code == 0:
                    self._sync_lost = False
                continue
            if kind == 1 and code in (114, 115) and value in (1, 2):
                self._on_volume_button(code, value)
                continue
            # The answer button ignores releases and repeats.
            if kind != 1 or code != 164 or value != 1:
                continue
            now = time.monotonic()
            if now - self._last_press < .8:
                continue
            if self._activation is not None and not self._activation.done():
                continue
            self._last_press = now
            logger.info('USB headset answer button pressed: code=164')
            self._activation = self._cmd.spawn(self._activate(), 'usb_headset_button_wake')

    async def _apply_pending_volume(self):
        try:
            while self._pending_volume_delta:
                delta = self._pending_volume_delta
                self._pending_volume_delta = 0
                sink = os.getenv('PULSE_SINK', '')
                if not sink.startswith('alsa_output.usb-KTMicro_KT_USB_Audio_'):
                    raise RuntimeError('Configured playback device is not the KT USB headset')
                # Read every batch so a voice volume command cannot leave a stale cache.
                sinks = json.loads(await pactl('--format=json', 'list', 'sinks'))
                current = next(item for item in sinks if item['name'] == sink)
                channels = [int(item['value_percent'].strip('%'))
                            for item in current['volume'].values()]
                target = max(0, min(100, round(sum(channels) / len(channels)) + delta))
                await pactl('set-sink-volume', sink, f'{target}%')
                if delta > 0:
                    await pactl('set-sink-mute', sink, '0')
                logger.info('USB headset playback volume: %d%% (delta=%+d)', target, delta)
        except Exception:
            self._pending_volume_delta = 0
            logger.exception('USB headset volume adjustment failed')

    def register_resources(self, pool):
        pool.register('usb_headset_button', self.stop)
