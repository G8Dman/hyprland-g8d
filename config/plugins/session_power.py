#!/usr/bin/env python3
"""Lock/sleep/display hooks preserve the selected system power profile."""
import os
from pathlib import Path
import subprocess
import sys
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


def main(action):
    if action=='is-locked':return 0 if locked() else 1
    if action=='lock':
        if locked():return 0
        best_effort(checkpoint)
        os.execlp('hyprlock','hyprlock','-c',str(ROOT/'hyprlock.conf'))
    elif action=='suspend':
        if not locked():return 0
        best_effort(checkpoint)
        subprocess.run(['systemctl','suspend'],check=True)
    elif action=='resume':
        best_effort(power_profiles.restore)
        subprocess.run(['hyprctl','dispatch','hl.dsp.dpms({action="enable"})'],check=True)
    elif action=='restore':best_effort(power_profiles.restore)
    else:raise ValueError('Unknown power action')
    return 0


if __name__=='__main__':raise SystemExit(main(sys.argv[1]))
