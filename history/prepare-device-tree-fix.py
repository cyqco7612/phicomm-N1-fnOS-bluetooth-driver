"""Run on the N1 as root after verifying its GPIO and DT phandle mappings."""
import datetime
import hashlib
import pathlib
import shutil
import subprocess


def run(*args):
    return subprocess.check_output(args, text=True).strip()


boot = pathlib.Path('/boot')
old_name = 'amlogic/meson-gxl-s905d-phicomm-n1.dtb'
new_name = 'amlogic/meson-gxl-s905d-phicomm-n1-codex-bt.dtb'
old_dtb = boot / 'dtb' / old_name
new_dtb = boot / 'dtb' / new_name
config = boot / 'fnEnv.txt'
old_config = config.read_text()
assert old_config.count('fdtfile=' + old_name + '\n') == 1
assert not new_dtb.exists(), 'Do not overwrite a previous repair image'
backup = pathlib.Path('/var/backups') / ('codex-n1-bt-' + datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
backup.mkdir(mode=0o700)
shutil.copy2(config, backup / 'fnEnv.txt')
shutil.copy2(old_dtb, backup / old_dtb.name)
shutil.copy2(old_dtb.with_name(old_dtb.name + '.bak-bt'), backup / 'pre-muse.dtb')
subprocess.check_call(['dtc', '-q', '-I', 'fs', '-O', 'dtb', '-o', str(backup / 'running-before.dtb'), '/sys/firmware/devicetree/base'])

def get(node, prop):
    return run('fdtget', '-t', 'x', str(old_dtb), node, prop)


pinctrl = '/soc/bus@c8834000/pinctrl@4b0'
assert get(pinctrl + '/bank@4b0', 'phandle') == '20'
assert get(pinctrl + '/uart_a', 'phandle') == '100'
assert get(pinctrl + '/uart_a_cts_rts', 'phandle') == '101'
assert get('/wifi32k', 'phandle') == '3b'
gpio_header = pathlib.Path('/usr/src/linux-headers-' + run('uname', '-r') + '/include/dt-bindings/gpio/meson-gxl-gpio.h').read_text()
assert '#define\tGPIOX_17\t96' in gpio_header
shutil.copy2(old_dtb, new_dtb)

def put(node, prop, kind=None, *values):
    args = ['fdtput']
    if kind:
        args += ['-t', kind]
    subprocess.check_call(args + [str(new_dtb), node, prop, *map(str, values)])


uart = '/soc/bus@c1100000/serial@84c0'
bt = uart + '/bluetooth'
put(uart, 'status', 's', 'okay')
put(uart, 'pinctrl-0', 'x', '100', '101')
put(uart, 'pinctrl-names', 's', 'default')
put(uart, 'uart-has-rtscts')
subprocess.check_call(['fdtput', '-c', str(new_dtb), bt])
put(bt, 'compatible', 's', 'brcm,bcm43438-bt')
put(bt, 'shutdown-gpios', 'x', '20', '60', '0')  # GPIOX_17 = 96 = 0x60
put(bt, 'clocks', 'x', '3b')
put(bt, 'clock-names', 's', 'lpo')
put(bt, 'max-speed', 'u', 2000000)
assert run('fdtget', '-t', 'x', str(new_dtb), bt, 'shutdown-gpios') == '20 60 0'
subprocess.check_call(['dtc', '-q', '-I', 'dtb', '-O', 'dts', '-o', str(backup / 'fixed.dts'), str(new_dtb)])
shutil.copy2(new_dtb, backup / new_dtb.name)
(backup / 'rollback.sh').write_text('#!/bin/sh\nset -eu\ncp -- ' + str(backup / 'fnEnv.txt') + ' /boot/fnEnv.txt\nsync\necho "Original boot configuration restored; reboot to apply."\n')
(backup / 'rollback.sh').chmod(0o700)
assert config.read_text() == old_config, 'Boot configuration changed during preparation'
temp_config = boot / 'fnEnv.txt.codex-tmp'
temp_config.write_text(old_config.replace('fdtfile=' + old_name + '\n', 'fdtfile=' + new_name + '\n'))
temp_config.replace(config)
subprocess.check_call(['sync'])
print('BACKUP=' + str(backup))
print('NEW_DTB=' + str(new_dtb))
print('GPIOX_17=96 (0x60), GPIO controller=0x20')
print('DTB_SHA256=' + hashlib.sha256(new_dtb.read_bytes()).hexdigest())
print('Boot configuration:\n' + config.read_text())
