"""Open the workspace panel's list of windows with their desktop numbers and app icons."""
import json
from pathlib import Path
import re
import subprocess

from gi.repository import Gio


ROOT = Path(__file__).resolve().parent.parent
WIDTH = 240
ADDRESS = re.compile(r'0x[0-9a-fA-F]+')
FALLBACK = 'application-x-executable'


def hypr_json(*args):
    return json.loads(subprocess.check_output(['hyprctl', '-j', *args], text=True, timeout=3))


def icon_name(app):
    icon = app.get_icon()
    if isinstance(icon, Gio.FileIcon):
        return icon.get_file().get_path()
    if isinstance(icon, Gio.ThemedIcon):
        return next(iter(icon.get_names()), None)
    return None


def desktop_icons():
    icons = {}
    for app in Gio.DesktopAppInfo.get_all():
        name = icon_name(app)
        if not name:
            continue
        for key in ((app.get_id() or '').removesuffix('.desktop'), app.get_startup_wm_class()):
            if key:
                icons.setdefault(key.casefold(), name)
    return icons


def visible_windows(clients):
    windows = [window for window in clients if window.get('mapped') and not window.get('hidden')
               and window['workspace']['name'] != 'special:g8d-music'
               and ADDRESS.fullmatch(window.get('address', ''))]
    return sorted(windows, key=lambda window: (window['workspace']['id'] <= 0, window['workspace']['id'],
                                                window.get('focusHistoryID', 0)))


def dmenu_text(value):
    # Keep window metadata within its own Rofi row and field.
    return ' '.join(value.replace('\0', ' ').replace('\x1f', ' ').splitlines())


def row(window, icons):
    classes = (window.get('class', ''), window.get('initialClass', ''))
    icon = next((icons[key.casefold()] for key in classes if key.casefold() in icons), FALLBACK)
    workspace = window['workspace']['id']
    number = str(workspace).zfill(2) if workspace > 0 else '—'
    title = window.get('title', '') + ' ' + ' '.join(classes)
    return f'{number}\0icon\x1f{dmenu_text(icon)}\x1fmeta\x1f{dmenu_text(title)}'


def anchor():
    cursor = hypr_json('cursorpos')
    for monitor in hypr_json('monitors'):
        width, height = monitor['width'], monitor['height']
        if monitor['transform'] % 2:
            width, height = height, width
        width, height = round(width / monitor['scale']), round(height / monitor['scale'])
        x, y = cursor['x'] - monitor['x'], cursor['y'] - monitor['y']
        if 0 <= x < width and 0 <= y < height:
            return monitor['name'], max(8, min(width - WIDTH - 8, round(x - 24)))
    return '-5', 12


def main():
    windows = visible_windows(hypr_json('clients'))
    if not windows:
        subprocess.run(['notify-send', 'Рабочие столы', 'Открытых окон нет.'], check=False)
        return
    icons = desktop_icons()
    monitor, x = anchor()
    style = (f'window {{ location: northwest; anchor: northwest; width: {WIDTH}px; '
             f'x-offset: {x}px; y-offset: 40px; padding: 10px; }} '
             'mainbox { spacing: 6px; } inputbar { padding: 3px 4px 7px; children: [entry]; } '
             'entry { placeholder: "Найти окно…"; } '
             'listview { lines: 9; fixed-height: false; scrollbar: true; spacing: 2px; } '
             'element { children: [element-text, element-icon]; padding: 5px 8px; spacing: 12px; } '
             'element-text { expand: false; } element-icon { size: 19px; }')
    command = ['rofi', '-no-config', '-theme', str(ROOT / 'rofi.rasi'), '-theme-str', style,
               '-dmenu', '-i', '-no-custom', '-format', 'i', '-show-icons', '-m', monitor]
    result = subprocess.run(command, input='\n'.join(row(window, icons) for window in windows) + '\n',
                            text=True, stdout=subprocess.PIPE, check=False)
    if result.returncode or not result.stdout.strip().isdigit():
        return
    selected = int(result.stdout.strip())
    if selected < len(windows):
        address = windows[selected]['address']
        subprocess.run(['hyprctl', 'dispatch', f'hl.dsp.focus({{window = "address:{address}"}})'],
                       stdout=subprocess.DEVNULL, check=True)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'g8d workspace list: {error}', flush=True)
