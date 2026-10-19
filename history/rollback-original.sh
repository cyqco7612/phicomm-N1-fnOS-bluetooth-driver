#!/bin/sh
set -eu
cp -- /var/backups/codex-n1-bt-20261019-221913/fnEnv.txt /boot/fnEnv.txt
sync
echo "Original boot configuration restored; reboot to apply."
