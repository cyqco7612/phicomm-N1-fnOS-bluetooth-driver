"""Resolve this KT USB card and prepare duplex audio without a Bluetooth headset."""
import asyncio
import json
import os
import time

from src.utils.n1_audio_route import objects, pactl

PROFILE = 'output:analog-stereo+input:mono-fallback'
SERIAL = 'KTMicro_KT_USB_Audio_2021-06-07-0000-0000-0000-'


def is_kt_card(card):
    props = card.get('properties', {})
    return (props.get('device.vendor.id') == '12d1'
            and props.get('device.product.id') == '0010'
            and props.get('device.serial') == SERIAL)


async def ensure_kt_audio():
    deadline = time.monotonic() + 20
    card = None
    while time.monotonic() < deadline:
        card = next((item for item in await objects('cards') if is_kt_card(item)), None)
        if card:
            break
        await asyncio.sleep(.5)
    if not card:
        raise RuntimeError('KT USB headset is unavailable; check USB connection and sound permissions')
    if card['active_profile'] != PROFILE:
        if PROFILE not in card.get('profiles', {}):
            raise RuntimeError('KT USB headset has no duplex profile')
        await pactl('set-card-profile', card['name'], PROFILE)
    # PulseAudio 16.1 JSON does not expose a card field on sinks/sources.
    owner = str(card['owner_module'])
    while time.monotonic() < deadline:
        sources = [item for item in await objects('sources')
                   if str(item.get('owner_module')) == owner and not item['name'].endswith('.monitor')]
        sinks = [item for item in await objects('sinks') if str(item.get('owner_module')) == owner]
        if sources and sinks:
            break
        await asyncio.sleep(.2)
    else:
        raise RuntimeError('KT USB input/output did not appear')
    source, sink = sources[0]['name'], sinks[0]['name']
    await pactl('set-default-source', source)
    await pactl('set-default-sink', sink)
    await pactl('set-source-mute', source, '0')
    await pactl('set-sink-mute', sink, '0')
    os.environ['PULSE_SOURCE'] = source
    os.environ['PULSE_SINK'] = sink
    # The audio sender permits normal capture in this mode; it only suppresses A2DP.
    os.environ['XIAOZHI_BT_AUDIO_MODE'] = 'hfp'
    return {'source': source, 'sink': sink, 'device': 'KT USB Audio'}


if __name__ == '__main__':
    print(json.dumps(asyncio.run(ensure_kt_audio())))
