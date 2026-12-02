from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'config/plugins'))
from projection import hdmi_mode, projection_rules, reannounce_output, with_rules


class ProjectionModes(unittest.TestCase):
    def setUp(self):
        self.hdmi = {'name': 'HDMI-A-1', 'width': 2560, 'height': 1440,
                     'refreshRate': 60, 'scale': 1, 'availableModes':
                     ['1920x1080@59.94Hz', '1280x720@60.00Hz']}

    def test_tv_mode_replaces_unsupported_resolution_and_sets_correct_offset(self):
        primary = {'name': 'eDP-1', 'x': 2560, 'y': 0, 'width': 1920,
                   'height': 1080, 'scale': 1, 'refreshRate': 144}
        rules, x, _, _ = projection_rules(self.hdmi, primary, [self.hdmi, primary], 0)
        self.assertEqual(x, 640)
        self.assertIn('mode = "1920x1080@59.94"', rules[-1])

    def test_mirroring_prefers_reported_tv_mode_without_changing_extension(self):
        self.hdmi['availableModes'].insert(0, '2560x1440@60.00Hz')
        self.assertEqual(hdmi_mode(self.hdmi, False), (2560, 1440, 60, 1))
        self.assertEqual(hdmi_mode(self.hdmi, True), (1920, 1080, 59.94, 1))

    def test_720p_fallback_uses_valid_scale(self):
        self.hdmi.update(scale=1.28, availableModes=['1280x720@60.00Hz'])
        self.assertEqual(hdmi_mode(self.hdmi, True), (1280, 720, 60, 1))

    def test_display_rules_keep_hdmi_and_disconnected_output_settings(self):
        previous = with_rules('', 'HDMI-A-1', ('mirror rule',))
        previous = with_rules(previous, 'DP-2', ('disconnected rule',), section='Display')
        previous = with_rules(previous, 'eDP-1', ('old position',), section='Display')
        candidate = with_rules(previous, 'eDP-1', ('new position',), section='Display')
        self.assertIn('mirror rule', candidate)
        self.assertIn('disconnected rule', candidate)
        self.assertNotIn('old position', candidate)
        self.assertIn('new position', candidate)

    @patch('projection.hyprctl')
    @patch('projection.wayland_outputs')
    @patch('projection.outputs')
    def test_missing_wayland_output_is_reenabled(self, outputs, wayland_outputs, hyprctl):
        primary = {'name': 'eDP-1', 'width': 1920}
        outputs.side_effect = [[primary, self.hdmi],
                               [primary, {**self.hdmi, 'disabled': True}],
                               [primary, self.hdmi]]
        wayland_outputs.side_effect = [{'eDP-1'}, {'eDP-1', 'HDMI-A-1'}]
        hyprctl.side_effect = ['ok', 'ok', '']
        reannounce_output('HDMI-A-1')
        hyprctl.assert_any_call('-r', 'eval', 'hl.monitor({ output = "HDMI-A-1", disabled = true })')
        hyprctl.assert_any_call('reload')

    @patch('projection.hyprctl')
    @patch('projection.wayland_outputs', return_value={'eDP-1', 'HDMI-A-1'})
    @patch('projection.outputs')
    def test_visible_output_is_left_enabled(self, outputs, wayland_outputs, hyprctl):
        outputs.return_value = [{'name': 'eDP-1', 'width': 1920}, self.hdmi]
        reannounce_output('HDMI-A-1', after_mirroring=True)
        hyprctl.assert_not_called()
