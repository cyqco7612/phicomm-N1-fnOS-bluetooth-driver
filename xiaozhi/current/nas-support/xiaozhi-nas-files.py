"""Forced-command NAS endpoint: metadata searches and bounded audio reads only."""
import json
import os
import stat
import sys
import time
from pathlib import Path

ROOT = Path('/vol1/1000').resolve()
MUSIC_ROOT = Path('/vol02/1000-0-85c96468/CloudMusic').resolve()
AUDIO = frozenset(('.mp3', '.flac', '.wav', '.m4a', '.aac', '.ogg', '.opus', '.wma', '.aiff', '.ape'))
MAX_AUDIO_BYTES = 100 * 1024 * 1024
SKIP = frozenset(('dockers', 'docker', 'ollama', '@eaDir', '#recycle', '$RECYCLE.BIN', 'node_modules', '__pycache__', '.git'))


def resolve_path(value):
    value = str(value or '/')
    if len(value) > 1024 or '\0' in value:
        raise ValueError('Invalid path')
    if value == str(ROOT) or value.startswith(str(ROOT) + '/'):
        result = Path(value).resolve()
    else:
        result = (ROOT / value.lstrip('/')).resolve()
    if not result.is_relative_to(ROOT):
        raise ValueError('Path is outside the personal NAS directory')
    if any(part.startswith('.') or part in SKIP for part in result.relative_to(ROOT).parts):
        raise ValueError('Private or application directory is excluded')
    return result


def describe(path):
    resolved = path.resolve()
    if not resolved.is_relative_to(ROOT) or path.is_symlink():
        return None
    info = path.stat()
    if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
        return None
    return {'name': path.name, 'path': '/' + str(path.relative_to(ROOT)),
            'type': 'directory' if path.is_dir() else 'file', 'bytes': info.st_size,
            'modified_unix': int(info.st_mtime), 'audio': path.suffix.lower() in AUDIO,
            'audio_ref': 'nas:/' + str(path.relative_to(ROOT)) if path.suffix.lower() in AUDIO else None}


def resolve_music_path(value):
    """Resolve the explicit music: namespace within the CloudMusic library."""
    if len(value) > 1024 or '\0' in value:
        raise ValueError('Invalid music path')
    relative = Path(value.lstrip('/'))
    if any(part.startswith('.') or part in SKIP for part in relative.parts):
        raise ValueError('Private or parent directory is excluded')
    path = (MUSIC_ROOT / relative).resolve()
    if not path.is_relative_to(MUSIC_ROOT):
        raise ValueError('Path is outside the music library')
    return path


def describe_music(path):
    info = path.stat()
    reference = 'music:/' + path.relative_to(MUSIC_ROOT).as_posix()
    return {'name': path.name, 'path': reference, 'type': 'file',
            'bytes': info.st_size, 'modified_unix': int(info.st_mtime),
            'audio': True, 'audio_ref': 'nas:' + reference}


def execute(request):
    action = request.get('action', 'list')
    value = request.get('path', '/')
    music = isinstance(value, str) and value.startswith('music:')
    if music:
        if action not in ('audio_info', 'read_audio'):
            raise ValueError('Music references only allow audio metadata and playback')
        path = resolve_music_path(value[len('music:'):])
    else:
        path = resolve_path(value)
    if action in ('audio_info', 'read_audio'):
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or path.suffix.lower() not in AUDIO:
            raise ValueError('Only supported regular audio files may be read')
        if info.st_size > MAX_AUDIO_BYTES:
            raise ValueError('Audio exceeds the 100 MiB limit')
        if action == 'audio_info':
            return describe_music(path) if music else describe(path)
        with path.open('rb') as source:
            remaining = MAX_AUDIO_BYTES
            while remaining:
                data = source.read(min(1024 * 1024, remaining))
                if not data:
                    break
                sys.stdout.buffer.write(data)
                remaining -= len(data)
        return None
    if action not in ('list', 'search'):
        raise ValueError('Unsupported action')
    if not path.is_dir():
        raise ValueError('A directory is required')
    limit = max(1, min(int(request.get('limit', 15)), 30))
    keyword = str(request.get('keyword', '')).casefold()
    if len(keyword) > 200:
        raise ValueError('Keyword is too long')
    kind = request.get('kind', 'all')
    if kind not in ('all', 'audio'):
        raise ValueError('kind must be all or audio')
    result = []
    scanned = 0
    truncated = False
    deadline = time.monotonic() + 5
    walker = os.walk(path, followlinks=False) if action == 'search' else [(str(path), [], os.listdir(path))]
    for folder, directories, names in walker:
        directories[:] = sorted(d for d in directories if not d.startswith('.') and d not in SKIP
                                 and not (Path(folder) / d).is_symlink())
        for name in sorted(names if action == 'list' else directories + names):
            if name.startswith('.') or name in SKIP:
                continue
            scanned += 1
            if scanned > 20000 or time.monotonic() > deadline:
                truncated = True
                break
            child = Path(folder) / name
            if keyword not in name.casefold() or (kind == 'audio' and child.suffix.lower() not in AUDIO):
                continue
            try:
                item = describe(child)
            except OSError:
                continue
            if item is not None:
                result.append(item)
                if len(result) >= limit:
                    truncated = True
                    break
        if truncated:
            break
    return {'root': 'UN68U personal directory /vol1/1000', 'path': '/' + str(path.relative_to(ROOT)),
            'items': result, 'scanned': scanned, 'truncated': truncated,
            'note': 'Hidden, application and recycle directories are excluded; results are bounded.'}


def main():
    try:
        line = sys.stdin.buffer.readline(8193)
        if len(line) > 8192:
            raise ValueError('Request is too large')
        request = json.loads(line)
        result = execute(request)
        if request.get('action') != 'read_audio':
            print(json.dumps(result, ensure_ascii=False))
    except Exception as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
