"""Readiness notification and brief audio cues for a headless voice service."""
import asyncio
import json
import os
import socket
import time
from pathlib import Path

from src.logging import get_logger

logger = get_logger()


async def watch_headset(container):
    """Restart cleanly if PulseAudio loses the required headset or its streams."""
    from src.utils.headset_profile import transition_active
    failures = 0
    while container.tasks.running:
        await asyncio.sleep(3)
        if container._shutting_down:
            return
        if transition_active():
            failures = 0
            continue
        expected_sink = os.environ['PULSE_SINK']
        expected_source = os.environ['PULSE_SOURCE']
        problem = None
        process = None
        try:
            process = await asyncio.create_subprocess_exec(
                '/usr/bin/pactl', '--format=json', 'list',
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            raw, _ = await asyncio.wait_for(process.communicate(), 4)
            if process.returncode:
                raise RuntimeError('PulseAudio is unavailable')
            data = json.loads(raw)
            sources = {item['name']: item['index'] for item in data['sources']}
            sinks = {item['name']: item['index'] for item in data['sinks']}
            if expected_source not in sources or expected_sink not in sinks:
                raise RuntimeError('Required headset audio device is disconnected')
            pid = str(os.getpid())
            inputs = [item for item in data['source_outputs']
                      if item.get('properties', {}).get('application.process.id') == pid]
            outputs = [item for item in data['sink_inputs']
                       if item.get('properties', {}).get('application.process.id') == pid]
            if not any(item['source'] == sources[expected_source] for item in inputs):
                raise RuntimeError('Capture stream no longer uses the headset microphone')
            if not any(item['sink'] == sinks[expected_sink] for item in outputs):
                raise RuntimeError('Playback stream no longer uses the headset speaker')
            manager = container.plugins.get_plugin('audio').codec.stream_manager
            if not (manager.input_stream.active and manager.output_stream.active):
                raise RuntimeError('A required audio stream has stopped')
        except asyncio.TimeoutError:
            if process and process.returncode is None:
                process.kill()
                await process.wait()
            problem = 'PulseAudio health query timed out'
        except Exception as exc:
            problem = str(exc)
        if transition_active():
            failures = 0
            continue
        if not problem:
            failures = 0
            continue
        failures += 1
        if failures < 2:
            continue
        logger.warning('Headset audio unavailable; restarting for clean reconnect: %s', problem)
        container.tasks.request_shutdown()
        return


async def play_chime(codec, *, startup=False):
    import numpy as np
    from src.constants.constants import AudioConfig

    rate = AudioConfig.OUTPUT_SAMPLE_RATE
    notes = (660, 880) if startup else (880,)
    pieces = []
    for frequency in notes:
        t = np.arange(int(rate * 0.12), dtype=np.float32) / rate
        envelope = np.minimum(1.0, t / 0.01) * np.minimum(1.0, (0.12 - t) / 0.01)
        pieces.append((0.12 * np.sin(2 * np.pi * frequency * t) * envelope).astype(np.float32))
        pieces.append(np.zeros(int(rate * 0.08), dtype=np.float32))
    await codec.write_pcm_direct(np.concatenate(pieces))
    await asyncio.sleep(0.2 * len(notes))


async def announce_service_ready(container):
    address = os.getenv("NOTIFY_SOCKET")
    enabled_chime = os.getenv("XIAOZHI_READY_CHIME") == "1"
    if not address and not enabled_chime:
        return
    audio = container.plugins.get_plugin("audio")
    wake = container.plugins.get_plugin("wake_word")
    if not audio or audio.failed or not audio.codec:
        raise RuntimeError("Audio is not ready")
    if container.config.get_config("WAKE_WORD_OPTIONS.USE_WAKE_WORD", False):
        if not wake or not wake.detector or not wake.detector._running:
            raise RuntimeError("Wake-word detector is not ready")
    if enabled_chime:
        await play_chime(audio.codec, startup=True)
    logger.info("Voice service ready: audio streams and wake-word detection initialized")
    runtime = os.getenv("XDG_RUNTIME_DIR")
    if runtime:
        status = {"ready": True, "pid": os.getpid(), "monotonic_seconds": time.monotonic(),
                  "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip()}
        path = Path(runtime) / "xiaozhi-ready.json"
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(status) + "\n")
        temporary.replace(path)
    if address:
        if address.startswith("@"):
            address = "\0" + address[1:]
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as connection:
            connection.connect(address)
            connection.sendall(b"READY=1\nSTATUS=Ready: configured audio and wake word initialized")
    if os.getenv('XIAOZHI_REQUIRE_HEADSET') == '1':
        container.tasks.spawn(watch_headset(container), name='headset_audio_health')
