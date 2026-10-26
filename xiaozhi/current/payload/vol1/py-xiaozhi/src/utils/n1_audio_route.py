"""Persisted input selection and PulseAudio routing for the N1 voice service."""
import asyncio
import json
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)
BLUETOOTH = 'bluez_source.B8_84_11_35_F1_5E.handsfree_head_unit'
USB = 'xiaozhi_usb_mic'


def state_path():
    data = os.getenv('XIAOZHI_DATA_DIR', '/home/cyqco7612/.local/share/py-xiaozhi')
    return Path(data) / 'config/n1_audio_route.json'


async def pactl(*args):
    process = await asyncio.create_subprocess_exec('/usr/bin/pactl', *args,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(process.communicate(), 8)
    except BaseException:
        if process.returncode is None:
            process.kill()
        await process.wait()
        raise
    if process.returncode:
        raise RuntimeError(err.decode(errors='replace').strip() or 'PulseAudio command failed')
    return out.decode()


async def objects(kind):
    return json.loads(await pactl('--format=json', 'list', kind))


def usb_source(sources):
    for source in sources:
        props = source.get('properties', {})
        supported = ('AB17X' in str(props)
                     or (props.get('device.vendor.id') == '12d1'
                         and props.get('device.product.id') == '0010'))
        if (source['name'] == USB or (supported
                and not source.get('monitor_source') and not source['name'].endswith('.monitor'))):
            return source['name']
    return None


async def ensure_usb_source():
    existing = usb_source(await objects('sources'))
    if existing:
        return existing
    card = None
    for entry in Path('/proc/asound').glob('card[0-9]*'):
        try:
            if (entry / 'usbid').read_text().strip().lower() == '001f:0b23':
                card = int(entry.name[4:])
                break
        except OSError:
            continue
    if card is None:
        raise RuntimeError('AB17X USB sound card is disconnected')
    try:
        await pactl('load-module', 'module-alsa-source', f'device=plughw:{card},0',
                    'source_name=' + USB, 'rate=48000', 'channels=2', 'format=s16le')
    except RuntimeError:
        # udev may have created the source while the module was being loaded.
        existing = usb_source(await objects('sources'))
        if existing:
            return existing
        raise
    existing = usb_source(await objects('sources'))
    if not existing:
        raise RuntimeError('USB microphone source was not created')
    return existing


async def initialize_audio_route():
    if os.getenv('XIAOZHI_USB_AUDIO') == '1':
        from src.utils.usb_audio_route import ensure_kt_audio
        route = await ensure_kt_audio()
        logger.info('N1 USB startup route: %s', route)
        return
    selected = 'bluetooth'
    try:
        selected = json.loads(state_path().read_text()).get('selected', 'bluetooth')
    except (OSError, ValueError):
        pass
    if selected == 'usb':
        try:
            source = await ensure_usb_source()
        except Exception as exc:
            logger.warning('USB input unavailable; falling back to Bluetooth: %s', exc)
            source = BLUETOOTH
    else:
        source = BLUETOOTH
    os.environ['PULSE_SOURCE'] = source
    await pactl('set-source-mute', source, '0')
    logger.info('N1 microphone startup source: %s', source)


async def microphone_status():
    sources = await objects('sources')
    streams = [item for item in await objects('source-outputs')
               if item.get('properties', {}).get('application.process.id') == str(os.getpid())]
    indices = {item['index']: item['name'] for item in sources}
    return {'selected_source': os.getenv('PULSE_SOURCE', BLUETOOTH),
            'actual_sources': [indices.get(item['source'], str(item['source'])) for item in streams],
            'bluetooth_available': any(item['name'] == BLUETOOTH for item in sources),
            'usb_available': usb_source(sources) is not None,
            'playback_sink': os.getenv('PULSE_SINK', ''),
            'note': 'Microphone selection does not change the current playback device.'}


_switch_lock = asyncio.Lock()


async def switch_microphone(selected):
    if selected not in ('usb', 'bluetooth'):
        raise ValueError('target must be usb or bluetooth')
    async with _switch_lock:
        if os.getenv('XIAOZHI_BT_AUDIO_MODE', 'hfp') != 'hfp':
            raise RuntimeError('Double-click the headset button to restore HFP before switching microphones')
        source = await ensure_usb_source() if selected == 'usb' else BLUETOOTH
        sources = await objects('sources')
        if not any(item['name'] == source for item in sources):
            raise RuntimeError('Requested microphone is unavailable')
        streams = [item for item in await objects('source-outputs')
                   if item.get('properties', {}).get('application.process.id') == str(os.getpid())]
        if not streams:
            raise RuntimeError('The assistant capture stream is not running')
        old = os.getenv('PULSE_SOURCE', BLUETOOTH)
        await pactl('set-source-mute', source, '0')
        try:
            for stream in streams:
                await pactl('move-source-output', str(stream['index']), source)
            # Update the health check expectation only after routing succeeds.
            os.environ['PULSE_SOURCE'] = source
            status = await microphone_status()
            if not status['actual_sources'] or any(s != source for s in status['actual_sources']):
                raise RuntimeError('Microphone route verification failed')
            path = state_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix('.tmp')
            temporary.write_text(json.dumps({'selected': selected}) + '\n')
            temporary.chmod(0o600)
            temporary.replace(path)
        except BaseException:
            os.environ['PULSE_SOURCE'] = old
            for stream in streams:
                try:
                    await pactl('move-source-output', str(stream['index']), old)
                except Exception:
                    logger.exception('Failed to restore microphone route')
            raise
        logger.info('N1 microphone switched: %s', source)
        return status
