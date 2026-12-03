import importlib.util
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'config/plugins'))
import shortcuts
import power_profiles
import session_power

class DesktopRegressions(unittest.TestCase):
    def test_autostart_keeps_services_when_compositor_alive_but_ipc_fails(self):
        import time
        with tempfile.TemporaryDirectory() as directory:
            home=Path(directory);runtime=home/'runtime';session=runtime/'hypr/alive';session.mkdir(parents=True)
            (session/'hyprland.lock').write_text(str(os.getpid())+'\nwayland-test\n')
            commands=home/'bin';commands.mkdir()
            for name in ('python3','waybar','mako','hypridle','swaybg'):
                path=commands/name;path.write_text('#!/bin/sh\nexec sleep 20\n');path.chmod(0o755)
            command=commands/'hyprctl';command.write_text('#!/bin/sh\nexit 1\n');command.chmod(0o755)
            env={**os.environ,'HOME':str(home),'PATH':str(commands)+':'+os.environ['PATH'],'XDG_RUNTIME_DIR':str(runtime),'HYPRLAND_INSTANCE_SIGNATURE':'alive','G8D_CONFIG_DIR':str(ROOT/'config'),'G8D_PREVIEW':'1'}
            process=subprocess.Popen(['bash',str(ROOT/'config/autostart')],env=env)
            try:
                time.sleep(.8);self.assertIsNone(process.poll(),'IPC failure terminated shell services')
            finally:
                process.terminate();process.wait(timeout=5)

    def test_workspace_click_uses_exact_number_without_reading_active_workspace(self):
        for number in (1,5,10):
            with patch.object(sys,'argv',['workspaces.py',str(number),'--click']),patch('subprocess.run') as run,patch('subprocess.check_output',side_effect=AssertionError('Must not depend on active desktop')):
                with self.assertRaises(SystemExit):runpy.run_path(str(ROOT/'config/workspaces.py'),run_name='__main__')
                self.assertEqual(run.call_args.args[0],['hyprctl','dispatch',f'hl.dsp.focus({{workspace = {number}}})'])

    def test_window_icons_stay_inside_workspace_groups_without_dropdown(self):
        data=json.loads((ROOT/'config/waybar.json').read_text())
        self.assertIn('hyprland/workspaces',data['modules-left'])
        self.assertNotIn('wlr/taskbar',data['modules-left'])
        self.assertNotIn('custom/workspace-list',data['modules-left'])
        self.assertTrue(data['hyprland/workspaces']['workspace-taskbar']['enable'])
        self.assertIn('{windows}',data['hyprland/workspaces']['format'])

    def test_modifier_only_layout_and_custom_command_render(self):
        self.assertEqual(shortcuts.normalize('shift + alt'),'ALT + SHIFT')
        self.assertEqual(shortcuts.signature('ALT + SHIFT'),(9,()))
        item={**next(i for i in shortcuts.standards() if i['builtin']=='layout'),'combo':'SHIFT + ALT'}
        self.assertIn('ALT + SHIFT',shortcuts.render([item]))
        custom={'id':'e'*32,'name':'Only modifiers','combo':'SUPER + CTRL','kind':'command','command':'true','terminal':False}
        self.assertIn('g8d_shortcut_bind(',shortcuts.render([custom]))
        with self.assertRaises(ValueError):shortcuts.normalize('ALT')

    def test_recovery_keeps_valid_custom_and_edited_standard(self):
        custom={'id':'f'*32,'name':'Mine','combo':'CTRL + ALT + F10','kind':'command','command':'echo keep','terminal':True}
        native={**next(i for i in shortcuts.standards() if i['builtin']=='files'),'kind':'app','desktop_id':'thunar.desktop'}
        raw=[None,custom,{'id':'bad'},native]
        entries,problems=shortcuts.recover_entries(raw)
        self.assertEqual(entries,[custom,native]);self.assertEqual(len(problems),2)
        self.assertNotIn('command',native)
        self.assertIn('files',shortcuts.render(entries,recovery=True))

    def test_saved_profile_is_restored_without_overwriting_choice(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(power_profiles,'preference_path',return_value=Path(directory)/'power.json'),patch.object(power_profiles,'exchange') as exchange:
            power_profiles.remember('power-saver')
            power_profiles.restore()
            exchange.assert_called_once_with('power-saver',remember_choice=False)
            self.assertEqual(json.loads(power_profiles.preference_path().read_text()),{'profile':'power-saver'})

    def test_locked_suspend_checkpoints_profile_unlocked_never_suspends(self):
        with tempfile.TemporaryDirectory() as runtime,patch.dict(os.environ,{'XDG_RUNTIME_DIR':runtime}),patch.object(session_power,'locked',return_value=False),patch.object(session_power,'checkpoint') as checkpoint,patch.object(session_power.subprocess,'run') as run:
            session_power.main('suspend');run.assert_not_called();checkpoint.assert_not_called()
        with tempfile.TemporaryDirectory() as runtime,patch.dict(os.environ,{'XDG_RUNTIME_DIR':runtime}),patch.object(session_power,'locked',return_value=True),patch.object(session_power,'checkpoint') as checkpoint,patch.object(session_power,'wait_for_outputs',return_value=True),patch.object(session_power,'wake_outputs') as wake,patch.object(session_power.time,'sleep') as sleep,patch.object(session_power,'trace'),patch.object(session_power.subprocess,'run') as run:
            session_power.main('suspend');checkpoint.assert_called_once();wake.assert_called_once();sleep.assert_called_once_with(5)
            run.assert_called_once_with(['systemctl','suspend'],check=True)

    def test_resume_restores_profile_and_wakes_displays(self):
        with patch.object(session_power,'repair_waybar') as repair,patch.object(session_power,'wait_for_outputs',return_value=True),patch.object(power_profiles,'restore') as restore,patch.object(session_power.subprocess,'run') as run:
            session_power.main('resume');restore.assert_called_once()
            self.assertIn('enable',run.call_args.args[0][-1]);repair.assert_called_once()

    def test_resume_waits_for_two_valid_matching_monitor_states(self):
        ready=(('eDP-1',1920,1080,1),('HDMI-A-1',2560,1440,1))
        with patch.object(session_power.time,'sleep'),patch.object(session_power,'output_state',side_effect=[None,ready,ready]) as state:
            self.assertTrue(session_power.wait_for_outputs());self.assertEqual(state.call_count,3)

    def test_zero_sized_monitor_is_not_ready(self):
        data=[{'name':'eDP-1','width':1920,'height':1080},{'name':'HDMI-A-1','width':0,'height':0}]
        with patch.object(session_power.subprocess,'run') as run:
            run.return_value.stdout=json.dumps(data)
            self.assertIsNone(session_power.output_state())

    def test_resume_never_reloads_or_wakes_unready_outputs_but_restores_profile(self):
        with patch.object(session_power,'wait_for_outputs',return_value=False),patch.object(session_power,'trace'),patch.object(power_profiles,'restore') as restore,patch.object(session_power.subprocess,'run') as run:
            session_power.main('resume');run.assert_not_called();restore.assert_called_once()
        self.assertNotIn("['hyprctl','reload']",(ROOT/'config/plugins/session_power.py').read_text())

    def test_read_failures_are_bounded_and_do_not_wake_outputs(self):
        with patch.object(session_power.time,'sleep'),patch.object(session_power,'output_state',side_effect=subprocess.TimeoutExpired('hyprctl',3)) as state:
            self.assertFalse(session_power.wait_for_outputs(attempts=3));self.assertEqual(state.call_count,3)

    def test_idle_wake_uses_the_same_safe_hook(self):
        text=(ROOT/'config/hypridle.conf').read_text()
        self.assertIn('session_power.py wake',text)
        self.assertNotIn('on-resume = hyprctl',text)

    def test_missing_hdmi_panel_is_reloaded_and_verified_without_compositor_reload(self):
        from unittest.mock import Mock
        import waybar_compat
        monitors=[{'name':'HDMI-A-1','width':2560,'height':1440}]
        surface={'HDMI-A-1':{'levels':{'2':[{'namespace':'waybar','pid':42,'w':2560,'h':36}]}}}
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'waybar.json').write_text('{}')
            process=Mock();process.pid=42;process.info={'name':'waybar'}
            process.environ.return_value={'G8D_WAYBAR_CONFIG':str(root/'waybar.json'),'G8D_REAL_HYPRLAND_INSTANCE_SIGNATURE':'real'}
            replies=[Mock(stdout=json.dumps(data)) for data in (monitors,{},monitors,surface)]
            with patch.object(session_power,'ROOT',root),patch.dict(os.environ,{'XDG_RUNTIME_DIR':directory,'HYPRLAND_INSTANCE_SIGNATURE':'real'}),patch.object(session_power.time,'sleep'),patch.object(session_power.psutil,'process_iter',return_value=[process]),patch.object(session_power.subprocess,'run',side_effect=replies) as run,patch.object(waybar_compat,'reload_process') as reload,patch.object(session_power,'trace') as trace:
                session_power.repair_waybar()
                reload.assert_called_once_with(process)
                self.assertEqual([call.args[0] for call in run.call_args_list],[['hyprctl','-j','monitors','all'],['hyprctl','-j','layers']]*2)
                self.assertEqual(trace.call_args.kwargs['missing'],[])

    def test_manual_sleep_starts_lock_and_uses_same_profile_and_display_preparation(self):
        with tempfile.TemporaryDirectory() as runtime,patch.dict(os.environ,{'XDG_RUNTIME_DIR':runtime}),patch.object(session_power,'locked',side_effect=[False,False,True,True,True]),patch.object(session_power,'checkpoint') as checkpoint,patch.object(session_power,'wait_for_outputs',return_value=True),patch.object(session_power,'wake_outputs') as wake,patch.object(session_power.time,'sleep'),patch.object(session_power,'trace'),patch.object(session_power.subprocess,'Popen') as start,patch.object(session_power.subprocess,'run') as run:
            session_power.main('suspend-manual');checkpoint.assert_called_once();wake.assert_called_once();start.assert_called_once()
            self.assertEqual(start.call_args.args[0][-1],'lock')
            run.assert_called_once_with(['systemctl','suspend'],check=True)

    def test_sleep_is_cancelled_when_monitors_are_not_ready(self):
        with tempfile.TemporaryDirectory() as runtime,patch.dict(os.environ,{'XDG_RUNTIME_DIR':runtime}),patch.object(session_power,'locked',return_value=True),patch.object(session_power,'checkpoint'),patch.object(session_power,'wait_for_outputs',return_value=False),patch.object(session_power.subprocess,'run') as run:
            with self.assertRaises(RuntimeError):session_power.main('suspend')
            run.assert_not_called()

    def test_unlock_during_preparation_cancels_sleep(self):
        with tempfile.TemporaryDirectory() as runtime,patch.dict(os.environ,{'XDG_RUNTIME_DIR':runtime}),patch.object(session_power,'locked',side_effect=[True,False]),patch.object(session_power,'checkpoint'),patch.object(session_power,'wait_for_outputs',return_value=True),patch.object(session_power,'wake_outputs'),patch.object(session_power.time,'sleep'),patch.object(session_power.subprocess,'run') as run:
            session_power.main('suspend');run.assert_not_called()

    def test_external_sleep_saves_profile_before_requesting_lock(self):
        events=[]
        with patch.object(session_power,'trace'),patch.object(session_power,'checkpoint',side_effect=lambda:events.append('checkpoint')),patch.object(session_power.subprocess,'run',side_effect=lambda *a,**k:events.append('lock')):
            session_power.main('before-sleep')
        self.assertEqual(events,['checkpoint','lock'])

    def test_manual_sleep_is_cancelled_if_locker_never_starts(self):
        with tempfile.TemporaryDirectory() as runtime,patch.dict(os.environ,{'XDG_RUNTIME_DIR':runtime}),patch.object(session_power,'locked',return_value=False),patch.object(session_power.time,'sleep'),patch.object(session_power.subprocess,'Popen'),patch.object(session_power,'checkpoint') as checkpoint,patch.object(session_power.subprocess,'run') as run:
            with self.assertRaises(RuntimeError):session_power.main('suspend-manual')
            checkpoint.assert_not_called();run.assert_not_called()

if __name__=='__main__':unittest.main()
