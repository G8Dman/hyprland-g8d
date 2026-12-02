"""Filesystem upgrade/rollback with external package and compositor steps isolated."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('g8d_install',Path(__file__).resolve().parents[1]/'scripts/install.py')
installer=importlib.util.module_from_spec(spec);spec.loader.exec_module(installer)

class InstallUpgrade(unittest.TestCase):
    def fixture(self, home):
        config=home/'.config/hyprland-g8d';config.mkdir(parents=True)
        data={'accent':'#8c6fca','theme':'clear','wallpaper':'keep.png','wallpapers':{'EXTERNAL':'custom.webp'},
              'wallpaper_colors':True,'palette_output':'EXTERNAL','theme_colors':{'clear':{'background':'#f5f1fa'}}}
        saved={'appearance.json':json.dumps(data),'branding.json':'{"label":"My desktop"}',
               'calendar.json':'{"enabled":false}', 'monitors.lua':'-- existing monitor preferences\n',
               'shortcuts.json':json.dumps([{'id': 'a' * 32, 'name': 'Test', 'combo': 'CTRL + ALT + SHIFT + Space + X + E',
                                            'kind': 'command', 'command': 'true', 'terminal': False}]),
               'cursor-effects.json':'{"enabled":false}', 'VERSION':'v0.1.0-alpha.2\n'}
        for name,content in saved.items():(config/name).write_text(content)
        ordinary=home/'.config/hypr/hyprland.conf';ordinary.parent.mkdir(parents=True);ordinary.write_text('keep ordinary session')
        return config,saved,ordinary

    def execute(self,args,**kwargs):
        args=list(map(str,args))
        if args[1:3]==['-m','venv']:
            binary=Path(args[-1])/'bin/python';binary.parent.mkdir(parents=True,exist_ok=True);binary.symlink_to(sys.executable)
        elif '-c' in args and "G8D_APPEARANCE_ROOT" in args[args.index('-c') + 1]:
            subprocess.run([sys.executable,*args[args.index('-c'):]],check=True,env=kwargs['env'])

    def test_saved_preferences_survive_and_new_ui_is_complete(self):
        with tempfile.TemporaryDirectory() as directory:
            home=Path(directory);config,saved,ordinary=self.fixture(home)
            argv=['install.py','--target-home',str(home),'--no-packages','--no-session']
            def verify_staged(args, **kwargs):
                if args[:2] == ['Hyprland', '--verify-config']:
                    stage = Path(kwargs['env']['G8D_CONFIG_DIR'])
                    self.assertNotEqual(stage, config)
                    self.assertEqual((config / 'VERSION').read_text(), saved['VERSION'])
                    self.assertIn('f5f1fa', (stage / 'plugins/settings.css').read_text())
                    self.assertIn(str(config / 'plugins/shortcuts.py'), (stage / 'shortcuts.lua').read_text())
                return self.execute(args, **kwargs)

            with patch.object(sys,'argv',argv),patch.object(installer.os,'geteuid',return_value=1000),patch.object(installer.shutil,'which',return_value='/usr/bin/available'),patch.object(installer,'execute',side_effect=verify_staged):
                installer.main()
            for name,content in saved.items():
                if name!='VERSION':self.assertEqual((config/name).read_text(),content,name)
            self.assertEqual(ordinary.read_text(),'keep ordinary session')
            self.assertEqual((config/'VERSION').read_text(),(installer.REPO/'VERSION').read_text())
            self.assertIn('f5f1fa',(config/'plugins/settings.css').read_text())
            self.assertIn('md_on_primary',(config/'plugins/settings.css').read_text())
            self.assertIn('My desktop / clear',(config/'hyprlock.conf').read_text())
            for name in ['quick_settings.py','settings-material.css','quick-settings.css','shortcuts_ui.py']:
                self.assertTrue((config/'plugins'/name).exists(),name)
            self.assertTrue((config/'plugins/icons/hicolor/scalable/actions/g8d-wifi-symbolic.svg').exists())
            self.assertTrue((config/'themes/clear/plugins/settings.css').exists())
            shortcuts = (config / 'shortcuts.lua').read_text()
            self.assertIn(str(config / 'plugins/shortcuts.py'), shortcuts)
            self.assertNotIn('.g8d-stage-', shortcuts)
            self.assertEqual(len(list((home/'.local/share/fonts/g8d-nothing').glob('*.ttf'))),3)
            self.assertTrue(list((home/'.local/state/hyprland-g8d/install-backups').glob('*/config/appearance.json')))

    def test_upgrade_recovers_corrupt_preferences_and_keeps_originals(self):
        for appearance in (b'', b'[]', b'\xff'):
            with self.subTest(appearance=appearance), tempfile.TemporaryDirectory() as directory:
                home = Path(directory)
                config, saved, ordinary = self.fixture(home)
                damaged = {'appearance.json': appearance, 'shortcuts.json': b'{"truncated":',
                           'shortcuts.lua': b'error("stale shortcuts")\n'}
                for name, content in damaged.items():
                    (config / name).write_bytes(content)
                with patch.object(installer, 'execute', side_effect=self.execute):
                    backup = installer.install(home, config, home / '.local/share/hyprland-g8d/venv',
                                               register_session=False)
                for name, content in damaged.items():
                    self.assertFalse((config / name).exists(), name)
                    self.assertEqual((backup / 'config' / name).read_bytes(), content)
                self.assertEqual((config / 'branding.json').read_text(), saved['branding.json'])
                self.assertEqual((config / 'calendar.json').read_text(), saved['calendar.json'])
                self.assertIn('My desktop / graphite', (config / 'hyprlock.conf').read_text())
                self.assertEqual(ordinary.read_text(), 'keep ordinary session')

    def test_custom_and_standard_actions_survive_bad_neighbor_without_renaming_live_directory(self):
        import hashlib
        with tempfile.TemporaryDirectory() as directory:
            home=Path(directory);config,saved,_=self.fixture(home)
            before_inode=config.stat().st_ino
            items=[{'id':'b'*32,'name':'My command','combo':'ALT + SHIFT','kind':'command','command':'echo keep','terminal':False},
                   {'id':hashlib.md5(b'g8d-standard:files').hexdigest(),'builtin':'files','name':'Thunar','combo':'SUPER + E','kind':'app','desktop_id':'thunar.desktop'},
                   {'id':'broken','name':'Bad neighbor'}]
            raw=json.dumps(items,ensure_ascii=False)
            (config/'shortcuts.json').write_text(raw)
            (config/'power-profile.json').write_text('{"profile":"power-saver"}')
            (config/'user.lua').write_text('-- keep custom rules')
            with patch.object(installer,'execute',side_effect=self.execute):
                backup=installer.install(home,config,home/'.local/share/hyprland-g8d/venv',False)
            self.assertEqual(config.stat().st_ino,before_inode)
            self.assertEqual((config/'shortcuts.json').read_text(),raw)
            self.assertEqual((backup/'config/shortcuts.json').read_text(),raw)
            self.assertEqual((config/'power-profile.json').read_text(),'{"profile":"power-saver"}')
            self.assertEqual((config/'user.lua').read_text(),'-- keep custom rules')
            self.assertIn('ALT + SHIFT',(config/'shortcuts.lua').read_text())
            self.assertIn('files',(config/'shortcuts.lua').read_text())
            self.assertEqual(len(json.loads((config/'shortcut-recovery-report.json').read_text())),1)

    def test_old_managed_number_modules_are_not_preserved_as_user_extensions(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);old=root/'old';stage=root/'new';old.mkdir();stage.mkdir()
            (old/'waybar.json').write_text(json.dumps({'modules-left':['custom/workspace1','custom/ws1','custom/private'],
              'custom/workspace1':{'exec':'old shipped helper'},'custom/ws1':{'exec':'old bank helper'},'custom/private':{'exec':'user helper'}}))
            (stage/'waybar.json').write_text(json.dumps({'modules-left':['hyprland/workspaces'],'modules-right':[],'modules-center':[],
                'hyprland/workspaces':{'workspace-taskbar':{'enable':True}}}))
            installer.preserve_bar_extensions(old,stage)
            result=json.loads((stage/'waybar.json').read_text())
            self.assertEqual(result['modules-left'],['hyprland/workspaces','custom/private'])
            self.assertNotIn('custom/workspace1',result);self.assertNotIn('custom/ws1',result)

    def test_render_failure_restores_previous_config(self):
        with tempfile.TemporaryDirectory() as directory:
            home=Path(directory);config,saved,ordinary=self.fixture(home)
            def fail(args,**kwargs):
                if '-c' in list(map(str,args)) and 'import appearance' in str(args[-1]):raise RuntimeError('render failed')
                return self.execute(args,**kwargs)
            argv=['install.py','--target-home',str(home),'--no-packages','--no-session']
            with patch.object(sys,'argv',argv),patch.object(installer.os,'geteuid',return_value=1000),patch.object(installer.shutil,'which',return_value='/usr/bin/available'),patch.object(installer,'execute',side_effect=fail):
                with self.assertRaises(RuntimeError):installer.main()
            self.assertEqual({p.name:p.read_text() for p in config.iterdir()},saved)
            self.assertEqual(ordinary.read_text(),'keep ordinary session')

    def test_fresh_render_failure_leaves_no_installation(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)

            def fail(args, **kwargs):
                if 'import appearance' in str(args[-1]):
                    raise RuntimeError('render failed')
                return self.execute(args, **kwargs)

            argv = ['install.py', '--target-home', str(home), '--no-packages', '--no-session']
            with patch.object(sys, 'argv', argv), patch.object(installer.os, 'geteuid', return_value=1000), patch.object(installer.shutil, 'which', return_value='/usr/bin/available'), patch.object(installer, 'execute', side_effect=fail):
                with self.assertRaisesRegex(RuntimeError, 'render failed'):
                    installer.main()
            artifacts = ['.config/hyprland-g8d', '.local/bin/hyprland-g8d', '.local/bin/g8d-settings',
                         '.local/share/applications/g8d-settings.desktop', '.local/share/fonts/g8d-nothing',
                         '.local/share/hyprland-g8d/venv']
            self.assertEqual([path for path in artifacts if (home / path).exists()], [])

    def test_late_failure_restores_previous_files_and_removes_new_ones(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            config, saved, ordinary = self.fixture(home)
            launcher = home / '.local/bin/g8d-settings'
            desktop = home / '.local/share/applications/g8d-settings.desktop'
            fonts = home / '.local/share/fonts/g8d-nothing'
            for path in (launcher, desktop, fonts / 'previous.ttf'):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('old ' + path.name)

            def fail(args, **kwargs):
                if args[0] == 'sudo':
                    self.assertNotEqual((config / 'VERSION').read_text(), saved['VERSION'])
                    self.assertTrue((launcher.parent / 'hyprland-g8d').exists())
                    self.assertIn('[Desktop Entry]', desktop.read_text())
                    raise subprocess.CalledProcessError(1, args)
                return self.execute(args, **kwargs)

            with patch.object(installer, 'execute', side_effect=fail):
                with self.assertRaises(subprocess.CalledProcessError):
                    installer.install(home, config, home / '.local/share/hyprland-g8d/venv', register_session=True)
            self.assertEqual({p.name: p.read_text() for p in config.iterdir()}, saved)
            self.assertEqual(ordinary.read_text(), 'keep ordinary session')
            self.assertEqual(launcher.read_text(), 'old g8d-settings')
            self.assertEqual(desktop.read_text(), 'old g8d-settings.desktop')
            self.assertEqual([path.name for path in fonts.iterdir()], ['previous.ttf'])
            self.assertEqual((fonts / 'previous.ttf').read_text(), 'old previous.ttf')
            self.assertFalse((launcher.parent / 'hyprland-g8d').exists())
            self.assertFalse((home / '.local/share/hyprland-g8d/venv').exists())
