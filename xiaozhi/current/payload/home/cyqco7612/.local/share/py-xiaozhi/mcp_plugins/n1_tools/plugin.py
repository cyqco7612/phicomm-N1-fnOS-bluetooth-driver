"""N1 status, microphone selection and scoped NAS/local audio MCP tools."""
import asyncio
import hashlib
import json
import os
import shutil
import time
from pathlib import Path

from src.utils.n1_audio_route import microphone_status, switch_microphone

AUDIO = frozenset(('.mp3', '.flac', '.wav', '.m4a', '.aac', '.ogg', '.opus', '.wma', '.aiff', '.ape'))
MAX_BYTES = 100 * 1024 * 1024
HERE = Path(__file__).resolve().parent


def text(value):
    return json.dumps(value, ensure_ascii=False)


def ssh_arguments():
    config = json.loads((HERE / 'nas.json').read_text())
    return ['/usr/bin/ssh', '-T', '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes',
            '-o', 'StrictHostKeyChecking=yes', '-o', 'ConnectTimeout=5',
            '-o', 'ServerAliveInterval=5', '-o', 'ServerAliveCountMax=1',
            '-o', 'UserKnownHostsFile=' + config['known_hosts'],
            '-i', config['identity_file'], config['user'] + '@' + config['host'], 'nas-files']


async def nas_request(request):
    process = await asyncio.create_subprocess_exec(*ssh_arguments(), stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(process.communicate((text(request) + '\n').encode()), 15)
    except BaseException:
        if process.returncode is None:
            process.kill()
        await process.wait()
        raise
    if process.returncode:
        raise RuntimeError(err.decode(errors='replace').strip() or 'NAS request failed')
    result = json.loads(out)
    if isinstance(result, dict) and result.get('error'):
        raise RuntimeError(result['error'])
    return result


async def download_audio(path, protected=''):
    info = await nas_request({'action': 'audio_info', 'path': path})
    size = int(info['bytes'])
    if size > MAX_BYTES:
        raise ValueError('NAS audio is larger than 100 MiB')
    cache = Path(os.environ['XIAOZHI_DATA_DIR']) / 'cache/n1_nas_audio'
    cache.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(text([info['path'], size, info['modified_unix']]).encode()).hexdigest()
    target = cache / (digest + Path(info['name']).suffix.lower())
    if target.exists() and target.stat().st_size == size:
        target.touch()
        return target, info['name']
    # Bound this plugin's cache, leaving other caches and user files untouched.
    entries = sorted((p for p in cache.iterdir() if p.is_file() and not p.name.endswith('.part')
                      and str(p) != str(protected)),
                     key=lambda p: p.stat().st_mtime)
    total = sum(p.stat().st_size for p in entries)
    while entries and total + size > 300 * 1024 * 1024:
        item = entries.pop(0)
        total -= item.stat().st_size
        item.unlink()
    if shutil.disk_usage(cache).free < size + 64 * 1024 * 1024:
        raise RuntimeError('Not enough free space to cache NAS audio')
    temporary = target.with_suffix(target.suffix + '.part')
    process = await asyncio.create_subprocess_exec(*ssh_arguments(), stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    error_task = asyncio.create_task(process.stderr.read(8192))
    try:
        process.stdin.write((text({'action': 'read_audio', 'path': path}) + '\n').encode())
        await process.stdin.drain()
        process.stdin.close()
        received = 0
        async with asyncio.timeout(75):
            with temporary.open('wb') as output:
                while True:
                    block = await process.stdout.read(256 * 1024)
                    if not block:
                        break
                    received += len(block)
                    if received > MAX_BYTES or received > size:
                        raise RuntimeError('NAS audio changed size or exceeds the limit')
                    output.write(block)
            await process.wait()
        error = await error_task
        if process.returncode or received != size:
            raise RuntimeError(error.decode(errors='replace').strip() or 'Incomplete NAS audio transfer')
        temporary.chmod(0o600)
        temporary.replace(target)
        return target, info['name']
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
        if not error_task.done():
            error_task.cancel()
        temporary.unlink(missing_ok=True)


async def device_status():
    memory = {}
    for line in Path('/proc/meminfo').read_text().splitlines():
        name, value = line.split(':', 1)
        if name in ('MemTotal', 'MemAvailable', 'SwapTotal', 'SwapFree'):
            memory[name] = int(value.split()[0])
    total, available = memory['MemTotal'], memory['MemAvailable']
    temperatures = []
    for entry in Path('/sys/class/thermal').glob('thermal_zone*'):
        try:
            temperatures.append({'sensor': (entry / 'type').read_text().strip(),
                                 'celsius': int((entry / 'temp').read_text()) / 1000})
        except (OSError, ValueError):
            pass
    bluetooth = []
    from src.utils.n1_audio_route import objects
    for card in await objects('cards'):
        props = card.get('properties', {})
        if props.get('device.api') == 'bluez':
            bluetooth.append({'name': props.get('device.description'), 'address': props.get('device.string'),
                'connected': True, 'profile': card.get('active_profile'),
                'codec': props.get('bluetooth.codec'), 'battery': props.get('bluetooth.battery')})
    # Include the paired OpenRun even when its audio card is absent.
    if not bluetooth:
        bluetooth.append({'name': 'OpenRun by Shokz', 'connected': False})
    process = await asyncio.create_subprocess_exec('/usr/bin/bluetoothctl', 'devices', 'Connected',
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        connected, _ = await asyncio.wait_for(process.communicate(), 4)
    except BaseException:
        if process.returncode is None:
            process.kill()
        await process.wait()
        raise
    connected_devices = []
    if process.returncode == 0:
        for line in connected.decode(errors='replace').splitlines():
            parts = line.split(' ', 2)
            if len(parts) == 3 and parts[0] == 'Device':
                connected_devices.append({'address': parts[1], 'name': parts[2]})
    return {'device': 'Phicomm N1', 'temperatures': temperatures,
            'memory_mib': {'total': round(total / 1024, 1), 'available': round(available / 1024, 1),
                           'used_percent': round(100 * (total - available) / total, 1)},
            'swap_mib': {k: round(memory.get(k, 0) / 1024, 1) for k in ('SwapTotal', 'SwapFree')},
            'uptime_seconds': int(float(Path('/proc/uptime').read_text().split()[0])),
            'bluetooth_connected_devices': connected_devices,
            'bluetooth_audio_devices': bluetooth, 'microphone': await microphone_status()}


def register(host):
    player = host.get('music_player')
    play_lock = asyncio.Lock()

    @host.tool('n1_tools.device_status',
               '查询这台斐讯N1的实时CPU温度、内存占用、开机时长、蓝牙耳机连接/电量/音频协议，以及当前麦克风。用户问设备热不热、内存多少、耳机连上没有时调用。')
    async def status(args):
        return text(await device_status())

    @host.tool('n1_tools.microphone_status', '查询小智当前使用USB麦克风还是蓝牙耳机麦克风，以及实际录音路由。')
    async def mic_status(args):
        return text(await microphone_status())

    @host.tool('n1_tools.switch_microphone',
               '切换小智的收音麦克风。target只能是usb（KT或AB17X USB声卡麦克风）或bluetooth（OpenRun蓝牙耳机麦克风）。立即生效并记住选择，不改变当前播放设备。不负责验证外接麦克风是否插好。',
               [{'name': 'target', 'type': 'string'}])
    async def mic_switch(args):
        result = await switch_microphone(args['target'].strip().lower())
        result['message'] = '麦克风已切换，输出仍为OpenRun；选择已保存。'
        return text(result)

    @host.tool('n1_tools.nas_list',
               '列出UN68U飞牛NAS个人目录中的文件和子目录。path为相对/vol1/1000的路径，默认/。仅返回文件名、大小等信息；结果中的audio_ref可交给play_local_audio播放。',
               [{'name': 'path', 'type': 'string', 'default': '/'},
                {'name': 'limit', 'type': 'integer', 'default': 15, 'min': 1, 'max': 30}])
    async def nas_list(args):
        return text(await nas_request({'action': 'list', **args}))

    @host.tool('n1_tools.nas_search',
               '按文件名关键词搜索UN68U飞牛NAS个人目录（/vol1/1000）。不会读取文件内容。path可限定子目录，kind只能为all或audio。空关键词加kind=audio可查音频。搜索有数量/时间上限，truncated表示未查完，可缩小目录继续。播放时使用结果audio_ref。',
               [{'name': 'keyword', 'type': 'string', 'default': ''},
                {'name': 'path', 'type': 'string', 'default': '/'},
                {'name': 'kind', 'type': 'string', 'default': 'all'},
                {'name': 'limit', 'type': 'integer', 'default': 15, 'min': 1, 'max': 30}])
    async def nas_search(args):
        return text(await nas_request({'action': 'search', **args}))

    @host.tool('n1_tools.local_audio_list',
               '按文件名关键词查询N1本机个人目录和小智音乐缓存中的音频文件，返回可播放的audio_ref。不是查询NAS；NAS请用nas_search。',
               [{'name': 'keyword', 'type': 'string', 'default': ''},
                {'name': 'limit', 'type': 'integer', 'default': 15, 'min': 1, 'max': 30}])
    async def local_list(args):
        from src.utils.resource_finder import get_music_cache_dir
        roots = [Path('/vol1/1000'), Path(get_music_cache_dir()),
                 Path(os.environ['XIAOZHI_DATA_DIR']) / 'cache/n1_nas_audio']
        def scan():
            items = []
            count = 0
            deadline = time.monotonic() + 3
            keyword = args['keyword'].casefold()
            for root in roots:
                for folder, directories, files in os.walk(root, followlinks=False):
                    directories[:] = sorted(d for d in directories if not d.startswith('.')
                        and d not in ('node_modules', 'dockers', '__pycache__'))
                    for name in sorted(files):
                        count += 1
                        if count > 10000 or time.monotonic() > deadline:
                            return {'items': items, 'truncated': True}
                        path = Path(folder) / name
                        if path.suffix.lower() not in AUDIO or keyword not in name.casefold():
                            continue
                        try:
                            if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
                                continue
                            items.append({'name': name, 'bytes': path.stat().st_size,
                                          'audio_ref': 'n1:' + str(path)})
                        except OSError:
                            continue
                        if len(items) >= args['limit']:
                            return {'items': items, 'truncated': True}
            return {'items': items, 'truncated': False}
        return text(await asyncio.to_thread(scan))

    @host.tool('n1_tools.play_local_audio',
               '播放已找到的NAS或N1本地音频。reference优先使用nas_list/nas_search返回的audio_ref（如nas:/Music/歌曲.mp3）；N1本地用n1:/vol1/...完整路径。必须先找到具体文件再播放，不要猜路径。支持MP3/FLAC/WAV/M4A/OGG等，单个NAS音频限100MiB，先下载到有限缓存再播放。暂停/继续/停止沿用music_player.pause/resume/stop工具。',
               [{'name': 'reference', 'type': 'string'}])
    async def play_local(args):
        if player is None:
            raise RuntimeError('Music player capability is unavailable')
        async with play_lock:
            reference = args['reference'].strip()
            if reference.startswith('nas:'):
                path, title = await download_audio(reference[4:], protected=player.current_url)
            elif reference.startswith('n1:'):
                path = Path(reference[3:]).resolve()
                from src.utils.resource_finder import get_music_cache_dir
                allowed = [Path('/vol1/1000'), Path(get_music_cache_dir()),
                           Path(os.environ['XIAOZHI_DATA_DIR']) / 'cache/n1_nas_audio']
                if not any(path.is_relative_to(root.resolve()) for root in allowed) or not path.is_file():
                    raise ValueError('N1 audio must be inside the personal or music-cache directories')
                if path.suffix.lower() not in AUDIO:
                    raise ValueError('Unsupported audio file type')
                title = path.name
            else:
                raise ValueError('Use an audio_ref beginning nas: or n1:')
            result = await player.play_local_file(path, title=title)
            if result.get('status') == 'error':
                raise RuntimeError(result.get('message', 'Playback failed'))
            return text(result)
