import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
import urllib.error
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'config/plugins'))
import updater


def release(tag):
    prefix=f'https://github.com/{updater.REPO}/releases/download/{tag}/'
    return {'tag_name':tag,'assets':[{'name':name,'browser_download_url':prefix+name} for name in (f'hyprland-g8d-{tag}.tar.gz','SHA256SUMS')]}

class ReleaseDiscovery(unittest.TestCase):
    def test_stale_index_finds_published_newer_tag_with_real_assets(self):
        old='v0.2.0-alpha.7';new='v0.2.0-alpha.10'
        answers={updater.API:[release(old)],updater.TAGS:[{'name':new},{'name':old}],updater.BY_TAG+new:release(new)}
        with patch.object(updater,'fetch',side_effect=lambda url,**kw:json.dumps(answers[url])) as fetch:
            self.assertEqual(updater.discover()['tag_name'],new)
            self.assertEqual(fetch.call_count,3)

    def test_unpublished_draft_and_incomplete_new_tags_are_skipped(self):
        tags=['v0.2.0-alpha.'+str(i) for i in (13,12,11,10)]
        answers={updater.API:[release('v0.2.0-alpha.7')],updater.TAGS:[{'name':tag} for tag in tags],updater.BY_TAG+tags[0]:{'tag_name':tags[0],'assets':[]},updater.BY_TAG+tags[1]:{**release(tags[1]),'draft':True},updater.BY_TAG+tags[3]:release(tags[3])}
        def fetch(url,**kwargs):
            if url==updater.BY_TAG+tags[2]:raise urllib.error.HTTPError(url,404,'Not Found',{},None)
            return json.dumps(answers[url])
        with patch.object(updater,'fetch',side_effect=fetch):self.assertEqual(updater.discover()['tag_name'],tags[3])

    def test_known_newer_release_is_verified_even_if_both_indexes_lag(self):
        new='v0.2.0-alpha.10';answers={updater.API:[release('v0.2.0-alpha.7')],updater.TAGS:[],updater.BY_TAG+new:release(new)}
        with patch.object(updater,'fetch',side_effect=lambda url,**kw:json.dumps(answers[url])):
            self.assertEqual(updater.discover(minimum=new)['tag_name'],new)

    def test_failed_verification_never_claims_old_release_is_latest(self):
        with patch.object(updater,'fetch',side_effect=[json.dumps([release('v0.2.0-alpha.7')]),json.dumps([{'name':'v0.2.0-alpha.10'}]),OSError('offline')]):
            with self.assertRaises(OSError):updater.discover()

    def test_incomplete_index_release_cannot_be_installed(self):
        ready=release('v0.2.0-alpha.7');pending={'tag_name':'v0.2.0-alpha.10','assets':[]}
        with patch.object(updater,'fetch',side_effect=[json.dumps([pending,ready]),json.dumps([])]):
            self.assertEqual(updater.discover(),ready)

    def test_older_response_does_not_claim_installation_is_current(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'VERSION').write_text('v0.2.0-alpha.10');output=io.StringIO()
            with patch.object(updater,'ROOT',root),patch.object(updater.Path,'home',return_value=root),patch.object(updater,'discover',return_value=release('v0.2.0-alpha.7')),patch.object(updater.subprocess,'run') as run,contextlib.redirect_stdout(output):updater.update()
            run.assert_not_called();self.assertNotIn('Установлена актуальная версия',output.getvalue());self.assertIn('понижение версии пропущено',output.getvalue())
