#!/bin/sh
# Historical command from 2026-10-19; review paths and user before any replay.
python3 - <<'PY'
import datetime,json,os,pathlib,pwd,subprocess
user=pwd.getpwnam('cyqco7612')
home=pathlib.Path(user.pw_dir)
assert str(home)=='/home/admin'
backup=pathlib.Path('/var/backups')/('codex-n1-audio-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
backup.mkdir(mode=0o700)
state={'home_existed':home.exists(),'home':str(home),'user':user.pw_name}
state['linger_before']=subprocess.run(['loginctl','show-user',user.pw_name,'-p','Linger','--value'],capture_output=True,text=True).stdout.strip()
if not home.exists():
 home.mkdir(mode=0o700,parents=True)
 os.chown(home,user.pw_uid,user.pw_gid)
for path in [home/'.config',home/'.config/pulse']:
 if not path.exists():
  path.mkdir(mode=0o700)
  os.chown(path,user.pw_uid,user.pw_gid)
config=home/'.config/pulse/daemon.conf'
state['daemon_conf_existed']=config.exists()
old=config.read_text() if config.exists() else ''
(backup/'daemon.conf.before').write_text(old)
if not any(line.strip()=='exit-idle-time = -1' for line in old.splitlines()):
 config.write_text(old.rstrip()+'\n# Keep Bluetooth audio available on the headless N1.\nexit-idle-time = -1\n')
 os.chown(config,user.pw_uid,user.pw_gid)
 config.chmod(0o600)
(backup/'state.json').write_text(json.dumps(state,indent=2)+'\n')
print('BACKUP='+str(backup))
print('HOME='+str(home))
PY
loginctl enable-linger cyqco7612
runuser -u cyqco7612 -- env XDG_RUNTIME_DIR=/run/user/1000 systemctl --user reset-failed pulseaudio.service pulseaudio.socket
runuser -u cyqco7612 -- env XDG_RUNTIME_DIR=/run/user/1000 systemctl --user enable --now pulseaudio.socket pulseaudio.service
printf '\n=== audio server ===\n'
runuser -u cyqco7612 -- env XDG_RUNTIME_DIR=/run/user/1000 pactl info
printf '\n=== Bluetooth connection ===\n'
timeout 22s bluetoothctl --timeout 20 connect B8:84:11:35:F1:5E
printf '\n=== state ===\n'
bluetoothctl info B8:84:11:35:F1:5E | grep -E 'Name|Paired|Trusted|Connected'
runuser -u cyqco7612 -- env XDG_RUNTIME_DIR=/run/user/1000 pactl list short cards
runuser -u cyqco7612 -- env XDG_RUNTIME_DIR=/run/user/1000 pactl list short sinks
