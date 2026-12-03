#!/usr/bin/env python3
"""Lock/sleep/display hooks preserve the selected system power profile."""
import os
import fcntl
import json
from pathlib import Path
import subprocess
import sys
import time
import psutil
import power_profiles
ROOT=Path(__file__).resolve().parent.parent


def locked():
    signature=os.environ.get('HYPRLAND_INSTANCE_SIGNATURE')
    for process in psutil.process_iter(['name','uids']):
        try:
            if process.info['name']=='hyprlock' and process.info['uids'].real==os.getuid() and process.environ().get('HYPRLAND_INSTANCE_SIGNATURE')==signature:return True
        except psutil.Error:pass
    return False


def checkpoint():
    profile,_,_=power_profiles.exchange()
    if profile in power_profiles.PROFILES:power_profiles.remember(profile)


def best_effort(action):
    try:action()
    except Exception as exc:print('g8d power: '+str(exc),file=sys.stderr)


def trace(method,*args,**kwargs):
    try:import sleep_trace
    except ImportError:return
    getattr(sleep_trace,method)(*args,**kwargs)


def output_state():
    result=subprocess.run(['hyprctl','-j','monitors','all'],check=True,capture_output=True,text=True,timeout=3)
    monitors=[m for m in json.loads(result.stdout) if not m.get('disabled',False)]
    if not monitors or any(m.get('width',0)<=0 or m.get('height',0)<=0 for m in monitors):return None
    return tuple(sorted((m['name'],m['width'],m['height'],m.get('scale',1)) for m in monitors))


def wait_for_outputs(attempts=12):
    time.sleep(2)
    previous=None
    for _ in range(attempts):
        try:current=output_state()
        except (OSError,ValueError,subprocess.SubprocessError):current=None
        if current is not None and current==previous:return True
        previous=current
        time.sleep(.5)
    return False


def wake_outputs():
    subprocess.run(['hyprctl','dispatch','hl.dsp.dpms({action="enable"})'],check=True,timeout=5)



def repair_waybar():
    """A living Waybar can lose one layer during output hotplug on resume."""
    import waybar_compat
    runtime=os.environ.get('XDG_RUNTIME_DIR')
    if not runtime:return
    with (Path(runtime)/'g8d-waybar-recovery.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return
        time.sleep(2)
        def read(kind):
            result=subprocess.run(['hyprctl','-j',*kind],check=True,capture_output=True,text=True,timeout=3)
            return json.loads(result.stdout)
        monitors=read(['monitors','all']);layers=read(['layers'])
        config=json.loads((ROOT/'waybar.json').read_text())
        for process in psutil.process_iter(['name']):
            try:
                if process.info['name']!='waybar':continue
                env=process.environ()
                if env.get('G8D_WAYBAR_CONFIG')!=str(ROOT/'waybar.json') or env.get('G8D_REAL_HYPRLAND_INSTANCE_SIGNATURE')!=os.environ.get('HYPRLAND_INSTANCE_SIGNATURE'):continue
                missing=waybar_compat.missing_outputs(monitors,layers,process.pid,config)
                if missing:
                    best_effort(lambda:trace('record','waybar_missing_outputs',outputs=missing,pid=process.pid))
                    waybar_compat.reload_process(process)
                    time.sleep(2)
                    remaining=waybar_compat.missing_outputs(read(['monitors','all']),read(['layers']),process.pid,config)
                    best_effort(lambda:trace('record','waybar_recovery_finished',missing=remaining,pid=process.pid))
            except psutil.Error:continue



def suspend_session(manual=False):
    runtime=Path(os.environ.get('XDG_RUNTIME_DIR') or str(Path.home()/'.cache/hyprland-g8d/runtime'))
    runtime.mkdir(parents=True,exist_ok=True,mode=0o700)
    signature=os.environ.get('HYPRLAND_INSTANCE_SIGNATURE','none')
    with (runtime/('g8d-suspend-'+signature+'.lock')).open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return
        if not locked():
            if not manual:return
            # Use our own lock action so manual sleep also works without hypridle.
            subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'lock'],stdin=subprocess.DEVNULL)
            for _ in range(50):
                if locked():break
                time.sleep(.1)
            if not locked():raise RuntimeError('Блокировка не запустилась; сон отменён')
        best_effort(checkpoint)
        if not wait_for_outputs():raise RuntimeError('Экраны ещё восстанавливаются; сон отменён')
        wake_outputs()
        # Avoid suspending with CRTCs disabled or a hotplug still in progress.
        time.sleep(5)
        if not locked():return
        best_effort(lambda:trace('snapshot','before_suspend'))
        subprocess.run(['systemctl','suspend'],check=True)
        best_effort(lambda:trace('record','suspend_command_returned'))


def main(action):
    if action=='is-locked':return 0 if locked() else 1
    best_effort(lambda:trace('record','power_hook',phase=action))
    if action=='lock':
        if locked():return 0
        best_effort(checkpoint)
        os.execlp('hyprlock','hyprlock','-c',str(ROOT/'hyprlock.conf'))
    elif action in ('suspend','suspend-manual'):
        suspend_session(manual=action=='suspend-manual')
    elif action=='before-sleep':
        best_effort(checkpoint)
        subprocess.run(['loginctl','lock-session'],check=True,timeout=3)
    elif action in ('resume','wake'):
        best_effort(lambda:trace('record','resume_hook_start'))
        # Never reload the compositor while DRM outputs are being recreated.
        ready=wait_for_outputs()
        if ready:
            best_effort(wake_outputs)
        else:
            best_effort(lambda:trace('record','resume_outputs_not_ready'))
        best_effort(power_profiles.restore)
        if ready:best_effort(repair_waybar)
        best_effort(lambda:trace('snapshot','resume_hook_finished'))
    elif action=='restore':best_effort(power_profiles.restore)
    else:raise ValueError('Unknown power action')
    return 0


if __name__=='__main__':raise SystemExit(main(sys.argv[1]))
