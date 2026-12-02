#!/usr/bin/env python3
"""Translate Waybar's legacy Hyprland IPC without changing workspace grouping."""
from concurrent.futures import ThreadPoolExecutor
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import socket
import subprocess
import tempfile
import threading


def translate(request):
    prefix='j/' if request.startswith('j/') else ''
    command=request[len(prefix):]
    match=re.fullmatch(r'dispatch (?:workspace|focusworkspaceoncurrentmonitor) (-?\d+|name:[^\r\n\x00]+)',command)
    if match:
        value=match[1]
        target=str(int(value)) if re.fullmatch(r'-?\d+',value) else json.dumps(value[5:],ensure_ascii=False)
        return prefix+'dispatch hl.dsp.focus({workspace='+target+'})'
    match=re.fullmatch(r'dispatch focuswindow (address:0x[0-9a-fA-F]+)',command)
    if match:return prefix+'dispatch hl.dsp.focus({window='+json.dumps(match[1])+'})'
    match=re.fullmatch(r'dispatch togglespecialworkspace(?: ([^\r\n\x00]*))?',command)
    if match:return prefix+'dispatch hl.dsp.workspace.toggle_special('+json.dumps(match[1] or '')+')'
    return request


def command_environment(value, signature):
    """Custom commands retain the real session, including shell compound commands."""
    if isinstance(value,dict):
        output={}
        for key,item in value.items():
            if key in {'exec','on-click','on-click-right','on-click-middle','on-scroll-up','on-scroll-down','on-update','on-click-window'} and isinstance(item,str) and item and item not in {'activate','close','minimize','minimize-raise','fullscreen','maximize'}:
                output[key]=shlex.join(['/bin/sh','-c','export HYPRLAND_INSTANCE_SIGNATURE='+shlex.quote(signature)+'; '+item])
            else:output[key]=command_environment(item,signature)
        return output
    if isinstance(value,list):return [command_environment(item,signature) for item in value]
    return value


def reload_process(process):
    owner=process
    if process.environ().get('G8D_WAYBAR_CONFIG'):
        parent=process.parent()
        if parent and any(arg.endswith('/waybar_compat.py') for arg in parent.cmdline()):owner=parent
    owner.send_signal(signal.SIGUSR2)



def missing_outputs(monitors, layers, pid, config):
    """Check the default all-output panel; respect explicit visibility/output rules."""
    if not isinstance(config,dict) or 'output' in config or config.get('start_hidden') or config.get('mode') in ('hide','invisible'):return []
    active=[m for m in monitors if not m.get('disabled') and m.get('dpmsStatus',True) and m.get('mirrorOf','none') in ('none',None,-1)]
    if any(m.get('width',0)<=0 or m.get('height',0)<=0 for m in active):return []
    missing=[]
    for monitor in active:
        levels=layers.get(monitor['name'],{}).get('levels',{})
        found=any(layer.get('namespace')=='waybar' and layer.get('pid')==pid and layer.get('w',0)>0 and layer.get('h',0)>0 for group in levels.values() for layer in group)
        if not found:missing.append(monitor['name'])
    return missing


def main():
    parser=argparse.ArgumentParser();parser.add_argument('-c','--config',required=True,type=Path);parser.add_argument('-s','--style',required=True,type=Path)
    args=parser.parse_args()
    runtime=Path(os.environ['XDG_RUNTIME_DIR']);real_signature=os.environ['HYPRLAND_INSTANCE_SIGNATURE']
    real=runtime/'hypr'/real_signature
    stop=threading.Event()
    with tempfile.TemporaryDirectory(prefix='g8d-waybar-',dir=runtime/'hypr') as directory:
        proxy=Path(directory);(proxy/'.socket2.sock').symlink_to(real/'.socket2.sock')
        config=proxy/'waybar.json'
        def prepare():
            data=command_environment(json.loads(args.config.read_text()),real_signature)
            temporary=config.with_suffix('.tmp');temporary.write_text(json.dumps(data,ensure_ascii=False));temporary.replace(config)
        prepare()
        server=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);server.bind(str(proxy/'.socket.sock'));server.listen(8);server.settimeout(.3)
        def forward(client):
            with client:
                client.settimeout(4)
                try:
                    request=client.recv(1024*1024).decode()
                    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as upstream:
                        upstream.settimeout(4);upstream.connect(str(real/'.socket.sock'));upstream.sendall(translate(request).encode())
                        while True:
                            data=upstream.recv(65536)
                            if not data:break
                            client.sendall(data)
                except (OSError,ValueError,UnicodeError):pass
        pool=ThreadPoolExecutor(max_workers=8,thread_name_prefix='waybar-ipc')
        def serve():
            while not stop.is_set():
                try:client,_=server.accept()
                except socket.timeout:continue
                except OSError:break
                pool.submit(forward,client)
        thread=threading.Thread(target=serve,daemon=True);thread.start()
        env={**os.environ,'HYPRLAND_INSTANCE_SIGNATURE':proxy.name,'G8D_REAL_HYPRLAND_INSTANCE_SIGNATURE':real_signature,'G8D_WAYBAR_CONFIG':str(args.config.resolve())}
        child=subprocess.Popen(['waybar','-c',str(config),'-s',str(args.style)],env=env)
        def finish(*_):
            stop.set()
            if child.poll() is None:child.terminate()
        def reload_bar(*_):
            try:prepare()
            except (OSError,ValueError) as exc:
                print('g8d: keeping last valid Waybar config: '+str(exc),flush=True);return
            if child.poll() is None:child.send_signal(signal.SIGUSR2)
        signal.signal(signal.SIGTERM,finish);signal.signal(signal.SIGINT,finish);signal.signal(signal.SIGUSR2,reload_bar)
        signal.signal(signal.SIGUSR1,lambda *_:child.send_signal(signal.SIGUSR1) if child.poll() is None else None)
        try:
            while True:
                code=child.wait()
                if stop.is_set():return 0
                if code==0 or not (real/'.socket.sock').exists():return code
                print('g8d: Waybar exited with '+str(code)+'; restarting panel only.',flush=True)
                if stop.wait(1):return code
                try:prepare()
                except (OSError,ValueError):pass
                child=subprocess.Popen(['waybar','-c',str(config),'-s',str(args.style)],env=env)
        finally:
            stop.set();server.close();thread.join(timeout=1);pool.shutdown(wait=True)


if __name__=='__main__':raise SystemExit(main())
