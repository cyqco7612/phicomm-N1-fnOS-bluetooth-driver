#!/usr/bin/env python3
"""Restore the verified N1 DTB; preserve the existing boot configuration."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess

ROOT = Path(__file__).resolve().parent.parent
NAME = 'meson-gxl-s905d-phicomm-n1-codex-bt.dtb'
FIXED_SHA = '66bcc1a000cb23b51410c57456a30daba4c499cf84cb9287262b953f44ff217e'
KNOWN_SHA = {
    FIXED_SHA,
    '42085d645d0ed9f363ade1dd46adca747b75c88a82a41eb4c4bdec38ebde8144',
    'd873a151a9c33afa917259f83d9e425d61235e87aefdf3d37dfc06333ccdbb21',
}


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    require(os.geteuid() == 0, 'Run with sudo/root.')
    require(platform.machine() == 'aarch64', 'Only the N1 aarch64 installation is supported.')
    require(platform.release() == '6.18.18-trim', 'This backup targets kernel 6.18.18-trim.')
    model = Path('/proc/device-tree/model').read_bytes().rstrip(b'\0').decode()
    require(model == 'Phicomm N1', 'Device model does not match Phicomm N1.')
    source = ROOT / 'dtb' / NAME
    require(sha(source) == FIXED_SHA, 'The repair DTB failed its checksum check.')
    config = Path('/boot/fnEnv.txt')
    previous = config.read_bytes()
    text = previous.decode()
    lines = text.splitlines(keepends=True)
    entries = [line for line in lines if line.startswith('fdtfile=')]
    require(len(entries) == 1, 'Expected exactly one fdtfile entry in /boot/fnEnv.txt.')
    original_name = entries[0].strip().split('=', 1)[1]
    active_dtb = (Path('/boot/dtb') / original_name).resolve()
    require(active_dtb.is_relative_to(Path('/boot/dtb').resolve()), 'Unexpected DTB path.')
    require(sha(active_dtb) in KNOWN_SHA, 'The active DTB differs from the verified backup.')
    target = Path('/boot/dtb/amlogic') / NAME
    if active_dtb == target and sha(target) == FIXED_SHA:
        print('The verified Bluetooth DTB is already configured; no files changed.')
        return
    backup = Path('/var/backups') / ('phicomm-n1-bluetooth-' + datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
    backup.mkdir(mode=0o700)
    shutil.copy2(config, backup / 'fnEnv.txt')
    shutil.copy2(active_dtb, backup / 'active-before.dtb')
    state = {'target': str(target), 'target_existed': target.exists(), 'firmware_created': False}
    if target.exists():
        shutil.copy2(target, backup / 'target-before.dtb')
    firmware = Path('/lib/firmware/brcm/BCM4345C0.hcd')
    if not firmware.exists():
        firmware_source = ROOT / 'firmware/brcm/BCM4345C0.hcd'
        require(sha(firmware_source) == '47c3eedb747addf7c0b7e34db9281a100643579c1ba1f05101474f8ef0ad00b8', 'Firmware checksum failed.')
        state['firmware_created'] = True
    (backup / 'state.json').write_text(json.dumps(state, indent=2) + '\n')
    if state['firmware_created']:
        firmware.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(firmware_source, firmware)
        firmware.chmod(0o644)
    shutil.copyfile(source, target)
    require(sha(target) == FIXED_SHA, 'Copied DTB did not match the source.')
    require(config.read_bytes() == previous, 'Boot configuration changed during installation.')
    updated = ''.join('fdtfile=amlogic/' + NAME + '\n' if line.startswith('fdtfile=') else line for line in lines)
    temporary = config.with_name('fnEnv.txt.n1-bt-tmp')
    temporary.write_text(updated)
    temporary.replace(config)
    subprocess.check_call(['sync'])
    print('Installed:', target)
    print('BACKUP:', backup)
    print('Reboot to apply. This script does not reboot the device automatically.')


if __name__ == '__main__':
    main()
