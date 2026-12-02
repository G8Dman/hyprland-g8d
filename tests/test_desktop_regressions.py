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
        with patch.object(session_power,'locked',return_value=False),patch.object(session_power,'checkpoint') as checkpoint,patch.object(session_power.subprocess,'run') as run:
            session_power.main('suspend');run.assert_not_called();checkpoint.assert_not_called()
        with patch.object(session_power,'locked',return_value=True),patch.object(session_power,'checkpoint') as checkpoint,patch.object(session_power.subprocess,'run') as run:
            session_power.main('suspend');checkpoint.assert_called_once();run.assert_called_once_with(['systemctl','suspend'],check=True)

    def test_resume_restores_profile_and_wakes_displays(self):
        with patch.object(power_profiles,'restore') as restore,patch.object(session_power.subprocess,'run') as run:
            session_power.main('resume');restore.assert_called_once()
            self.assertIn('enable',run.call_args.args[0][-1])

if __name__=='__main__':unittest.main()
