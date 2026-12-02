"""Choose how an HDMI output is used in the g8d session."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import time

from appearance import atomic, menu


ROOT = Path(__file__).resolve().parent.parent
SIGNATURE = os.environ.get('HYPRLAND_INSTANCE_SIGNATURE')
OPTIONS = ('Расширение влево', 'Расширение вправо', 'Повторяющий экран')
HDMI = re.compile(r'HDMI-(?:A-)?[0-9]+')


def hyprctl(*args):
    process = subprocess.run(['hyprctl', *args], capture_output=True, text=True, timeout=5)
    if process.returncode:
        raise RuntimeError(process.stderr.strip() or process.stdout.strip() or 'Нет ответа от Hyprland.')
    return process.stdout.strip()


def require_session(root, signature):
    instance = next((item for item in json.loads(hyprctl('-j', 'instances')) if item['instance'] == signature), None)
    command = Path(f"/proc/{instance['pid']}/cmdline").read_bytes().split(b'\0') if instance else []
    if os.fsencode(root / 'hyprland.lua') not in command:
        raise RuntimeError('Настройки экранов доступны в сессии hyprland-g8d.')


def acquire_display_lock(root):
    digest = hashlib.sha256(os.fsencode(root)).hexdigest()[:16]
    runtime = Path(os.environ.get('XDG_RUNTIME_DIR', '/tmp'))
    lock = (runtime / f'g8d-display-{os.getuid()}-{digest}.lock').open('a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        lock.close()
        if isinstance(error, BlockingIOError):
            raise RuntimeError('Сначала подтверди или отмени смену настроек экранов.') from error
        raise
    return lock


def reload_layout():
    hyprctl('reload')
    if errors := hyprctl('configerrors'):
        raise RuntimeError(errors)


def outputs():
    return json.loads(hyprctl('-j', 'monitors', 'all'))


def mirror_source(output):
    source = output.get('mirrorOf')
    return 'none' if source in (None, '') else str(source)


def active(output):
    return not output.get('disabled') and output.get('width', 0) > 0


def desktop_outputs(connected):
    return [output for output in connected if active(output) and mirror_source(output) == 'none']


def wayland_outputs():
    if not shutil.which('wayland-info'):
        return None
    result = subprocess.run(['wayland-info'], capture_output=True, text=True, timeout=5, check=True)
    return set(re.findall(r"^interface: 'wl_output'[^\n]*\n\s*name: (\S+)", result.stdout, re.MULTILINE))


def wait_for_output(name, ready, error):
    deadline = time.monotonic() + 2
    while True:
        output = next((item for item in outputs() if item['name'] == name), None)
        if ready(output):
            return output
        if time.monotonic() >= deadline:
            raise RuntimeError(error)
        time.sleep(0.1)


def reannounce_output(name, *, after_mirroring=False):
    # Hyprland can leave a former mirror active without exposing its wl_output.
    names = {output['name'] for output in desktop_outputs(outputs())}
    if name not in names or len(names) < 2:
        return
    announced = wayland_outputs()
    if announced is None:
        if not after_mirroring:
            return
    elif name in announced or not (names - {name}) & announced:
        return

    rule = f'hl.monitor({{ output = {json.dumps(name)}, disabled = true }})'
    try:
        if (result := hyprctl('-r', 'eval', rule)) != 'ok':
            raise RuntimeError(result)
        wait_for_output(name, lambda output: not output or not active(output),
                        f'Не удалось переподключить экран {name}.')
    finally:
        reload_layout()
    wait_for_output(name, lambda output: output and active(output) and mirror_source(output) == 'none',
                    f'Hyprland не вернул экран {name} после переподключения.')
    if announced is not None and name not in wayland_outputs():
        raise RuntimeError(f'Экран {name} не появился в Wayland после переподключения.')


def is_builtin(output):
    return output['name'].startswith(('eDP-', 'LVDS-', 'DSI-'))


def available_modes(output):
    return [(int(match[1]), int(match[2]), float(match[3]))
            for mode in output.get('availableModes', [])
            if (match := re.fullmatch(r'(\d+)x(\d+)@(\d+(?:\.\d+)?)Hz', mode))]


def mode_info(output):
    if active(output):
        return output['width'], output['height'], output['refreshRate'], output['scale']
    modes = available_modes(output)
    if not modes:
        raise RuntimeError('У HDMI-экрана нет доступного видеорежима.')
    return (*modes[0], 1.0)


def hdmi_mode(output, mirroring):
    current = mode_info(output)
    modes = available_modes(output)
    supported = not modes or any((w, h) == current[:2] and abs(rate - current[2]) < .12
                                 for w, h, rate in modes)
    if supported and not mirroring:
        return current
    mode = next((entry for size in ((1920, 1080), (1280, 720))
                 for entry in modes if entry[:2] == size and abs(entry[2] - 60) < .12), None)
    if mode is None:
        if supported:
            return current
        mode = modes[0]
    scale = current[3]
    if any(abs(dimension / scale - round(dimension / scale)) > .01 for dimension in mode[:2]):
        scale = 1.0
    return (*mode, scale)


def logical_size(output, mode=None):
    width, height, _, scale = mode or mode_info(output)
    if output.get('transform', 0) % 2:
        width, height = height, width
    return round(width / scale), round(height / scale)


def monitor_rule(output, x, y, mode=None, **changes):
    width, height, refresh, scale = mode or mode_info(output)
    fields = {'output': output['name'], 'mode': f'{width}x{height}@{refresh:.2f}',
              'position': f'{x}x{y}', 'scale': scale, 'transform': output.get('transform', 0), **changes}
    return 'hl.monitor({' + ', '.join(f'{name} = {json.dumps(value)}' for name, value in fields.items()) + '})'


def projection_rules(target, primary, others, choice):
    target_mode = hdmi_mode(target, mirroring=choice == 2)
    logical_width, logical_height = logical_size(target, target_mode)
    primary_width, _ = logical_size(primary)
    y = primary['y']
    x = primary['x']
    mirror = primary['name'] if choice == 2 else ''
    if not mirror:
        x = x - logical_width if choice == 0 else x + primary_width
        # Use the nearest free space on the requested side when another output already occupies it.
        spans = []
        for output in others:
            if output['name'] in (target['name'], primary['name']) or not active(output) or mirror_source(output) != 'none':
                continue
            other_width, other_height = logical_size(output)
            if max(y, output['y']) < min(y + logical_height, output['y'] + other_height):
                spans.append((output['x'], output['x'] + other_width))
        while hits := [(start, end) for start, end in spans if start < x + logical_width and end > x]:
            x = min(start for start, _ in hits) - logical_width if choice == 0 else max(end for _, end in hits)
    # An automatically positioned primary can otherwise move on the next reload.
    anchor = monitor_rule(primary, primary['x'], primary['y'])
    rule = monitor_rule(target, x, y, target_mode, mirror=mirror, disabled=False)
    return (anchor, rule), x, y, mirror


def with_rules(previous, name, rules, *, section='HDMI'):
    marker = f'-- g8d {section}: {name}'
    end = f'-- g8d {section} end: {name}'
    old_rule = re.compile(r'^' + re.escape(marker) + r'\n.*?^' + re.escape(end) + r'\n?', re.MULTILINE | re.DOTALL)
    content = old_rule.sub('', previous or '').rstrip()
    return (content + '\n\n' if content else '') + '\n'.join((marker, *rules, end, ''))


def pair(connected, target_name):
    target = next((output for output in connected if output['name'] == target_name), None)
    candidates = [output for output in desktop_outputs(connected) if output['name'] != target_name]
    if target is None:
        raise RuntimeError('HDMI-экран отключился.')
    if not candidates:
        raise RuntimeError('Для трансляции нужен ещё один активный экран.')
    primary = max(candidates, key=lambda output: (is_builtin(output), output.get('focused', False)))
    return target, primary


def confirm_mode(layout, target_name, choice):
    connected = outputs()
    target, primary = pair(connected, target_name)
    rules, x, y, mirror = projection_rules(target, primary, connected, choice)
    previous = layout.read_text() if layout.exists() else None
    candidate = with_rules(previous, target_name, rules)
    if candidate == previous:
        if not mirror:
            reannounce_output(target_name)
        return
    atomic(layout, candidate)
    confirmed = False
    try:
        reload_layout()
        mirrors = {mirror, str(primary['id'])} if mirror else {'none'}
        wait_for_output(target_name, lambda output: output and active(output) and mirror_source(output) in mirrors
                        and (mirror or (output['x'], output['y']) == (x, y)),
                        'Hyprland не применил выбранный режим HDMI.')
        if not mirror:
            reannounce_output(target_name, after_mirroring=mirror_source(target) != 'none')
        try:
            confirmed = menu(['Вернуть прежний режим', 'Сохранить'], 'Режим HDMI · возврат через 15 с',
                             indices=True, grid=False, timeout=15) == '1'
        except subprocess.TimeoutExpired:
            pass
    finally:
        if not confirmed:
            if previous is None:
                layout.unlink(missing_ok=True)
            else:
                atomic(layout, previous)
            reload_layout()
            if mirror and active(target) and mirror_source(target) == 'none':
                wait_for_output(target_name, lambda output: output and active(output) and mirror_source(output) == 'none',
                                'Hyprland не вернул прежний режим HDMI.')
                reannounce_output(target_name, after_mirroring=True)


def choose():
    require_session(ROOT, SIGNATURE)
    with acquire_display_lock(ROOT):
        connected = outputs()
        targets = [output for output in connected if HDMI.fullmatch(output['name'])]
        if not targets:
            raise RuntimeError('Подключи экран или проектор через HDMI.')
        if len(targets) == 1:
            target = targets[0]
        else:
            selected = menu([f"{output['name']} · {output.get('description', '')}" for output in targets],
                            'Какой HDMI-экран?', indices=True, grid=False)
            if selected not in tuple(map(str, range(len(targets)))):
                return
            target = targets[int(selected)]
        pair(connected, target['name'])
        selected = menu(OPTIONS, f"Режим экрана · {target['name']}", indices=True, grid=False)
        if selected in ('0', '1', '2'):
            confirm_mode(ROOT / 'monitors.lua', target['name'], int(selected))


if __name__ == '__main__':
    def cancel_preview(*_):
        raise SystemExit(1)

    signal.signal(signal.SIGTERM, cancel_preview)
    try:
        choose()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        subprocess.run(['notify-send', 'Режим HDMI', str(error)], check=False)
        raise SystemExit(1)
