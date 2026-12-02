import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'config/plugins'))
import waybar_compat as compat

class WaybarCompatibility(unittest.TestCase):
    def test_native_workspace_requests_keep_the_exact_number(self):
        for number in (1,2,7,10):
            self.assertEqual(compat.translate(f'dispatch workspace {number}'),f'dispatch hl.dsp.focus({{workspace={number}}})')
        self.assertEqual(compat.translate('dispatch workspace name:My desktop'),'dispatch hl.dsp.focus({workspace="My desktop"})')

    def test_window_click_keeps_the_exact_window_address(self):
        self.assertEqual(compat.translate('dispatch focuswindow address:0xabc123'),'dispatch hl.dsp.focus({window="address:0xabc123"})')
        for value in ('j/clients','j/monitors','dispatch hl.dsp.focus({workspace=1})','dispatch focuswindow address:0x1; bad'):
            self.assertEqual(compat.translate(value),value)

    def test_custom_commands_keep_real_session_and_original_input_is_unchanged(self):
        data={'exec':'echo "$HYPRLAND_INSTANCE_SIGNATURE"; hyprctl clients','on-click':'activate','other':{'on-click':'echo "quoted"'}}
        result=compat.command_environment(data,'real-session')
        self.assertIn('real-session',result['exec']);self.assertEqual(result['on-click'],'activate')
        self.assertEqual(data['exec'],'echo "$HYPRLAND_INSTANCE_SIGNATURE"; hyprctl clients')
        self.assertIn('real-session',result['other']['on-click'])

    def test_reload_regenerates_runtime_config_through_wrapper(self):
        process=Mock();process.environ.return_value={'G8D_WAYBAR_CONFIG':'/config/waybar.json'}
        parent=process.parent.return_value;parent.cmdline.return_value=['python3','/config/plugins/waybar_compat.py']
        compat.reload_process(process);parent.send_signal.assert_called_once();process.send_signal.assert_not_called()

    def test_panel_restarts_after_failure_and_stops_with_wrapper(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);runtime=root/'runtime';session=runtime/'hypr/real';session.mkdir(parents=True)
            (session/'.socket.sock').touch();(session/'.socket2.sock').touch()
            config=root/'config.json';config.write_text('{}');style=root/'style.css';style.touch()
            commands=root/'bin';commands.mkdir();marker=root/'starts'
            fake=commands/'waybar'
            fake.write_text('#!/bin/sh\necho start >> "$TEST_STARTS"\nif [ ! -f "$TEST_STARTS.once" ]; then touch "$TEST_STARTS.once"; exit 7; fi\nexec sleep 30\n');fake.chmod(0o755)
            env={**os.environ,'PATH':str(commands)+':'+os.environ['PATH'],'XDG_RUNTIME_DIR':str(runtime),'HYPRLAND_INSTANCE_SIGNATURE':'real','TEST_STARTS':str(marker)}
            child=subprocess.Popen([sys.executable,str(Path(compat.__file__)),'-c',str(config),'-s',str(style)],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try:
                deadline=time.monotonic()+8
                while time.monotonic()<deadline:
                    if marker.exists() and len(marker.read_text().splitlines())==2:break
                    if child.poll() is not None:self.fail(child.communicate())
                    time.sleep(.05)
                self.assertEqual(len(marker.read_text().splitlines()),2)
                child.terminate();out,err=child.communicate(timeout=5)
                self.assertIn('restarting panel only',out);self.assertEqual(child.returncode,0)
            finally:
                if child.poll() is None:child.kill();child.communicate()

    def test_missing_surface_detected_even_while_process_is_alive(self):
        monitors=[{'name':name,'width':1920,'height':1080} for name in ('eDP-1','HDMI-A-1')]
        panel={'namespace':'waybar','pid':42,'w':1920,'h':36}
        layers={'eDP-1':{'levels':{'2':[panel]}},'HDMI-A-1':{'levels':{'2':[{**panel,'pid':99}]}}}
        self.assertEqual(compat.missing_outputs(monitors,layers,42,{}),['HDMI-A-1'])
        layers['HDMI-A-1']['levels']['2'].append(panel)
        self.assertEqual(compat.missing_outputs(monitors,layers,42,{}),[])

    def test_transient_zero_size_defers_panel_recovery(self):
        monitors=[{'name':'eDP-1','width':1920,'height':1080},{'name':'HDMI-A-1','width':0,'height':0}]
        self.assertEqual(compat.missing_outputs(monitors,{},42,{}),[])

    def test_disabled_off_and_mirrored_outputs_do_not_need_panels(self):
        monitors=[{'name':'off','width':1920,'height':1080,'dpmsStatus':False},{'name':'disabled','disabled':True},{'name':'mirror','width':1920,'height':1080,'mirrorOf':0}]
        self.assertEqual(compat.missing_outputs(monitors,{},42,{}),[])

    def test_explicit_output_or_hidden_panel_configuration_is_respected(self):
        monitors=[{'name':'HDMI-A-1','width':1920,'height':1080}]
        for config in ({'output':'eDP-1'},{'start_hidden':True},{'mode':'invisible'},{'mode':'hide'}):
            self.assertEqual(compat.missing_outputs(monitors,{},42,config),[])
