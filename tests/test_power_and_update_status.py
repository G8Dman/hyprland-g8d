import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'config/plugins'))
from power_profiles import profile_state
import update_indicator


class PowerAndUpdateStatusTests(unittest.TestCase):
    def test_hardware_can_omit_or_inhibit_performance(self):
        system = {'ActiveProfile': 'balanced', 'Profiles': [{'Profile': 'balanced'}, {'Profile': 'power-saver'}]}
        self.assertEqual(profile_state(system), ('balanced', ('power-saver', 'balanced'), ''))
        system['Profiles'].append({'Profile': 'performance'})
        system['PerformanceInhibited'] = 'platform'
        self.assertNotIn('performance', profile_state(system)[1])
        system['PerformanceInhibited'] = ''
        self.assertIn('performance', profile_state(system)[1])

    def test_two_consumers_share_hourly_check_and_hide_after_installation(self):
        tag = 'v0.3.0-alpha.1'
        base = f'https://github.com/{update_indicator.updater.REPO}/releases/download/{tag}/'
        release = {'tag_name': tag, 'assets': [{'name': name, 'browser_download_url': base + name}
                   for name in (f'hyprland-g8d-{tag}.tar.gz', 'SHA256SUMS')]}
        with tempfile.TemporaryDirectory() as directory, patch.object(update_indicator.updater, 'discover') as fetch:
            fetch.side_effect = [release, OSError('offline')]
            cache = Path(directory) / 'indicator.json'
            start = update_indicator.hour(1764000000)
            self.assertEqual(update_indicator.check(cache, start), tag)
            self.assertEqual(update_indicator.check(cache, start + 3599), tag)
            fetch.assert_called_once()
            self.assertEqual(update_indicator.check(cache, start + 3600), tag)
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(update_indicator.indicator('v0.2.0', tag)['text'], '●')
            self.assertEqual(update_indicator.indicator(tag, tag), {'text': ''})

    def test_notification_is_shared_and_remembered_per_release(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(update_indicator.subprocess,'run') as run:
            path=Path(directory)/'notified.json'
            self.assertTrue(update_indicator.notify_update('v0.2.0-alpha.5','v0.2.0-alpha.8',path))
            self.assertFalse(update_indicator.notify_update('v0.2.0-alpha.5','v0.2.0-alpha.8',path))
            self.assertFalse(update_indicator.notify_update('v0.2.0-alpha.5','v0.2.0-alpha.7',path))
            self.assertEqual(run.call_count,1)
            self.assertTrue(update_indicator.notify_update('v0.2.0-alpha.5','v0.2.0-alpha.9',path))
            self.assertEqual(run.call_count,2)

    def test_failed_notification_retries_and_current_release_does_not_notify(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(update_indicator.subprocess,'run',side_effect=OSError('no notification daemon')) as run:
            path=Path(directory)/'notified.json'
            self.assertFalse(update_indicator.notify_update('v0.2.0-alpha.8','v0.2.0-alpha.8',path))
            run.assert_not_called()
            self.assertFalse(update_indicator.notify_update('v0.2.0-alpha.7','v0.2.0-alpha.8',path))
            self.assertFalse(update_indicator.notify_update('v0.2.0-alpha.7','v0.2.0-alpha.8',path))
            self.assertEqual(run.call_count,2)

    def test_indicator_never_replaces_newer_known_release_with_older_index(self):
        tag='v0.2.0-alpha.10';older='v0.2.0-alpha.7'
        base=f'https://github.com/{update_indicator.updater.REPO}/releases/download/{older}/'
        release={'tag_name':older,'assets':[{'name':n,'browser_download_url':base+n} for n in (f'hyprland-g8d-{older}.tar.gz','SHA256SUMS')]}
        with tempfile.TemporaryDirectory() as directory,patch.object(update_indicator.updater,'discover',return_value=release) as discover:
            cache=Path(directory)/'cache.json';cache.write_text(json.dumps({'hour':0,'tag':tag}))
            self.assertEqual(update_indicator.check(cache,1764000000),tag)
            self.assertEqual(discover.call_args.kwargs['minimum'],tag)
