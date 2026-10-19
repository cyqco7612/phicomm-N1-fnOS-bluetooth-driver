#!/usr/bin/env python3
"""Restore a backup created by install.py; no automatic reboot."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


def main():
    if os.geteuid() != 0 or len(sys.argv) != 2:
        raise SystemExit('Usage: sudo python3 scripts/rollback.py /var/backups/phicomm-n1-bluetooth-TIMESTAMP')
    backup = Path(sys.argv[1]).resolve()
    if backup.parent != Path('/var/backups') or not backup.name.startswith('phicomm-n1-bluetooth-'):
        raise SystemExit('Expected an installation backup under /var/backups.')
    state = json.loads((backup / 'state.json').read_text())
    target = Path(state['target'])
    expected = Path('/boot/dtb/amlogic/meson-gxl-s905d-phicomm-n1-codex-bt.dtb')
    if target != expected:
        raise SystemExit('Unexpected target in backup metadata.')
    source_config = backup / 'fnEnv.txt'
    if not source_config.is_file():
        raise SystemExit('The original boot configuration is missing.')
    shutil.copyfile(source_config, Path('/boot/fnEnv.txt'))
    if state['target_existed']:
        shutil.copyfile(backup / 'target-before.dtb', target)
    elif target.exists():
        target.unlink()
    firmware = Path('/lib/firmware/brcm/BCM4345C0.hcd')
    if state['firmware_created'] and firmware.exists():
        if hashlib.sha256(firmware.read_bytes()).hexdigest() == '47c3eedb747addf7c0b7e34db9281a100643579c1ba1f05101474f8ef0ad00b8':
            firmware.unlink()
    subprocess.check_call(['sync'])
    print('Original boot configuration restored. Reboot to apply.')


if __name__ == '__main__':
    main()
