#!/usr/bin/env python3
"""Lock/sleep/display hooks preserve the selected system power profile."""
import os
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


def main(action):
    if action=='is-locked':return 0 if locked() else 1
    best_effort(lambda:trace('record','power_hook',phase=action))
    if action=='lock':
        if locked():return 0
        best_effort(checkpoint)
        os.execlp('hyprlock','hyprlock','-c',str(ROOT/'hyprlock.conf'))
    elif action=='suspend':
        if not locked():return 0
        best_effort(checkpoint)
        best_effort(lambda:trace('snapshot','before_suspend'))
        subprocess.run(['systemctl','suspend'],check=True)
        best_effort(lambda:trace('record','suspend_command_returned'))
    elif action in ('resume','wake'):
        best_effort(lambda:trace('record','resume_hook_start'))
        # Never reload the compositor while DRM outputs are being recreated.
        if wait_for_outputs():
            best_effort(wake_outputs)
        else:
            best_effort(lambda:trace('record','resume_outputs_not_ready'))
        best_effort(power_profiles.restore)
        best_effort(lambda:trace('snapshot','resume_hook_finished'))
    elif action=='restore':best_effort(power_profiles.restore)
    else:raise ValueError('Unknown power action')
    return 0


if __name__=='__main__':raise SystemExit(main(sys.argv[1]))
