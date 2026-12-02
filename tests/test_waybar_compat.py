import json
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
