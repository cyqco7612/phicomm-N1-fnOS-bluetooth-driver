"""Switch the N1 assistant between HFP speech and A2DP listening in place."""
import asyncio
import json
import os
from pathlib import Path
import time

from src.logging import get_logger
from src.utils.n1_audio_route import BLUETOOTH, _switch_lock, objects, pactl

logger = get_logger()
CARD = 'bluez_card.B8_84_11_35_F1_5E'
HFP = 'handsfree_head_unit'
A2DP = 'a2dp_sink'
HOLD = 'xiaozhi_profile_silence'
_transition_until = 0.0
_saved_source = BLUETOOTH
_volumes = {}


def transition_active():
    return time.monotonic() < _transition_until


def music_mode():
    return os.getenv('XIAOZHI_BT_AUDIO_MODE') == 'a2dp'


def _sink(profile):
    return 'bluez_sink.B8_84_11_35_F1_5E.' + profile


async def _own_streams(kind):
    pid = str(os.getpid())
    return [item for item in await objects(kind)
            if item.get('properties', {}).get('application.process.id') == pid]


async def _move(kind, destination):
    streams = await _own_streams(kind)
    if not streams:
        raise RuntimeError('Assistant audio stream is missing: ' + kind)
    command = 'move-source-output' if kind == 'source-outputs' else 'move-sink-input'
    for stream in streams:
        await pactl(command, str(stream['index']), destination)


async def _hold_source():
    source = HOLD + '.monitor'
    if not any(item['name'] == source for item in await objects('sources')):
        await pactl('load-module', 'module-null-sink', 'sink_name=' + HOLD,
                    'rate=16000', 'channels=1', 'channel_map=mono',
                    'sink_properties=device.description=Xiaozhi_Profile_Silence')
    # Silence rather than USB input: the current USB microphone failed its speech test.
    await pactl('set-source-mute', source, '1')
    return source


async def _card():
    for card in await objects('cards'):
        if card['name'] == CARD:
            return card
    raise RuntimeError('OpenRun is disconnected')


async def _wait_device(profile):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if (any(item['name'] == _sink(profile) for item in await objects('sinks'))
                and (profile != HFP or any(item['name'] == BLUETOOTH
                                           for item in await objects('sources')))):
            return
        await asyncio.sleep(.15)
    raise RuntimeError('OpenRun audio profile did not become available')


async def _verify(source, sink):
    sources = {item['index']: item['name'] for item in await objects('sources')}
    sinks = {item['index']: item['name'] for item in await objects('sinks')}
    inputs = await _own_streams('source-outputs')
    outputs = await _own_streams('sink-inputs')
    if not inputs or any(sources.get(item['source']) != source for item in inputs):
        raise RuntimeError('Capture route verification failed')
    if not outputs or any(sinks.get(item['sink']) != sink for item in outputs):
        raise RuntimeError('Playback route verification failed')


def _status(profile, source):
    status = {'profile': profile, 'microphone_enabled': profile == HFP,
              'source': source, 'sink': _sink(profile), 'pid': os.getpid()}
    runtime = Path(os.getenv('XDG_RUNTIME_DIR', '/run/user/1000'))
    temporary = runtime / 'xiaozhi-bluetooth-profile.tmp'
    temporary.write_text(json.dumps(status) + '\n')
    temporary.replace(runtime / 'xiaozhi-bluetooth-profile.json')
    return status


async def switch_profile(target):
    """Keep PortAudio/decoder alive, stage capture on silence, verify, or roll back."""
    global _transition_until, _saved_source
    if target not in (HFP, A2DP):
        raise ValueError('Unsupported headset profile')
    async with _switch_lock:
        card = await _card()
        old_profile = card['active_profile']
        if old_profile not in (HFP, A2DP):
            raise RuntimeError('OpenRun has no active audio profile')
        if target == old_profile:
            return {'profile': target, 'unchanged': True}
        available = card.get('profiles', {}).get(target)
        if not available or available.get('available') is False:
            raise RuntimeError('Requested OpenRun profile is unavailable')
        old_source = os.environ['PULSE_SOURCE']
        old_sink = os.environ['PULSE_SINK']
        old_mode = os.getenv('XIAOZHI_BT_AUDIO_MODE', 'hfp')
        old_default_source = (await pactl('get-default-source')).strip()
        old_default_sink = (await pactl('get-default-sink')).strip()
        for sink in await objects('sinks'):
            if sink['name'] == old_sink:
                values = [channel['value_percent'] for channel in sink['volume'].values()]
                volume = round(sum(int(v.strip('%')) for v in values) / len(values))
                _volumes[old_profile] = (min(volume, 100), sink['mute'])
                break
        if old_profile == HFP:
            _saved_source = old_source
        _transition_until = time.monotonic() + 45
        os.environ['XIAOZHI_BT_AUDIO_MODE'] = 'switching'
        try:
            hold = await _hold_source()
            # Release the Bluetooth microphone before A2DP; never send its monitor audio.
            await pactl('set-default-source', hold)
            await _move('source-outputs', hold)
            await pactl('set-card-profile', CARD, target)
            await _wait_device(target)
            sink = _sink(target)
            volume, muted = _volumes.get(target, (min(_volumes.get(old_profile, (60, False))[0], 70), False))
            await pactl('set-sink-volume', sink, str(volume) + '%')
            await pactl('set-sink-mute', sink, str(int(muted)))
            await pactl('set-default-sink', sink)
            await _move('sink-inputs', sink)
            source = hold
            if target == HFP:
                sources = {item['name'] for item in await objects('sources')}
                source = _saved_source if _saved_source in sources else BLUETOOTH
                await pactl('set-source-mute', source, '0')
                await pactl('set-default-source', source)
                await _move('source-outputs', source)
            await _verify(source, sink)
            os.environ['PULSE_SOURCE'] = source
            os.environ['PULSE_SINK'] = sink
            os.environ['XIAOZHI_BT_AUDIO_MODE'] = 'a2dp' if target == A2DP else 'hfp'
            status = _status(target, source)
            logger.info('Headset profile switched: %s; source=%s; sink=%s', target, source, sink)
            return status
        except BaseException:
            logger.exception('Headset profile switch failed; restoring %s', old_profile)
            try:
                await pactl('set-card-profile', CARD, old_profile)
                await _wait_device(old_profile)
                await pactl('set-default-source', old_default_source)
                await pactl('set-default-sink', old_default_sink)
                await _move('source-outputs', old_source)
                await _move('sink-inputs', old_sink)
                os.environ['PULSE_SOURCE'] = old_source
                os.environ['PULSE_SINK'] = old_sink
                os.environ['XIAOZHI_BT_AUDIO_MODE'] = old_mode
            except Exception:
                # The existing watchdog restarts into HFP if clean rollback is impossible.
                logger.exception('Headset profile rollback failed')
            raise
        finally:
            _transition_until = 0.0
