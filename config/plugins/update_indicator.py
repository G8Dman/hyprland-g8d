"""One GitHub release check per local clock hour, shared by all Waybar outputs."""
import fcntl
import json
import os
from pathlib import Path
import time
import subprocess

import updater


def hour(now):
    local = time.localtime(now)
    return int(now) - 60 * local.tm_min - local.tm_sec


def check(cache, now):
    bucket = hour(now)
    with cache.open('a+') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.seek(0)
        try:
            state = json.load(stream)
        except ValueError:
            state = {}
        if not isinstance(state, dict):
            state = {}
        if state.get('hour') != bucket:
            try:
                release = updater.discover(timeout=12, minimum=state.get('tag'))
                updater.release_assets(release)
                tag = release['tag_name']
                previous = updater.version(state.get('tag',''))
                if not previous or updater.version(tag) >= previous:state['tag'] = tag
            except (OSError, RuntimeError, ValueError):
                pass
            state['hour'] = bucket
            stream.seek(0)
            stream.truncate()
            json.dump(state, stream)
        return state.get('tag')


def indicator(current, tag):
    current, candidate = updater.version(current), updater.version(tag) if isinstance(tag, str) else None
    if not candidate or not current or candidate <= current:
        return {'text': ''}
    return {'text': '●', 'class': 'available', 'tooltip': f'Доступно обновление g8d {tag}\nОткрыть «О системе»'}



def notify_update(current, tag, path):
    """All outputs share one persistent notification per release."""
    if not indicator(current, tag)['text']:return False
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.seek(0)
        try:state = json.load(stream)
        except ValueError:state = {}
        previous = updater.version(state.get('tag', '')) if isinstance(state, dict) else None
        if previous and previous >= updater.version(tag):return False
        try:
            subprocess.run(['notify-send', '--app-name=hyprland-g8d',
                            '--icon=software-update-available', '--expire-time=15000',
                            'Доступно обновление графической оболочки',
                            f'hyprland-g8d {tag}\nНажми синий кружок на панели, чтобы открыть обновление.'],
                           check=True, timeout=5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):return False
        stream.seek(0);stream.truncate();json.dump({'tag': tag}, stream)
        return True


def main():
    runtime = os.environ.get('XDG_RUNTIME_DIR')
    state = Path(runtime) if runtime else Path.home() / '.cache' / 'hyprland-g8d'
    state.mkdir(parents=True, exist_ok=True)
    cache = state / 'g8d-update-indicator.json'
    last = None
    while True:
        try:
            current = (updater.ROOT / 'VERSION').read_text().strip()
        except OSError:
            current = ''
        tag = check(cache, time.time())
        value = indicator(current, tag)
        try:
            notify_update(current, tag, Path(os.environ.get('XDG_STATE_HOME', str(Path.home() / '.local/state'))) / 'hyprland-g8d/update-notifications.json')
        except OSError:
            pass
        if value != last:
            print(json.dumps(value, ensure_ascii=False), flush=True)
            last = value
        now = time.time()
        time.sleep(min(10, max(0.1, hour(now) + 3600 - now)))


if __name__ == '__main__':
    main()
